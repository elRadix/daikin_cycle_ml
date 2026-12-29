"""Model several room targets against one target over the same rolling day."""
from __future__ import annotations

from collections.abc import Sequence
from math import isfinite
from typing import Any, NamedTuple

from .day_plan import solar_price

H = 0.5
DAY = 48
ROUNDS = 365              # bounded search for a comparable periodic day
STOCK_TOL_KWH = 0.01      # do not confuse changed stored heat with electricity savings
TARGET_TOL_K = 0.1        # a target segment must achieve its requested minimum


class Slot(NamedTuple):
    outdoor_c: float
    target_c: float
    cop: float
    price: float | None
    spare_kw: float


def _finite(value: Any) -> bool:
    try:
        return type(value) in (int, float) and isfinite(value)
    except OverflowError:
        return False


def _day(slots: Sequence[Slot], targets: Sequence[float], *, ua_kw_k: float, capacity_kwh_k: float, gains_kw: float,
         max_kw: float, export: float | None) -> tuple[float, float | None] | None:
    """Electricity and money only for a day with unchanged thermal inventory."""
    room = targets[-1]
    for _ in range(ROUNDS):
        before = room
        used = cost = 0.0
        priced = True
        unmet = False
        for i, (s, target) in enumerate(zip(slots, targets, strict=True)):
            free = room + H * (gains_kw - ua_kw_k * (room - s.outdoor_c)) / capacity_kwh_k
            power = min(max_kw, max(0.0, target - free) * capacity_kwh_k / H / s.cop)
            room = free + power * s.cop * H / capacity_kwh_k
            used += power * H
            cost += power * H * solar_price(s.price or 0.0, s.spare_kw, export, power)
            # A normal transition may lag its new target. If the heater
            # still cannot attain it by the end of that target segment,
            # comparing its energy would imply a saving at unmet comfort.
            if (targets[(i + 1) % DAY] != target or (i == DAY - 1 and all(t == target for t in targets))) and room < target - TARGET_TOL_K:
                unmet = True
            if s.price is None or (export is None and power > 0 and s.spare_kw > 0):
                priced = False
        if not all(isfinite(v) for v in (room, used, cost)):
            return None
        if abs(room - before) * capacity_kwh_k <= STOCK_TOL_KWH:
            return None if unmet else (used, cost if priced else None)
    return None              # repeated days still charge/discharge the building


def compare(slots: Sequence[Slot], base_c: float, *, ua_kw_k: float, capacity_kwh_k: float,
            gains_kw: float, max_kw: float, export: float | None) -> dict[str, Any] | None:
    """Per modeled 24 hours; no monetary or energy claim without valid evidence."""
    if (len(slots) != DAY or not all(_finite(v) for v in (base_c, ua_kw_k, capacity_kwh_k, gains_kw, max_kw))
            or min(ua_kw_k, capacity_kwh_k, max_kw) <= 0
            or (export is not None and not _finite(export))
            or any(not all(_finite(v) for v in (s.outdoor_c, s.target_c, s.cop, s.spare_kw))
                   or s.cop <= 0 or s.spare_kw < 0 or (s.price is not None and not _finite(s.price)) for s in slots)):
        return None
    def model(targets: Sequence[float]) -> tuple[float, float | None] | None:
        return _day(slots, targets, ua_kw_k=ua_kw_k, capacity_kwh_k=capacity_kwh_k,
                    gains_kw=gains_kw, max_kw=max_kw, export=export)

    mine = model([s.target_c for s in slots])
    one = model([base_c] * DAY)
    if mine is None or one is None:
        return None
    return {"base_c": round(base_c, 1), "kwh": round(mine[0] - one[0], 1),
            "cost": None if mine[1] is None or one[1] is None else round(mine[1] - one[1], 2)}
