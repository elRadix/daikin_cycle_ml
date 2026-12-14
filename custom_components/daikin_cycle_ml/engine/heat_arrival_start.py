"""Bound the heat arriving now from measured space-heating output (#814)."""
from __future__ import annotations

import math
from bisect import bisect_right

from .heat_arrival_evidence import HEAT_MAX_AGE_S, Trace

MAX_HISTORY_S = 24 * 3600
MAX_INITIAL_TEMP_ERROR_K = 0.05


def arriving_heat_bounds(trace: Trace, *, at: float, delay_h: float, max_output_kw: float,
                         capacity_kwh_k: float) -> tuple[float, float] | None:
    """Return possible arriving kW, or no estimate if history is not sufficient.

    Start with unknown arriving power in [0, max_output_kw]. Integrate the
    trusted contiguous suffix exactly as piecewise constant heat; a gap
    resets what is knowable, not the physical state. Residual energy from
    the uncertainty must be small relative to house heat capacity.
    """
    if not (math.isfinite(at) and 0 < delay_h <= 8 and 0 < max_output_kw <= 100
            and 0 < capacity_kwh_k <= 100):
        return None
    i = bisect_right(trace.ts, at) - 1
    end = at
    cutoff = at - MAX_HISTORY_S
    elapsed = 0.0
    lower = 0.0
    deficit = 0.0
    while i >= 0 and end > cutoff:
        stamp, power = trace.ts[i], trace.val[i]
        if power is None or not 0 <= power <= max_output_kw or end - stamp > HEAT_MAX_AGE_S:
            break
        start = max(stamp, cutoff)
        step_h = (end - start) / 3600.0
        weight = math.exp(-elapsed / delay_h) * -math.expm1(-step_h / delay_h)
        lower += power * weight
        deficit += (max_output_kw - power) * weight
        elapsed += step_h
        end = start
        i -= 1
    uncertainty = max_output_kw * math.exp(-elapsed / delay_h)
    if elapsed <= 0 or uncertainty * delay_h > capacity_kwh_k * MAX_INITIAL_TEMP_ERROR_K:
        return None
    return lower, max_output_kw - deficit
