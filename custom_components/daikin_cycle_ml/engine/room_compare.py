"""What several room targets a day bring against one target all day (#1912): less electricity, or more.

The same day twice, with the same weather, prices and house: once with the targets of the user, once with the one
room target. The house cools and warms up as DCM learned it. An expectation, never a measured saving.
Pure rules, no Home Assistant."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any, NamedTuple

from .day_plan import solar_price

H = 0.5                      # hours per step
DAY = 48
ROUNDS = 10                  # the same day again, so that it ends as it began


class Slot(NamedTuple):
    outdoor_c: float
    target_c: float
    cop: float
    price: float | None
    spare_kw: float


def _day(slots: Sequence[Slot], targets: Sequence[float], *, ua_kw_k: float, capacity_kwh_k: float, gains_kw: float,
         max_kw: float, export: float | None) -> tuple[float, float | None]:
    """Electricity and money of a day that ends as warm as it began."""
    room = targets[-1]
    for _ in range(ROUNDS):
        used = cost = 0.0
        for s, target in zip(slots, targets, strict=True):
            free = room + H * (gains_kw - ua_kw_k * (room - s.outdoor_c)) / capacity_kwh_k
            power = min(max_kw, max(0.0, target - free) * capacity_kwh_k / H / s.cop)
            room = free + power * s.cop * H / capacity_kwh_k
            used += power * H
            cost += power * H * solar_price(s.price or 0.0, s.spare_kw, export, power)
    return used, None if any(s.price is None for s in slots) else cost


def compare(slots: Sequence[Slot], base_c: float, **house: Any) -> dict[str, Any] | None:
    """Per day: ``kwh`` and ``cost`` more than with one target. Below zero is a saving. None without a full day."""
    if len(slots) != DAY:
        return None
    mine, one = _day(slots, [s.target_c for s in slots], **house), _day(slots, [base_c] * DAY, **house)
    return {"base_c": round(base_c, 1), "kwh": round(mine[0] - one[0], 1),
            "cost": None if mine[1] is None or one[1] is None else round(mine[1] - one[1], 2)}
