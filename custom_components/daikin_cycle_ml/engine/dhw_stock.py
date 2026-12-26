"""#1614: how much hot water is left in a stratified tank.

Draws take hot water from the top and cold water comes in at the bottom, so a
tank with its sensor at 45 °C is not a mixed tank of 45 °C: the top still gives
showers while the bottom is cold. Draws are sized from the mains temperature
(``dhw_tank.litres_40``), so the stock has to be counted from there as well.

Every full reheat measures what was left when it started:

    left = stored at the end - heat of the reheat

As a share of a tank mixed at the sensor's temperature that is steady for one
installation. The stock uses the low end of those shares, and a whole tank just
after a reheat. Without enough measured reheats the old rule stays: only the
degrees above ``MIN_USE_C`` count.
Pure: no Home Assistant import (engine rule).
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

from . import dhw_balance as balance
from . import dhw_tank as tank

MIN_USE_C = 40.0
USABLE_SHARE = 0.8      # of a whole hot tank: the last water is too cold to use
MIN_RUNS = 4
MIN_RUN_S = 1200.0
START_C = 35.0          # below this hardly anything is left and the share says nothing
MIN_RISE_K = 3.0        # a shorter reheat cannot tell what was left
FULL_SPAN_K = 8.0       # this far below the last reheat the share is the learned one
START_AGE_S = 900.0


class Stock(NamedTuple):
    """Usable heat of one tank. ``share`` None: not learned."""

    litres: float
    share: float | None = None
    full_c: float | None = None     # a comparable full reheat endpoint, not a partial run
    typical: float | None = None    # the middle of the measured shares, for the length of a run

    @property
    def per_k(self) -> float:
        """Usable kWh a whole tank gains per kelvin."""
        return tank.kwh(1.0, self.litres) * USABLE_SHARE

    @property
    def base_c(self) -> float:
        """The temperature the usable heat of a whole tank counts from."""
        return MIN_USE_C if self.share is None else tank.MAINS_C

    def usable(self, temp_c: float, upper_c: float | None = None) -> float:
        """kWh that still comes out warm enough, with the sensor at ``temp_c``."""
        if self.share is None:
            return self.per_k * max(0.0, temp_c - MIN_USE_C)
        if max(temp_c, upper_c if upper_c is not None else temp_c) < MIN_USE_C:
            return 0.0
        return self._held(temp_c, self.share, USABLE_SHARE)

    def _held(self, temp_c: float, share: float, whole: float) -> float:
        if self.full_c is not None:
            fresh = min(1.0, max(0.0, 1.0 - (self.full_c - temp_c) / FULL_SPAN_K))
            share += (whole - share) * fresh
        return tank.kwh(1.0, self.litres) * share * max(0.0, temp_c - tank.MAINS_C)

    def missing(self, temp_c: float, target_c: float) -> float | None:
        """kWh a reheat to ``target_c`` has to add now; None when not learned."""
        if self.typical is None:
            return None
        return max(0.0, tank.kwh(target_c - tank.MAINS_C, self.litres) - self._held(temp_c, self.typical, 1.0))

    def target_c(self, need_kwh: float) -> float:
        """The temperature of a whole tank that covers ``need_kwh``."""
        return max(MIN_USE_C, self.base_c + need_kwh / self.per_k)


def of(litres: float, learned: Mapping[str, Any] | None) -> Stock:
    row = learned or {}
    return Stock(litres, row.get("share"), row.get("full_c"), row.get("typical"))


def _measured(samples: Sequence[tank.Sample]) -> list[tank.Sample]:
    """Without the minutes rebuilt from hourly statistics: those are no readings of a start or an end."""
    return [s for s in samples if not s[2] & tank.HOURLY]


def last_full(samples: Sequence[tank.Sample], runs: Sequence[Mapping[str, Any]],
              reference_c: float | None = None) -> float | None:
    """Only a comparable, measured end of the latest run can imply a full tank.

    A lower setpoint or interrupted reheat may leave the lower half cold. A
    previous full run cannot establish current stock after a later partial one.
    """
    if not runs:
        return None
    recent = runs[-1]  # dhw_cycles orders by start timestamp, including transient runs.
    if float(recent["end_ts"]) - float(recent["start_ts"]) < MIN_RUN_S:
        return None
    observed = [s for s in samples if s[2] & tank.OBSERVED and not s[2] & tank.HOURLY]
    end_c = balance.ends(observed, [recent])[0][1]
    if end_c is None or (reference_c is not None and end_c < reference_c - balance.FULL_WITHIN_K):
        return None
    return end_c


def learn(samples: Sequence[tank.Sample], runs: Sequence[Mapping[str, Any]], litres: float) -> dict[str, Any] | None:
    """The share of the tank that was still hot at the start of the reheats."""
    samples = balance.calibration_samples(_measured(samples))
    ends = balance.ends(samples, runs)
    known = sorted(t for _, t in ends if t is not None)
    if not known:
        return None
    usual = known[len(known) // 2]
    shares: list[float] = []
    for run, end_c in ends:
        heat, start = run.get("kwh"), float(run["start_ts"])
        i = bisect_right(samples, start, key=lambda s: s[0]) - 1
        if (end_c is None or end_c < usual - balance.FULL_WITHIN_K or not run.get("compressor_only") or not heat
                or heat <= 0 or float(run["end_ts"]) - start < MIN_RUN_S
                or i < 0 or start - samples[i][0] > START_AGE_S):
            continue
        start_c = samples[i][1]
        if not START_C <= start_c <= end_c - MIN_RISE_K:
            continue
        left = tank.kwh(end_c - tank.MAINS_C, litres) - float(heat)
        shares.append(min(1.0, max(0.0, left / tank.kwh(start_c - tank.MAINS_C, litres))))
    if len(shares) < MIN_RUNS:
        return None
    shares.sort()
    low = shares[math.floor((len(shares) - 1) / 4)]
    return {"share": round(min(USABLE_SHARE, low), 3), "typical": round(shares[len(shares) // 2], 3),
            "runs": len(shares), "reference_c": usual}
