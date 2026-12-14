"""#644 PR 1: gas per boiler run and the boiler's measured efficiency.

A hybrid's boiler run is followed once a minute (``step``): the heat it
delivers (flow x ΔT of the indoor unit) and the gas meter at its start
and end. Gas meters report late (DSMR every 5 min, older meters hourly),
so a run closes one meter interval (learned from the reading changes, at
least ``TAIL_S``) after the boiler stopped, at the latest ``TAIL_MAX_S``. Gas in m³ becomes kWh with the calorific value
(option, default ``CV_DEFAULT``; Belgium and the Netherlands about
10.5-11.5 kWh/m³).

``efficiency`` = heat delivered / gas burnt over the runs with enough of
both; outside ``ETA_RANGE`` it is reported as implausible (wrong meter,
calorific value or flow), not used.

No Home Assistant import (engine rule).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

CV_DEFAULT = 11.0          # kWh per m³
TAIL_S = 900               # wait for the meter after the boiler stopped
TAIL_MAX_S = 2 * 3600      # hourly meters: close at the latest after 2 h
MAX_DT_S = 300             # a longer gap between samples adds no heat
MIN_GAS_KWH = 0.5
MIN_HEAT_KWH = 0.3
MIN_RUNS = 3
ETA_RANGE = (0.5, 1.15)    # condensing boilers reach about 1.05 on the lower heating value
MAX_RUNS = 200
_UNIT_KWH = {"kwh": 1.0, "wh": 0.001, "mwh": 1000.0, "mj": 1 / 3.6, "gj": 1000 / 3.6}
_UNIT_VOL = {"m³": 1.0, "m3": 1.0, "ft³": 0.0283168, "ft3": 0.0283168, "ccf": 2.83168, "l": 0.001}


def to_kwh(delta: float, unit: str | None, cv: float) -> float | None:
    """A meter difference in kWh; None for an unknown unit."""
    u = str(unit or "").strip().lower()
    if u in _UNIT_KWH:
        return delta * _UNIT_KWH[u]
    if u in _UNIT_VOL:
        return delta * _UNIT_VOL[u] * cv
    return None


def new_state() -> dict[str, Any]:
    return {"open": None, "runs": []}


def normalize(raw: Any) -> dict[str, Any]:
    st = new_state()
    if isinstance(raw, Mapping):
        st["open"] = raw.get("open") if isinstance(raw.get("open"), Mapping) else None
        st["runs"] = [r for r in raw.get("runs") or [] if isinstance(r, Mapping)][-MAX_RUNS:]
    return st


def _close(state: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    g0, g1 = run.get("gas0"), run.get("gas1")
    gas = None if g0 is None or g1 is None or run.get("meter_invalid") else round(max(0.0, float(g1) - float(g0)), 4)
    done = {"start_ts": run["start_ts"], "end_ts": run["stop_ts"], "heat_kwh": round(run["heat"], 3),
            "gas": gas, "unit": run.get("unit")}
    if run.get("t_n"):                                     # #644 PR 2: outdoor mean of the run
        done["t_out"] = round(run["t_sum"] / run["t_n"], 1)
    state["runs"] = [*state["runs"], done][-MAX_RUNS:]
    state["open"] = None
    return done


def step(state: dict[str, Any], *, now: float, boiler_on: bool, gas: float | None,
         unit: str | None, heat_kw: float | None, t_out: float | None = None,
         meter: str | None = None) -> dict[str, Any] | None:
    """Follow the boiler; returns a run when it closes."""
    run = state.get("open")
    unit = str(unit or "").strip().lower() or None
    if to_kwh(1.0, unit, CV_DEFAULT) is None:
        gas = None
    if boiler_on:
        if run is None or run.get("stop_ts") is not None and run["stop_ts"] < now:
            if run is not None and run.get("stop_ts") is not None:   # a new run within the tail
                _close(state, run)
            run = {"start_ts": now, "stop_ts": None, "last": now, "heat": 0.0,
                   "gas0": gas, "gas1": gas, "unit": unit, "meter": meter, "changes": []}
            state["open"] = run
            return None
        dt = min(MAX_DT_S, max(0.0, now - run["last"]))
        run["heat"] += max(0.0, heat_kw or 0.0) * dt / 3600.0
        run["last"] = now
        if t_out is not None:
            run["t_sum"] = run.get("t_sum", 0.0) + t_out
            run["t_n"] = run.get("t_n", 0) + 1
        _reading(run, now, gas, unit, meter)
        return None
    if run is None:
        return None
    if run.get("stop_ts") is None:
        run["stop_ts"] = now
    _reading(run, now, gas, unit, meter)
    ch = run.get("changes") or []
    cadence = ch[-1] - ch[-2] if len(ch) >= 2 else TAIL_MAX_S
    waited = now - run["stop_ts"]
    if waited >= min(TAIL_MAX_S, max(TAIL_S, cadence + 60)) or (waited >= TAIL_S and run.get("gas0") is None):
        return _close(state, run)
    return None


def _reading(run: dict[str, Any], now: float, gas: float | None, unit: str | None,
             meter: str | None) -> None:
    if run.get("meter_invalid"):
        return
    if (run.get("meter") is not None and meter is not None and run["meter"] != meter) or (
        run.get("unit") is not None and unit is not None and str(run["unit"]).strip().lower() != unit
    ):
        run["meter_invalid"] = True
        return
    if gas is None:
        return
    if run.get("gas0") is None:
        run["gas0"] = gas
        run["unit"] = unit
        run["meter"] = meter
    if run.get("gas1") is not None and gas < run["gas1"]:
        run["meter_invalid"] = True
        return
    if run.get("gas1") is not None and gas != run["gas1"]:
        run["changes"] = [*(run.get("changes") or []), now][-2:]
    run["gas1"] = gas


def efficiency(runs: Sequence[Mapping[str, Any]], cv: float) -> dict[str, Any]:
    used = []
    for r in runs:
        g = to_kwh(float(r["gas"]), r.get("unit"), cv) if r.get("gas") is not None else None
        if g is not None and g >= MIN_GAS_KWH and float(r.get("heat_kwh") or 0) >= MIN_HEAT_KWH:
            used.append((float(r["heat_kwh"]), g))
    out: dict[str, Any] = {"eta": None, "runs": len(used), "gas_kwh": round(sum(g for _, g in used), 2),
                           "heat_kwh": round(sum(h for h, _ in used), 2), "reason": None}
    if len(used) < MIN_RUNS:
        out["reason"] = "few_runs"
        return out
    eta = out["heat_kwh"] / out["gas_kwh"]
    if not ETA_RANGE[0] <= eta <= ETA_RANGE[1]:
        out["reason"] = "implausible"
        out["eta_raw"] = round(eta, 3)
        return out
    out["eta"] = round(eta, 3)
    return out


def since(runs: Sequence[Mapping[str, Any]], start: float, cv: float) -> dict[str, Any]:
    """Gas (kWh) and heat of the runs that started after ``start``."""
    sel = [r for r in runs if float(r["start_ts"]) >= start]
    gas = [to_kwh(float(r["gas"]), r.get("unit"), cv) for r in sel if r.get("gas") is not None]
    return {"runs": len(sel), "gas_kwh": round(sum(g for g in gas if g is not None), 2),
            "heat_kwh": round(sum(float(r.get("heat_kwh") or 0) for r in sel), 2)}
