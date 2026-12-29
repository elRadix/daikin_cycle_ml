"""#652 phase 1: what each function gained, per day (the control ledger).

One row per controller and finalised day on which it controlled. Its
``kwh_delta`` (positive = saved, negative = lost, never hidden) comes from:

- ``modelled`` (comfort trim, role ``lwt_offset``): the heat of the day at
  the trimmed water temperature against the same heat without the trim, the
  COP scaled with the Carnot ratio at the day's mean water and outdoor
  temperature (the Carnot factor cancels in the ratio);
- ``measured``: the day's saving against the frozen baseline (#639) times
  the share of the day the controller ran, after the modelled parts; when
  more functions ran that day the rest is split between them (``shared``).
  #1883: a hot-water function gets the hot-water part, a heating function
  the heating part with the heat that was not needed (``less_heat_kwh``);
- ``none``: the day was not judged (its ``reason``); the row still counts
  the actions.

``cost_delta`` is ``kwh_delta`` x the day's import price when one is known
(fixed tariff or the mean of a price entity). A built-in function comes in as a
controller with ``spans`` (its time on Automatic). Inactive functions write no
rows; nothing is extrapolated over time a function did not run.

Pure module: no Home Assistant imports.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from typing import Any

from . import savings as sv
from .control_tracker import BLUEPRINT_ROLES, DHW_ROLES

KELVIN = 273.15
MIN_LIFT_K = 5.0            # below this the Carnot ratio is not meaningful
HIGH_DAYS, MEDIUM_DAYS = 28, 14
MODELLED_ROLES = frozenset({"lwt_offset"})
HEAT_ROLES = frozenset({"lwt_offset", "start_stop", "turnover_guard", "curve", "solar_boost", "price_shift"})
METHODS = ("modelled", "measured", "shared", "none")


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _bounds(day: str, tz: dt.tzinfo | None) -> tuple[float, float]:
    d = dt.date.fromisoformat(day)
    return (dt.datetime.combine(d, dt.time(), tzinfo=tz).timestamp(),
            dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), tzinfo=tz).timestamp())


def spans(c: Mapping[str, Any], now: float) -> list[tuple[float, float]]:
    """When a controller ran: the times of a built-in function, or a blueprint's reports."""
    return list(c["spans"]) if "spans" in c else sv.spans_of({"": c}, now)


def built_in(automatic: Mapping[str, Sequence[tuple[float, float]]]) -> dict[str, dict[str, Any]]:
    """#1883: the built-in functions that heat the house or the water, as controllers."""
    return {name: {"blueprint": name, "role": role, "spans": times} for name, times in automatic.items()
            if (role := BLUEPRINT_ROLES.get(name)) in HEAT_ROLES | DHW_ROLES}


def mean_value(actions: Sequence[Mapping[str, Any]], start: float, end: float) -> float | None:
    """Time-weighted value of the written numbers over ``start``..``end``,
    from the last write before ``start`` (0 before the first write)."""
    pts = sorted((float(a["ts"]), v) for a in actions
                 if a.get("kind") in {"step", "stop", "start", "hold", "release", "sync"}
                 and (v := _num(a.get("new"))) is not None and _num(a.get("ts")) is not None)
    if not pts or pts[0][0] >= end:
        return None
    cur = next((v for t, v in reversed(pts) if t <= start), 0.0)
    total, last = 0.0, start
    for t, v in pts:
        if start < t < end:
            total += cur * (t - last)
            cur, last = v, t
    total += cur * (end - last)
    return total / (end - start)


def carnot_gain(el_kwh: float, lwt_c: float, t_out_c: float, offset_k: float) -> float | None:
    """Electricity saved by running ``offset_k`` (negative = cooler water)
    against the same heat at the untrimmed water temperature."""
    t_h, t_c = lwt_c + KELVIN, t_out_c + KELVIN
    t_u = t_h - offset_k                         # untrimmed water temperature
    if t_h - t_c < MIN_LIFT_K or t_u - t_c < MIN_LIFT_K:
        return None
    cop_trim, cop_untrim = t_h / (t_h - t_c), t_u / (t_u - t_c)
    return el_kwh * (cop_trim / cop_untrim - 1.0)


