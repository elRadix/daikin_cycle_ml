"""Select only lower-input heating trajectories with equivalent comfort."""
from __future__ import annotations

import math
from typing import Any

from . import heat_dp


def starts(power: list[float]) -> int:
    return sum(x > 0 and prev <= 0 for x, prev in zip(power, [0.0, *power[:-1]], strict=True))


def select(base: dict[str, Any], params: Any, hours: list[float], prices: list[float],
           temperatures: list[float], room: float, risk: dict[float, float]) -> dict[str, Any]:
    """Risk ranks alternatives. Evaluate final cost using the original rates."""
    scores = [risk.get(ts, -1.0) for ts in hours]
    if (not scores or min(scores) < 0 or max(scores) > 1 or max(scores)-min(scores) < .20
            or not params.cop_fn or any(not 1 <= (params.cop_fn(0, t) or 0) <= 8 for t in temperatures)
            or any(base["backup_kw"]) or not all(math.isfinite(x) and x >= 0 for x in prices + scores)):
        return base
    weighted = [p + max(prices) * .15 * score for p, score in zip(prices, scores, strict=True)]
    alt = heat_dp.solve(weighted, temperatures, params, time_step=1.0, start=room)
    if alt["infeasible"] or any(alt["backup_kw"]):
        return base
    a, b = alt["hp_kw"], base["hp_kw"]
    cost = sum(x*p for x, p in zip(a, prices, strict=True))
    gain = sum(b)-sum(a)
    exposure = sum((x-y)*s for x, y, s in zip(b, a, scores, strict=True))
    drift = max(abs(x-y) for x, y in zip(alt["trajectory"], base["trajectory"], strict=True))
    if (gain < .01 or exposure <= 0 or cost > base["cost"] or starts(a) > starts(b)
            or drift > .2 or abs(alt["trajectory"][-1]-base["trajectory"][-1]) > .05):
        return base
    return {**alt, "cost": cost, "defrost_shift": {
        "modeled_input_reduction_kwh": round(gain, 3), "maximum_room_difference_k": round(drift, 3),
        "reduced_hours": [ts for ts, x, y in zip(hours, a, b, strict=True) if x < y-.01]}}
