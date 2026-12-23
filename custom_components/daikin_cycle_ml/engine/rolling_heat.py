"""A continuously refreshed 24-hour view. Never extrapolate an entity quote."""
from __future__ import annotations

import datetime as dt
from typing import Any

from . import day_plan as dp


def coordinate(plan: dict[str, Any], native: list[float]) -> None:
    """Reserve both original and proposed tank slots before discretionary heat."""
    actions = plan["actions"]
    water = [(t, t+dp.H) for t in native]
    water += [(a["start"], a["end"]) for a in actions if a["kind"] == "dhw_reheat"]
    plan["tank_reservations"] = sorted({t for t, _ in water})
    deferred = []
    solar = []
    for a in actions:
        if a["kind"] == "solar_boost":
            if any(a["start"] < end and start < a["end"] for start, end in water):
                deferred.append({"kind": a["kind"], "reason": "hot_water_priority"})
            else:
                solar.append((a["start"], a["end"]))
    heating = ("preheat", "coast")
    for a in actions:
        if a["kind"] not in heating:
            continue
        if any(a["start"] < end and start < a["end"] for start, end in water + solar):
            reason = "hot_water_priority" if any(a["start"] < y and x < a["end"] for x, y in water) else "solar_priority"
            deferred.extend({"kind": k, "reason": reason} for k in heating)
            # Removing either half invalidates the whole predicted trajectory.
            plan.update(hp_plan=[], room_plan=[], defrost_shift=None, house={"ok": False, "reason": reason})
            plan["estimates"].update(heat_kwh=None, heating_el_kwh=None, cop=None, heating_cost=None)
            break
    excluded = {item["kind"] for item in deferred}
    plan["deferred"] = deferred
    plan["actions"] = [a for a in actions if a["kind"] not in excluded]
    plan["next"] = next((a for a in plan["actions"] if a["kind"] in (*heating, "solar_boost", "dhw_reheat")), None)
    if excluded:
        plan.update(saving_cost=None, saving_kwh=None)


def build(day: dt.date, tz: dt.tzinfo, now: float, inp: dict[str, Any],
          tomorrow: dict[str, Any], pv: dict[float, float], risk: list[dict[str, Any]]) -> dict[str, Any]:
    hours = [now+i*dp.H for i in range(24)]
    end = now + 24*dp.H
    dhw = dict(inp["dhw"])
    sources = (inp["dhw"], tomorrow)
    # Only complete hours can be replanned. A native slot already in progress
    # or crossing the end of the horizon still reserves the compressor.
    dhw["reheats"] = sorted({t for source in sources for t in source.get("reheats", [])
                              if now <= t and t+dp.H <= end})
    dhw["native_reheats"] = sorted({t for source in sources
                                    for t in source.get("native_reheats", source.get("reheats", []))
                                    if t < end and now < t+dp.H})
    # Integrate hourly PV energy over the new boundaries. Gaps stay unknown.
    solar = {**inp["solar_wh"], **pv}
    points: list[tuple[float, float | None]] = sorted({**{ts+dp.H: None for ts in solar}, **solar}.items())
    blended = {h: v for h in hours if (v := dp.step_mean(points, h, h+dp.H, complete=True)) is not None}
    spl = dict(inp.get("solar_plan") or {})
    if spl.get("ok") and not now <= spl["start"] < spl["end"] <= end:
        spl["ok"] = False
    data = dict(inp, planning_hours=hours, listed_only=True, dhw=dhw, solar_wh=blended, solar_plan=spl,
                prices=inp["prices"] if inp["price_kind"] in ("fixed", "dynamic") else inp.get("published") or [],
                defrost_risk={x["ts"]: x["cycle_fraction"] for x in risk})
    plan = dp.build(day=day, tz=tz, now=now, inp=data)
    plan["defrost_outlook"] = risk
    coordinate(plan, dhw["native_reheats"])
    # Get the end from the accepted power trajectory, after priority deferrals
    # may have withheld the estimates. Zero-power hours still belong to it.
    modeled = plan["hp_plan"]
    plan["heating_estimate_end"] = modeled[-1]["ts"] + dp.H if modeled else None
    return plan
