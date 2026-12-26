"""Read-only comparable battery-charge scenarios over evidenced intervals.

The charge-only model deliberately keeps all other demands, battery reserve,
and the end-of-horizon battery stock identical. It does not predict inverter
self-consumption/discharge, command equipment or replace the heat plan.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

EPS = 1e-8
H = 3600.0


@dataclass(frozen=True)
class Slot:
    """AC-side kWh and a paid import tariff for one explicit interval."""

    start: float
    end: float
    pv: float
    house: float
    heat: float
    water: float
    ev: float
    price: float

    @property
    def load(self) -> float:
        return self.house + self.heat + self.water + self.ev

    @property
    def duration(self) -> float:
        return (self.end - self.start) / H


def number(value: Any) -> float | None:
    """No boolean, strings, NaN or infinity in an energy receipt."""
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def complete(slots: Sequence[Slot]) -> bool:
    """Every slot participates exactly once, with no missing/gapped input."""
    return bool(slots) and all(
        all(number(v) is not None for v in (s.start, s.end, s.pv, s.house, s.heat, s.water, s.ev, s.price))
        and 0 < s.duration <= 1 and min(s.pv, s.house, s.heat, s.water, s.ev) >= 0
        and (i == 0 or slots[i - 1].end == s.start)
        for i, s in enumerate(slots)
    )


def _spare(s: Slot) -> float:
    return max(0.0, s.pv - s.load)


def _import(s: Slot) -> float:
    return max(0.0, s.load - s.pv)


def _room(s: Slot, max_kw: float, limit_kw: float | None) -> float:
    """Modeled average only, not a measured/predicted quarter-hour peak."""
    cap = max_kw * s.duration
    return cap if limit_kw is None else min(cap, max(0.0, limit_kw * s.duration - _import(s)))


def _night_grid(slots: Sequence[Slot], amount: float, max_kw: float,
                limit_kw: float | None) -> dict[float, float] | None:
    """Use the least-cost actual available intervals, even negative rates."""
    charges = {}
    for s in sorted(slots, key=lambda x: (x.price, x.start)):
        take = min(amount, _room(s, max_kw, limit_kw))
        if take > EPS:
            charges[s.start] = take
            amount -= take
    return charges if amount <= EPS else None


def _scenario(slots: Sequence[Slot], *, stored: float, night_goal: float, final_goal: float,
              efficiency: float, max_kw: float, limit_kw: float | None,
              dawn: float, export_rate: float | None) -> dict[str, Any] | None:
    # Only genuine no-production overnight intervals can charge from grid.
    night = [s for s in slots if s.end <= dawn]
    grid = _night_grid(night, max(0.0, night_goal - stored) / efficiency, max_kw, limit_kw)
    if grid is None:
        return None
    rows: list[dict[str, float]] = []
    morning = stored
    for s in slots:
        grid_charge = grid.get(s.start, 0.0)
        pv_charge = min(_spare(s), max_kw * s.duration - grid_charge,
                        max(0.0, final_goal - stored) / efficiency) if s.start >= dawn else 0.0
        direct = min(s.pv, s.load)
        stored += (grid_charge + pv_charge) * efficiency
        if s.end <= dawn:
            morning = stored
        rows.append({"start": s.start, "end": s.end, "house_kwh": s.house, "heat_kwh": s.heat,
                     "water_kwh": s.water, "ev_kwh": s.ev, "pv_kwh": s.pv, "pv_direct_kwh": direct,
                     "pv_charge_kwh": pv_charge, "grid_charge_kwh": grid_charge,
                     "grid_import_kwh": _import(s) + grid_charge,
                     "export_kwh": max(0.0, s.pv - direct - pv_charge), "stored_kwh": stored})
    if stored + EPS < final_goal:
        return None
    gross = sum(r["grid_import_kwh"] * s.price for r, s in zip(rows, slots, strict=True))
    net = None if export_rate is None else gross - sum(r["export_kwh"] for r in rows) * export_rate
    return {"morning_kwh": morning, "end_kwh": stored,
            "grid_charge_kwh": sum(grid.values()), "grid_import_kwh": sum(r["grid_import_kwh"] for r in rows),
            "pv_charge_kwh": sum(r["pv_charge_kwh"] for r in rows), "import_cost": gross,
            "net_energy_cost": net, "export_kwh": sum(r["export_kwh"] for r in rows),
            "window": [{"start": r["start"], "end": r["end"], "kwh": r["grid_charge_kwh"]}
                       for r in rows if r["grid_charge_kwh"] > EPS], "rows": rows}


def compare(slots: Sequence[Slot], *, capacity: float, soc: float, target_soc: float,
            reserve_soc: float, efficiency: float, max_kw: float, dawn: float,
            limit_kw: float | None = None, export_rate: float | None = None) -> dict[str, Any]:
    """Compare a target before sun with a lower grid target supplied by later PV.

    Both alternatives must end with the same target stock. No dispatch or
    device setting is produced. Reject impossible initial reserve/target,
    partial forecasts and unverified opportunity cost before recommending.
    """
    if not complete(slots) or any(number(v) is None for v in
            (capacity, soc, target_soc, reserve_soc, efficiency, max_kw, dawn)):
        return {"status": "withheld", "reason": "inputs"}
    if (not capacity > 0 or not 0 <= reserve_soc <= soc <= 100 or not reserve_soc <= target_soc <= 100
            or not 0 < efficiency <= 1 or not max_kw > 0
            or (limit_kw is not None and (number(limit_kw) is None or limit_kw <= 0))
            or (export_rate is not None and number(export_rate) is None)):
        return {"status": "withheld", "reason": "reserve"}
    if (not slots[0].start < dawn < slots[-1].end
            or dawn not in {s.end for s in slots}
            or any(s.pv > EPS for s in slots if s.end <= dawn)):
        return {"status": "withheld", "reason": "night"}
    stored = capacity * soc / 100
    final = max(stored, capacity * target_soc / 100)
    args: dict[str, Any] = dict(stored=stored, final_goal=final, efficiency=efficiency, max_kw=max_kw,
                limit_kw=limit_kw, dawn=dawn, export_rate=export_rate)
    baseline = _scenario(slots, night_goal=final, **args)
    if baseline is None:
        return {"status": "withheld", "reason": "unreachable"}
    if export_rate is None:
        # Import-only arithmetic is not a valid basis for proposing a shift
        # between paid import and potentially remunerated export.
        return {"status": "withheld", "reason": "export_price"}
    best = baseline
    # Include the exact current/target values, not just a percent lattice.
    for level in sorted({soc, *(float(i) for i in range(math.ceil(soc), math.ceil(target_soc), 5))}):
        prospect = _scenario(slots, night_goal=capacity * level / 100, **args)
        if prospect is not None and prospect["net_energy_cost"] < best["net_energy_cost"] - EPS:
            best = prospect
    def compact(row: dict[str, Any]) -> dict[str, Any]:
        return {k: round(v, 3) if isinstance(v, float) else v for k, v in row.items()}
    return {"status": "estimated", "basis": "charge_only_scenario", "target_soc": target_soc,
            "reserve_soc": reserve_soc, "current_soc": soc, "proposed_soc": round(best["morning_kwh"] / capacity * 100, 1),
            "dawn": dawn, "end": slots[-1].end, "baseline": compact(baseline), "proposed": compact(best),
            "energy_cost_difference": round(baseline["net_energy_cost"] - best["net_energy_cost"], 3),
            "grid_charge_difference_kwh": round(baseline["grid_charge_kwh"] - best["grid_charge_kwh"], 3),
            "incremental_demand_cost": None, "capacity_limit_kw": limit_kw}