def day_rows(day: str, controllers: Mapping[str, Mapping[str, Any]], *, block: Mapping[str, Any] | None,
             heating: Mapping[str, Any] | None, t_out: float | None, price: float | None, now: float,
             tz: dt.tzinfo | None = None) -> list[dict[str, Any]]:
    """The ledger rows of ``day``. ``block``: the day's #639 savings block;
    ``heating``: the day's heating row data (el_kwh, lwt_mean)."""
    start, end = _bounds(day, tz)
    active: list[tuple[str, Mapping[str, Any], float]] = []
    for name, c in sorted(controllers.items()):
        share = sv.control_share(day, spans(c, now), tz)
        if share > 0:
            active.append((name, c, share))
    rows: list[dict[str, Any]] = []
    for name, c, share in active:
        acts = [a for a in c.get("actions") or () if start <= (_num(a.get("ts")) or 0.0) < end]
        rows.append({"day": day, "controller": name, "blueprint": str(c.get("blueprint") or ""),
                     "role": str(c.get("role") or "other"), "share": share,
                     "actions": sum(1 for a in acts if a.get("kind") in {"step", "stop", "start", "hold",
                                                                          "release", "sync"}),
                     "followed": sum(1 for a in acts if a.get("source") == "advice"),
                     "kwh_delta": None, "method": "none", "reason": None})
    h = heating or {}
    el, lwt = _num(h.get("el_kwh")), _num(h.get("lwt_mean"))
    modelled = 0.0
    for r, (_, c, _share) in zip(rows, active, strict=True):
        if r["role"] not in MODELLED_ROLES or "spans" in c:   # built-in: no offsets here, so measured
            continue
        off = mean_value(c.get("actions") or (), start, end)
        gain = (carnot_gain(el, lwt, t_out, off) if el and lwt is not None and t_out is not None
                and off is not None else None)
        if gain is not None:
            r.update(kwh_delta=round(gain, 3), method="modelled", offset_k=round(float(off or 0.0), 2))
            modelled += gain
        else:
            r["reason"] = "no_offset" if off is None else "no_heating"
    rest = [r for r in rows if r["method"] == "none" and r["reason"] is None]
    judged = block is not None and block.get("reason") is None
    less, water = (float((block or {}).get(k) or 0.0) for k in ("less_heat_kwh", "dhw_saved_kwh"))
    for r, (_, _, share) in zip(rows, active, strict=True):
        if r not in rest:
            continue
        if not judged:
            r["reason"] = (block or {}).get("reason") or "no_baseline"
            continue
        same = sum((o["role"] in DHW_ROLES) == (r["role"] in DHW_ROLES) for o in rest)
        gain = (water * share if r["role"] in DHW_ROLES     # less heat is already for the controlled hours
                else (float((block or {})["saved_kwh"]) - water - less) * share + less - modelled)
        r.update(kwh_delta=round(gain / same, 3), method="measured" if same == 1 else "shared")
        if r["role"] not in DHW_ROLES:
            r["less_heat_kwh"] = round(less / same, 3)      # #1918: the part from a cooler house
    for r in rows:
        r["cost_delta"] = round(r["kwh_delta"] * price, 3) if r["kwh_delta"] is not None and price is not None else None
    return rows


def _confidence(days: int) -> str:
    return "high" if days >= HIGH_DAYS else "medium" if days >= MEDIUM_DAYS else "low"


def aggregate(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One controller's rows of a period."""
    judged = [r for r in rows if r.get("kwh_delta") is not None]
    costs = [float(r["cost_delta"]) for r in judged if r.get("cost_delta") is not None]
    less = [float(r["less_heat_kwh"]) for r in judged if r.get("less_heat_kwh") is not None]
    return {
        "days": len(rows), "days_judged": len(judged),
        "kwh_delta": round(sum(float(r["kwh_delta"]) for r in judged), 2) if judged else None,
        "cost_delta": round(sum(costs), 2) if costs else None,
        "less_heat_kwh": round(sum(less), 2) if less else None,
        "actions": sum(int(r.get("actions") or 0) for r in rows),
        "followed": sum(int(r.get("followed") or 0) for r in rows),
        "methods": sorted({str(r["method"]) for r in judged}),
        "confidence": _confidence(len(judged)),
    }
