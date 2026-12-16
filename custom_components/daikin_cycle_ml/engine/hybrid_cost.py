"""#644 PR 2: what a kWh of heat costs from the heat pump and from the boiler.

Heat pump: electricity price ÷ COP. Boiler: gas price per kWh ÷ the
boiler's measured efficiency (``boiler_gas.efficiency``; ``ETA_DEFAULT``
until it is measured, marked ``assumed``). The heat pump is the cheaper
source while

    COP > electricity price x efficiency ÷ gas price  (``break_even_cop``)

Each finished day is judged per heat source:

- every boiler run: the gas it burnt at the gas price, against the same
  heat from the heat pump at that hour's electricity price and the COP
  the heat pump reaches at the run's outdoor temperature;
- every hour the heat pump ran: its kWh at the hour's price, against the
  same heat (kWh x the hour's COP) from the boiler.

``lost``: what the more expensive source cost above the cheaper one;
``right_share``: the share of the day's heat made by the cheaper source.
A source counts as right within ``MARGIN`` (prices and COP are not exact).

Pure: no Home Assistant import (engine rule).
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from . import boiler_gas as bg

COST_VERSION = 1
ETA_DEFAULT = 0.9           # a condensing boiler on the lower heating value
MARGIN = 0.03               # within 3 % both sources are right
MIN_HEAT_KWH = 0.2          # a run or hour below this is not judged
COP_RANGE = (1.0, 8.0)


def _r(x: float | None, n: int = 3) -> float | None:
    return None if x is None else round(x, n)


def gas_per_kwh(price: float | None, unit: str | None, cv: float) -> float | None:
    """A gas price per meter unit (EUR/m³ for a m³ meter) as EUR per kWh."""
    if price is None:
        return None
    per = bg.to_kwh(1.0, unit, cv)
    return price / per if per else None


def _cop(c: float | None) -> float | None:
    return c if c is not None and COP_RANGE[0] <= c <= COP_RANGE[1] else None


def compare(el: float | None, gas: float | None, eta: float, cop: float | None) -> dict[str, Any]:
    """The cost of a kWh of heat from both sources now."""
    cop = _cop(cop)
    out: dict[str, Any] = {"hp": None, "boiler": None, "break_even_cop": None, "cheaper": None, "cop": _r(cop, 2)}
    if el is None or gas is None or gas <= 0 or eta <= 0:
        return out
    out["boiler"] = _r(gas / eta, 4)
    out["break_even_cop"] = _r(el * eta / gas, 2)
    if cop is not None:
        out["hp"] = _r(el / cop, 4)
        out["cheaper"] = "heat_pump" if el / cop <= gas / eta else "boiler"
    return out


def judge_runs(runs: Iterable[Mapping[str, Any]], *, el_at: Callable[[float], float | None],
               gas_at: Callable[[float], float | None], eta: float,
               cop_at: Callable[[Mapping[str, Any]], float | None], cv: float) -> list[dict[str, Any]]:
    """Boiler runs: the gas paid (EUR per kWh of gas) against the heat pump
    for the same heat."""
    out = []
    for r in runs:
        heat = float(r.get("heat_kwh") or 0.0)
        ts = float(r["start_ts"])
        el, gas, cop = el_at(ts), gas_at(ts), _cop(cop_at(r))
        if heat < MIN_HEAT_KWH or el is None or gas is None or cop is None:
            continue
        g = bg.to_kwh(float(r["gas"]), r.get("unit"), cv) if r.get("gas") is not None else None
        measured = g is not None
        g = heat / eta if g is None else g                     # no meter for this run: by the efficiency
        cost, alt = g * gas, heat / cop * el
        out.append({"src": "boiler", "ts": float(r["start_ts"]), "heat": heat, "cost": cost, "alt": alt,
                    "measured": measured})
    return out


def judge_hours(hours: Mapping[float, tuple[float | None, float | None, float | None, float | None]], *,
                eta: float) -> list[dict[str, Any]]:
    """Heat pump hours (hour start -> kWh, COP, electricity price, gas price
    per kWh): paid against the boiler."""
    out = []
    for h, (kwh, cop, el, gas) in sorted(hours.items()):
        cop = _cop(cop)
        if kwh is None or el is None or gas is None or cop is None or kwh * cop < MIN_HEAT_KWH:
            continue
        heat = kwh * cop
        out.append({"src": "heat_pump", "ts": h, "heat": heat, "cost": kwh * el, "alt": heat / eta * gas})
    return out


def day_item(day: str, items: Sequence[Mapping[str, Any]], *, eta: float, eta_source: str) -> dict[str, Any]:
    base: dict[str, Any] = {"v": COST_VERSION, "day": day, "eta": _r(eta), "eta_source": eta_source}
    if not items:
        return {**base, "reason": "no_data"}
    out: dict[str, Any] = {**base, "reason": None}
    heat = 0.0
    right = 0.0
    for src in ("heat_pump", "boiler"):
        sel = [i for i in items if i["src"] == src]
        h = sum(i["heat"] for i in sel)
        cost = sum(i["cost"] for i in sel)
        lost = sum(max(0.0, i["cost"] - i["alt"]) for i in sel)
        ok = sum(i["heat"] for i in sel if i["cost"] <= i["alt"] * (1 + MARGIN))
        out[src] = {"heat_kwh": _r(h), "cost": _r(cost, 4), "lost": _r(lost, 4), "n": len(sel),
                    "eur_per_kwh_heat": _r(cost / h, 4) if h > 0 else None}
        heat += h
        right += ok
    boiler = [i for i in items if i["src"] == "boiler"]
    out["boiler"]["measured_runs"] = sum(i.get("measured") is True for i in boiler)
    out["boiler"]["estimated_runs"] = sum(i.get("measured") is False for i in boiler)
    out["boiler"]["unknown_runs"] = len(boiler) - out["boiler"]["measured_runs"] - out["boiler"]["estimated_runs"]
    out["heat_kwh"] = _r(heat)
    out["cost"] = _r(out["heat_pump"]["cost"] + out["boiler"]["cost"], 4)
    out["lost"] = _r(out["heat_pump"]["lost"] + out["boiler"]["lost"], 4)
    out["right_share"] = _r(right / heat) if heat > 0 else None
    return out


def aggregate(items: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    days = [i for i in items if i.get("reason") is None]
    heat = sum(float(i["heat_kwh"]) for i in days)
    right = sum(float(i["right_share"]) * float(i["heat_kwh"]) for i in days if i.get("right_share") is not None)
    per = {src: {"heat_kwh": _r(sum(float(i[src]["heat_kwh"]) for i in days)),
                 "cost": _r(sum(float(i[src]["cost"]) for i in days), 2),
                 "lost": _r(sum(float(i[src]["lost"]) for i in days), 2)} for src in ("heat_pump", "boiler")}
    for key in ("measured_runs", "estimated_runs"):
        per["boiler"][key] = sum(int(i["boiler"].get(key, 0)) for i in days)
    per["boiler"]["unknown_runs"] = sum(
        int(i["boiler"].get("unknown_runs", i["boiler"].get("n", 0))) for i in days
    )
    return {"days": len(days), "heat_kwh": _r(heat), "cost": _r(sum(float(i["cost"]) for i in days), 2),
            "lost": _r(sum(float(i["lost"]) for i in days), 2),
            "right_share": _r(right / heat) if heat > 0 else None, **per}


# ---------- #644 PR 3: the best switch-over temperature ----------

T_SCAN = (-25.0, 20.0)
T_STEP = 0.5
SETTING_TOLERANCE_K = 1.5     # a setting this close to the best switch-over is fine


def switch_over(cop_at: Callable[[float], float | None], *, el: float | None, gas: float | None, eta: float,
                setting: float | None = None) -> dict[str, Any]:
    """The outdoor temperature above which the heat pump makes heat for
    less than the boiler, at these prices (``el`` EUR/kWh paid, ``gas``
    EUR per kWh of gas): the lowest temperature where COP >= the
    break-even COP and stays at or above it over the measured range. ``always``: one source wins over the whole range.
    ``setting``: the unit's bivalent switch-over (field setting C-03),
    judged against it (``lower`` / ``raise`` / ``keep``; ``lowest`` when the
    heat pump is cheaper over the whole measured range)."""
    out: dict[str, Any] = {"t_switch": None, "break_even_cop": None, "always": None, "action": None,
                           "setting": setting, "el": _r(el, 4), "gas": _r(gas, 4), "eta": _r(eta)}
    if el is None or gas is None or gas <= 0 or el <= 0 or eta <= 0:
        out["reason"] = "no_price"
        return out
    be = el * eta / gas
    out["break_even_cop"] = _r(be, 2)
    pts = []
    t = T_SCAN[0]
    while t <= T_SCAN[1] + 1e-9:
        c = _cop(cop_at(t))
        if c is not None:
            pts.append((t, c))
        t += T_STEP
    if not pts:
        out["reason"] = "no_cop"
        return out
    out["reason"] = None
    cheaper = [t for t, c in pts if c >= be]
    if len(cheaper) == len(pts):
        out["always"] = "heat_pump"
    elif not cheaper:
        out["always"] = "boiler"
    elif any(t > cheaper[0] and c < be for t, c in pts):
        # C-03 is one threshold; it cannot represent a cheaper cold pocket
        # followed by a temperature band where the boiler wins again.
        out["reason"] = "non_monotonic_cost"
        return out
    else:
        out["t_switch"] = cheaper[0]
    best = out["t_switch"] if out["t_switch"] is not None else (pts[0][0] if out["always"] == "heat_pump" else None)
    if setting is not None and best is not None:
        if out["always"] == "heat_pump":     # cheaper at every measured temperature
            out["action"] = "lowest" if setting > best + SETTING_TOLERANCE_K else "keep"
        elif setting > best + SETTING_TOLERANCE_K:
            out["action"] = "lower"
        elif setting < best - SETTING_TOLERANCE_K:
            out["action"] = "raise"
        else:
            out["action"] = "keep"
    return out
