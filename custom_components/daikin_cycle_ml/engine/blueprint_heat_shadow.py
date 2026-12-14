"""Offline-only comparisons for #818. No blueprint or service calls.

The caller must supply a qualified measured model and verified counterfactual
heat dispatch. A Planner preview is not that evidence.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from .delayed_house_plan import MAX_STEPS, Bounds, Physics, advance


@dataclass(frozen=True)
class Window:
    duration_h: float
    outdoor_c: float
    gains_kw: float
    maximum_kw: float
    floor_c: float
    ceiling_c: float
    # True only for intervals verified to permit the same heating schedule
    # and mode on the same entry (no frost, arbitration, defrost or DHW conflict).
    eligible: bool
    price: float | None = None
    cop: float | None = None
    fresh_price: bool = False


@dataclass(frozen=True)
class Comparison:
    recommendation: Literal["wait", "heat_earlier", "earlier_slot"]
    reference_cost: float | None = None
    alternative_cost: float | None = None


@dataclass(frozen=True)
class _Result:
    safe: bool
    both_below: bool
    cost: float
    end: Bounds


def _evaluate(physics: Physics, initial: Bounds, windows: Sequence[Window],
              dispatch: Sequence[float], *, price: bool) -> _Result | None:
    if (not 0 < len(windows) <= MAX_STEPS or len(windows) != len(dispatch)
            or not 0 < physics.tau_h <= 8 or not 0 < physics.loss_kw_k <= 5
            or not 0 < physics.capacity_kwh_k <= 100
            or not -20 <= initial.low.room_c <= initial.high.room_c <= 60
            or not 0 <= initial.low.arriving_kw <= initial.high.arriving_kw <= 100):
        return None
    low, high = initial.low, initial.high
    safe, both_below, cost = True, False, 0.0
    for w, kw in zip(windows, dispatch, strict=True):
        if (not w.eligible or not 0 < w.duration_h <= 1 or not 0 <= kw <= w.maximum_kw <= 100
                or not -20 <= w.floor_c < w.ceiling_c <= 60
                or not -70 <= w.outdoor_c <= 70 or not -20 <= w.gains_kw <= 20):
            return None
        if price:
            if not (w.fresh_price and w.price is not None and math.isfinite(w.price)
                    and w.cop is not None and 1 <= w.cop <= 10):
                return None
            cost += w.duration_h * kw / w.cop * w.price
            if not math.isfinite(cost):
                return None
        step = replace(physics, step_h=w.duration_h)
        low, bottom, _ = advance(low, step, kw, w.outdoor_c, w.gains_kw)
        high, upper_bottom, top = advance(high, step, kw, w.outdoor_c, w.gains_kw)
        safe = safe and bottom >= w.floor_c and top <= w.ceiling_c
        both_below = both_below or upper_bottom < w.floor_c
    return _Result(safe, both_below, cost, Bounds(low, high))


def start_stop(physics: Physics, initial: Bounds, windows: Sequence[Window],
               reference: Sequence[float], alternative: Sequence[float]) -> Comparison | None:
    """Compare proposed safe delay or early restart to actual reference dispatch."""
    if not reference or not alternative or reference[0] == alternative[0]:
        return None
    after = _evaluate(physics, initial, windows, alternative, price=False)
    before = _evaluate(physics, initial, windows, reference, price=False)
    if after is None or before is None or not after.safe:
        return None
    if alternative[0] == 0 < reference[0] and before.safe:
        return Comparison("wait")
    if reference[0] == 0 < alternative[0] and before.both_below:
        return Comparison("heat_earlier")
    return None


def preheat(physics: Physics, initial: Bounds, windows: Sequence[Window],
            reference: Sequence[float], earlier_slot: Sequence[float]) -> Comparison | None:
    """Compare explicit dispatches through the same complete comfort window."""
    before = _evaluate(physics, initial, windows, reference, price=True)
    after = _evaluate(physics, initial, windows, earlier_slot, price=True)
    if before is None or after is None or not after.safe:
        return None
    ref_start = next((i for i, kw in enumerate(reference) if kw > 0), len(windows))
    alt_start = next((i for i, kw in enumerate(earlier_slot) if kw > 0), len(windows))
    if alt_start >= ref_start:
        return None
    # The reference's comfort miss is shown without claiming cost savings.
    if before.both_below:
        return Comparison("earlier_slot")
    terminal_comparable = all(
        abs(a.room_c - b.room_c) <= 0.05
        and abs(a.arriving_kw - b.arriving_kw) * physics.tau_h <= 0.1
        for a, b in ((before.end.low, after.end.low), (before.end.high, after.end.high))
    )
    if before.safe and terminal_comparable and before.cost - after.cost >= 0.01:
        return Comparison("earlier_slot", before.cost, after.cost)
    return None
