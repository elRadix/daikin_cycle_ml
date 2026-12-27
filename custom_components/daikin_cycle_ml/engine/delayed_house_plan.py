"""Bounded native-house dispatch with measured-state heat-arrival inertia.

This is an advisory candidate search, not an Act controller. A candidate must
keep both initial heat-arrival bounds within the comfort band for every point
in each step. No candidate (including invalid evidence) means exact fallback
to the existing planner. No external EMHASS service is used.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from .heat_load import Load, cop_at

MAX_STEPS = 100
BEAM = 48
EPS = 1e-8
MIN_COST_GAIN = 0.01


@dataclass(frozen=True)
class Physics:
    step_h: float
    tau_h: float
    loss_kw_k: float
    capacity_kwh_k: float


@dataclass(frozen=True)
class State:
    room_c: float
    arriving_kw: float


@dataclass(frozen=True)
class Slot:
    price: float
    outdoor_c: float
    cop: float
    thermal_cap_kw: float
    gains_kw: float
    reference_kw: float
    load: Load | None = None

    def hp_kw(self, heat_kw: float) -> float:
        """The electric power for this heat: more heat needs warmer water (#1839)."""
        return heat_kw / (self.cop if self.load is None else cop_at(self.cop, heat_kw, self.load))


@dataclass(frozen=True)
class Bounds:
    low: State
    high: State


@dataclass(frozen=True)
class Path:
    states: Bounds
    cost: float
    schedule: tuple[float, ...] = ()


def _at(state: State, physics: Physics, heat_kw: float, outdoor: float, gains: float, h: float) -> State:
    """Exact response over a step with constant weather, gains and dispatch."""
    a = physics.loss_kw_k / physics.capacity_kwh_k
    b = 1.0 / physics.tau_h
    ea = math.exp(-a * h)
    eb = math.exp(-b * h)
    diff = abs(a - b)
    mix = h * ea if diff < EPS else math.exp(-min(a, b) * h) * (-math.expm1(-diff * h)) / diff
    room = (outdoor + (state.room_c - outdoor) * ea
            + (heat_kw + gains) * (-math.expm1(-a * h)) / physics.loss_kw_k
            + (state.arriving_kw - heat_kw) * mix / physics.capacity_kwh_k)
    return State(room, heat_kw + (state.arriving_kw - heat_kw) * eb)


def _slope(state: State, physics: Physics, outdoor: float, gains: float) -> float:
    return state.arriving_kw + gains - physics.loss_kw_k * (state.room_c - outdoor)


def advance(state: State, physics: Physics, heat_kw: float, outdoor: float, gains: float
            ) -> tuple[State, float, float]:
    """End state, minimum and maximum room temperature over the full step."""
    end = _at(state, physics, heat_kw, outdoor, gains, physics.step_h)
    a, b = _slope(state, physics, outdoor, gains), _slope(end, physics, outdoor, gains)
    low, high = min(state.room_c, end.room_c), max(state.room_c, end.room_c)
    if a * b < 0:
        # The derivative can change sign at most once: its integrating-factor
        # derivative has the sign of the fixed-sign exponential d(arriving)/dt.
        left, right = 0.0, physics.step_h
        for _ in range(24):
            mid = (left + right) / 2.0
            at = _at(state, physics, heat_kw, outdoor, gains, mid)
            if _slope(at, physics, outdoor, gains) * a > 0:
                left = mid
            else:
                right = mid
        extremum = _at(state, physics, heat_kw, outdoor, gains, (left + right) / 2.0).room_c
        low, high = min(low, extremum), max(high, extremum)
    return end, low, high


def _step(b: Bounds, physics: Physics, slot: Slot, kw: float, band: tuple[float, float]
          ) -> tuple[Bounds, bool]:
    low, floor, _ = advance(b.low, physics, kw, slot.outdoor_c, slot.gains_kw)
    high, _, ceiling = advance(b.high, physics, kw, slot.outdoor_c, slot.gains_kw)
    return Bounds(low, high), floor >= band[0] - EPS and ceiling <= band[1] + EPS


def _inside(value: float, lo: float, hi: float) -> bool:
    return type(value) in (int, float) and lo <= value <= hi


def _slot_valid(s: Slot) -> bool:
    return (_inside(s.price, -20.0, 20.0) and _inside(s.outdoor_c, -60.0, 45.0)
            and _inside(s.cop, 1.0, 8.0) and _inside(s.thermal_cap_kw, 0.0, 100.0)
            and _inside(s.gains_kw, 0.0, 25.0) and _inside(s.reference_kw, 0.0, s.thermal_cap_kw + EPS))


def _choices(b: Bounds, physics: Physics, s: Slot, band: tuple[float, float], target: float) -> list[float]:
    cap = s.thermal_cap_kw
    values = {0.0, cap * .25, cap * .5, cap * .75, cap, s.reference_kw}
    # Room temperature is affine in dispatch. Include powers targeted to
    # specific comfort endpoints rather than relying only on a coarse grid.
    for state, targets in ((b.low, (band[0], target)), (b.high, (band[1],))):
        x0 = _at(state, physics, 0.0, s.outdoor_c, s.gains_kw, physics.step_h).room_c
        x1 = _at(state, physics, cap, s.outdoor_c, s.gains_kw, physics.step_h).room_c
        if x1 - x0 > EPS:
            values.update(min(cap, max(0.0, cap * (t - x0) / (x1 - x0))) for t in targets)
    return sorted(values)


def _energy(s: State, physics: Physics) -> float:
    # Only differences are compared; the absolute room temperature cancels.
    return s.room_c * physics.capacity_kwh_k + s.arriving_kw * physics.tau_h


def _tail_safe(high: State, physics: Physics, slot: Slot, ceiling: float) -> bool:
    # Under the final slot's weather/gains, bound the further warming caused
    # by in-flight heat alone. While the room warms, loss cannot decrease.
    q = high.arriving_kw
    loss = max(0.0, physics.loss_kw_k * (high.room_c - slot.outdoor_c) - slot.gains_kw)
    if q <= loss:
        return True
    excess = q if loss == 0 else q - loss - loss * math.log(q / loss)
    return high.room_c + physics.tau_h * excess / physics.capacity_kwh_k <= ceiling + EPS


def _project(initial: Bounds, physics: Physics, durations: Sequence[float], slots: Sequence[Slot],
             schedule: Sequence[float], band: tuple[float, float], target: float
             ) -> tuple[Bounds, bool, list[float], list[float]]:
    b = initial
    safe = True
    low, high = [b.low.room_c], [b.high.room_c]
    for h, s, w in zip(durations, slots, schedule, strict=True):
        b, ok = _step(b, replace(physics, step_h=h), s, w, band)
        safe = safe and ok
        low.append(b.low.room_c)
        high.append(b.high.room_c)
    return b, (safe and b.low.room_c + EPS >= target
               and _tail_safe(b.high, physics, slots[-1], band[1])), low, high


def _key(b: Bounds) -> tuple[int, int]:
    # The uncertainty widths at a given step do not depend on dispatch.
    return round(b.low.room_c * 20.0), round(b.low.arriving_kw * 5.0)


def plan(*, step_h: float, room_c: float, band_c: tuple[float, float], target_c: float, delay_h: float,
         pending_kw: tuple[float, float], ua_w_k: float, capacity_kwh_k: float,
         price: Sequence[float], outdoor_c: Sequence[float], cop: Sequence[float],
         heat_cap_kw: Sequence[float], gains_kw: Sequence[float], reference_heat_kw: Sequence[float],
         first_step_h: float | None = None, loads: Sequence[Load] | None = None) -> dict[str, Any] | None:
    """Search only when both the measured state and every forward input are usable.

    `pending_kw` bounds the arriving power at the first planning boundary.
    `reference_heat_kw` is the instantaneous planner's delivered-water dispatch,
    evaluated here with the same delayed house model. Never label an infeasible
    reference as an opportunity for monetary savings.
    """
    n = len(price)
    if not 3 <= n <= MAX_STEPS or any(len(seq) != n for seq in
                                     (outdoor_c, cop, heat_cap_kw, gains_kw, reference_heat_kw)):
        return None
    first = step_h if first_step_h is None else first_step_h
    if (not _inside(step_h, 0.25, 1.0) or not _inside(first, 1.0 / 120.0, step_h)
            or not _inside(delay_h, 0.5, 8.0)
            or not _inside(ua_w_k, 10.0, 3000.0) or not _inside(capacity_kwh_k, 0.5, 100.0)
            or not _inside(band_c[0], 5.0, 35.0) or not _inside(band_c[1], band_c[0], 35.0)
            or not _inside(target_c, *band_c) or not _inside(room_c, *band_c)
            or not _inside(pending_kw[0], 0.0, 100.0) or not _inside(pending_kw[1], pending_kw[0], 100.0)):
        return None
    asked: Sequence[Load | None] = loads or [None] * n
    slots = [Slot(*r) for r in zip(price, outdoor_c, cop, heat_cap_kw, gains_kw, reference_heat_kw,
                                   asked, strict=True)]
    if not all(_slot_valid(s) for s in slots):
        return None
    physics = Physics(step_h, delay_h, ua_w_k / 1000.0, capacity_kwh_k)
    initial = Bounds(State(room_c, pending_kw[0]), State(room_c, pending_kw[1]))
    durations = [first, *([step_h] * (n - 1))]
    ref_end, ref_safe, _, _ = _project(initial, physics, durations, slots, reference_heat_kw, band_c, target_c)
    ref_cost = sum(s.price * s.hp_kw(s.reference_kw) * h for h, s in zip(durations, slots, strict=True))
    ref_energy = _energy(ref_end.low, physics)

    paths = [Path(initial, 0.0)]
    for i, (h, slot) in enumerate(zip(durations, slots, strict=True)):
        interval = replace(physics, step_h=h)
        nxt: dict[tuple[int, int], Path] = {}
        for path in paths:
            for kw in _choices(path.states, interval, slot, band_c, target_c):
                b, ok = _step(path.states, interval, slot, kw, band_c)
                if not ok:
                    continue
                if i == n - 1 and (b.low.room_c + EPS < target_c
                                   or not _tail_safe(b.high, physics, slot, band_c[1])
                                   or (ref_safe and (_energy(b.low, physics) + EPS < ref_energy
                                                    or b.high.arriving_kw > ref_end.high.arriving_kw + EPS))):
                    continue
                key = _key(b)
                cost = path.cost + slot.price * slot.hp_kw(kw) * h
                if key not in nxt or cost < nxt[key].cost - EPS:
                    nxt[key] = Path(b, cost, (*path.schedule, kw))
        if not nxt:
            return None
        cheapest = sorted(nxt.values(), key=lambda p: p.cost)
        if i == n - 1:
            paths = cheapest[:BEAM]
        else:
            # Retain low-cost states *and* states that already bank heat
            # before a tariff rise. This is a bounded search heuristic,
            # never part of the final score or reported dispatch cost.
            ahead = slots[i + 1:min(n, i + 4)]
            value = max(0.0, max(s.price / s.cop for s in ahead))
            def priority(p: Path) -> float:
                pending = min(p.states.low.arriving_kw, ref_end.low.arriving_kw)
                store = p.states.low.room_c * physics.capacity_kwh_k + pending * physics.tau_h
                return p.cost + 2.0 * value * max(0.0, ref_energy - store)

            warm = sorted(cheapest, key=priority)
            paths = list(dict.fromkeys([*cheapest[:BEAM // 3], *warm[:BEAM]]))[:BEAM]
    best = paths[0]
    if ref_safe and ref_cost - best.cost < MIN_COST_GAIN:
        return None
    _, safe, low, high = _project(initial, physics, durations, slots, best.schedule, band_c, target_c)
    if not safe:  # defensive: the full production projection must pass the same comfort check
        return None
    return {
        "heat_kw": list(best.schedule),
        "hp_kw": [s.hp_kw(kw) for s, kw in zip(slots, best.schedule, strict=True)],
        "room_low_c": low[1:],
        "room_high_c": high[1:],
        "cost": best.cost,
        "reference_feasible": ref_safe,
        "reference_cost": ref_cost if ref_safe else None,
        "modeled_saving": ref_cost - best.cost if ref_safe else None,
    }
