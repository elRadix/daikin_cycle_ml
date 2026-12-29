"""DCM's own plan for Room start/stop: when heating rests and when it runs (#1912).

What EMHASS does for a home that has it, from the values DCM learned itself: heat loss, heat storage, the least
heat the compressor makes, COP, price and spare solar power. Heating is on or off here, as Room start/stop
switches it, and each start costs something, so the plan prefers longer runs. Pure rules, no Home Assistant."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from math import isfinite
from typing import Any, NamedTuple

from .native_trim_preferences import InputSpec

FOLLOW = InputSpec("follow_day_plan", "boolean", False)
STEP_S = 1800
MIN_STEPS = 6                # three hours: a shorter view says nothing
START_COST_S = 180           # one start costs as much as 3 minutes at full power, as in the EMHASS plan (#1893)
MAX_AGE_S = 2700.0           # DCM plans every 15 minutes
OUTSIDE_COST = 5.0           # per K outside the margin per hour, well above any price
GRID_K = 0.05


class Step(NamedTuple):
    price: float             # per kWh of electricity, spare solar power already counted
    outdoor_c: float
    target_c: float
    heat_kw: float           # what the heat pump makes while it runs
    cop: float
    stays_on: bool = False   # too cold to stop


class _Path(NamedTuple):
    cost: float
    room_c: float
    chain: tuple[Any, bool] | None


def stays_on(room: Mapping[str, Any], outdoor_c: float) -> bool:
    """Too cold for Room start/stop to end heating."""
    return bool(outdoor_c <= room["frost_guard"] or (room["only_above_turnover"] and outdoor_c <= room["turnover_fallback"] - .5))


def run_heat_kw(fit: Mapping[str, Any], target_c: float, outdoor_c: float) -> float | None:
    """The heat of a running heat pump: its least heat, or what the house loses when that is more."""
    least = fit.get("pmin") or {}
    if not isinstance(least.get("a_kw"), (int, float)) or not isinstance(fit.get("ua_w_k"), (int, float)):
        return None
    made = least["a_kw"] + (least.get("b_kw_per_k") or 0.0) * outdoor_c
    lost = (fit["ua_w_k"] * (target_c - outdoor_c) - float(fit.get("gains_w") or 0.0)) / 1000.0
    return float(max(made, lost)) if made > 0 else None


def solve(steps: Sequence[Step], *, room_c: float, ua_kw_k: float, capacity_kwh_k: float, gains_kw: float,
          margin_k: float, start_kwh: float, run_steps: int, rest_steps: int, running: bool, held_steps: int) -> list[bool] | None:
    """On or off per step at the lowest cost, with the room inside ``margin_k`` of its target."""
    if len(steps) < MIN_STEPS or not all(isfinite(x) for s in steps for x in s[:5]) or min(ua_kw_k, capacity_kwh_k) <= 0:
        return None
    h, need = STEP_S / 3600.0, (max(1, rest_steps), max(1, run_steps))
    start_cost = start_kwh * max(0.0, sum(s.price for s in steps) / len(steps))
    states = {(0, running, min(held_steps, need[running])): _Path(0.0, room_c, None)}
    for s in steps:
        ahead: dict[tuple[int, bool, int], _Path] = {}
        for (_, was, held), path in states.items():
            for on in (False, True):
                if on != was and held < need[was]:
                    continue
                # Frost/turnover protection is a constraint, never a price
                # penalty. Honour an existing mandatory rest, then request heat.
                if s.stays_on and not on and (was or held >= need[False]):
                    continue
                end = path.room_c + h * ((s.heat_kw if on else 0.0) + gains_kw - ua_kw_k * (path.room_c - s.outdoor_c)) / capacity_kwh_k
                cost = path.cost + (s.heat_kw / s.cop * h * s.price if on else 0.0) + (start_cost if on and not was else 0.0)
                over = max(0.0, s.target_c - margin_k - end) + (max(0.0, end - s.target_c - margin_k) if on and not s.stays_on else 0.0)
                cost += OUTSIDE_COST * h * over
                key = (round(end / GRID_K), on, min(need[on], held + 1 if on == was else 1))
                if key not in ahead or cost < ahead[key].cost:
                    ahead[key] = _Path(cost, end, (path.chain, on))
        states = ahead
    # Heat that is still in the house at the end is worth what it cost.
    worth = capacity_kwh_k * max(0.0, sum(s.price / s.cop for s in steps) / len(steps))
    chain = min(states.values(), key=lambda p: p.cost - worth * p.room_c).chain
    found: list[bool] = []
    while chain:
        chain, on = chain
        found.append(on)
    return found[::-1]


def build(*, now: float, room_c: float | None, target_at: Callable[[float, float], float | None], fit: Mapping[str, Any],
          cooldown: Mapping[str, Any], price_at: Callable[[float, float], float | None],
          outdoor_at: Callable[[float, float], float | None], spare_at: Callable[[float], float],
          export_price: float | None, cop_at: Callable[[float], float], hp_max_kw: float, room: Mapping[str, Any],
          until: float) -> dict[str, Any] | None:
    """The blocks of rest and heating from now on, None while DCM does not know the home well enough.

    ``room`` holds the settings of Room start/stop with its state now. The first unknown price or forecast ends the view."""
    from .day_plan import solar_price  # pylint: disable=import-outside-toplevel

    ua = fit.get("ua_w_k") if fit.get("published") else None
    capacity = cooldown.get("capacity_kwh_k") if cooldown.get("published") else None
    if room_c is None or not ua or not capacity:
        return None
    steps: list[Step] = []
    at = now
    while at + STEP_S <= until:
        price, outside = price_at(at, at + STEP_S), outdoor_at(at, at + STEP_S)
        target = None if outside is None else target_at(at, outside)
        heat = None if outside is None or target is None else run_heat_kw(fit, target, outside)
        if price is None or outside is None or target is None or heat is None:
            break
        cop = cop_at(outside)
        steps.append(Step(solar_price(price, spare_at(at), export_price, heat / cop), outside, target, heat, cop, stays_on(room, outside)))
        at += STEP_S
    minutes = STEP_S / 60
    found = solve(steps, room_c=room_c, ua_kw_k=ua / 1000.0, capacity_kwh_k=capacity, gains_kw=float(fit.get("gains_w") or 0.0) / 1000.0,
                  margin_k=float(room["hysteresis"]), start_kwh=hp_max_kw * START_COST_S / 3600.0,
                  run_steps=-int(-room["min_on_minutes"] // minutes), rest_steps=-int(-room["min_off_minutes"] // minutes),
                  running=room["running"], held_steps=int(room["held_min"] // minutes))
    if found is None:
        return None
    blocks: list[dict[str, Any]] = []
    for i, on in enumerate(found):
        if not blocks or blocks[-1]["on"] is not on:
            blocks.append({"start": now + i * STEP_S, "end": 0.0, "on": on})
        blocks[-1]["end"] = now + (i + 1) * STEP_S
    return {"ts": now, "blocks": blocks}


def asks(plan: Any, now: float, run_s: float, rest_s: float) -> str | None:
    """What the plan wants now: "heat" or "rest". None without a current plan or when too little of its block remains."""
    if not isinstance(plan, Mapping) or not 0 <= now - plan["ts"] <= MAX_AGE_S:
        return None
    for block in plan["blocks"]:
        if block["start"] <= now < block["end"]:
            return ("heat" if block["on"] else "rest") if block["end"] - now >= (run_s if block["on"] else rest_s) else None
    return None
