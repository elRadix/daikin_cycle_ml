"""#1614: minutes of tank temperature from Home Assistant's hourly statistics.

The recorder keeps every reading for days, the hourly minimum, mean and maximum
for years. An hour with a clear fall holds one draw, and its mean tells when it
happened: a tank at the maximum for a share ``f`` of the hour and at the minimum
for the rest has the mean ``min + f * (max - min)``. A small fall is spread over
the hour, as standing loss is. In a reheat the tank rises from the lowest to the
highest value over the run. The sizes come from the reheats (``dhw_balance``).
Pure: no Home Assistant import (engine rule).
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from itertools import pairwise
from typing import NamedTuple

from . import dhw_tank as tank

HOUR = 3600
STEEP_K = 0.8           # a tank does not lose this much in an hour by standing


class Row(NamedTuple):
    start: float
    mean: float
    low: float
    high: float


Run = tuple[float, float, bool]


def valid(row: Row) -> bool:
    return all(map(math.isfinite, row)) and 0 < row.low <= row.mean <= row.high <= 90


def _hour(row: Row, runs: Sequence[Run], after: float | None) -> list[tank.Sample]:
    """The 60 minutes of one hour; ``after`` is the mean of the next hour."""
    mine = [r for r in runs if r[0] < row.start + HOUR and r[1] > row.start]
    span = row.high - row.low
    share = (row.mean - row.low) / span if span else 1.0
    falling = after is None or after <= row.mean
    out: list[tank.Sample] = []
    for minute in range(0, HOUR, tank.STEP_S):
        ts, part = row.start + minute, minute / HOUR
        run = next((r for r in mine if r[0] <= ts <= r[1]), None)
        flags = tank.HOURLY
        if mine:
            first, last = max(mine[0][0], row.start), min(mine[-1][1], row.start + HOUR)
            temp = row.low + span * min(1.0, max(0.0, (ts - first) / max(tank.STEP_S, last - first)))
        elif not falling:
            temp = row.low + span * part
        elif span < STEEP_K:
            temp = row.high - span * part
        else:
            temp = row.high if part < share else row.low
        if run is not None:
            flags |= tank.HEATING | (tank.HEATER if run[2] else 0)
        out.append((ts, round(temp, 2), flags))
    return out


def minutes(rows: Sequence[Row], runs: Sequence[Run]) -> list[tank.Sample]:
    """The series on the minute grid. A missing or impossible hour stays a gap."""
    good = [r for r in rows if valid(r)]
    out: list[tank.Sample] = []
    for row, after in pairwise([*good, None]):
        assert row is not None
        near = after.mean if after is not None and after.start - row.start <= HOUR else None
        out += _hour(row, runs, near)
    return out
