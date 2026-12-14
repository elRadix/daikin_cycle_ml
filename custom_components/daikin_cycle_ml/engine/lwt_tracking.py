"""#623: does the leaving water track its target, judged over a time frame?

The heating-curve advice compares the leaving water with the unit's own
target ("unit_tracking_behind" holds the advice). One live reading cannot
say that: a water below its target is only a shortfall once it has
settled. On the maintainer's EPRA12 (72 days, 132 heating runs) the water
needed a median of 25 minutes, and 108 minutes for one run in ten, to come
within 1 K of its plateau after a start; it also drops in a defrost and
lags a raised target. Below its target at part speed the unit holds back on
purpose (its own ramp, room-temperature modulation), it is not short of
capacity.

So the guard collects a time frame first: the last 60 minutes of readings,
of which only the settled ones count (steady heating, 30 min into the run,
20 min after a defrost, no backup heater). It judges once it holds 30
minutes of them, on their mean gap to the target and their typical
compressor speed, and waits while the water is still rising now or the
target was just raised.

Pure: the coordinator records one reading per tick and asks ``judge``.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from itertools import pairwise
from math import isfinite
from statistics import median

WINDOW_S = 3600.0          # the time frame: the last 60 minutes
COLLECT_S = 1800.0         # judged once 30 minutes of it were settled
MAX_GAP_S = 120.0          # a reading counts for at most 2 min (missed ticks)
RISE_SPAN_S = 900.0        # rise measured over the last 15 minutes
RISE_MIN_S = 300.0         # with at least 5 minutes of readings
RISE_K_PER_10MIN = 0.3     # rising faster than this: still warming up
STEP_UP_K = 0.5            # target raised this much in 30 min: give it time
STEP_SPAN_S = 1800.0
DEFROST_RECOVER_S = 1200.0  # 20 min after a defrost the water climbs back
SETTLE_RUN_S = 1800.0      # settled from 30 min into a heating run
TOP_SPEED_SHARE = 0.85     # below this share of the top speed: held back


def rise_per_10min(points: list[tuple[float, float]]) -> float | None:
    """Least-squares slope in K per 10 min, or None (too few readings)."""
    if len(points) < 3 or points[-1][0] - points[0][0] < RISE_MIN_S:
        return None
    n = len(points)
    mt = sum(t for t, _ in points) / n
    my = sum(y for _, y in points) / n
    sxx = sum((t - mt) ** 2 for t, _ in points)   # > 0: the readings span RISE_MIN_S
    sxy = sum((t - mt) * (y - my) for t, y in points)
    return sxy / sxx * 600.0


def settled_at(now: float, *, steady: bool, run_start: float | None, last_defrost: float | None) -> bool:
    """One reading is settled: steady heating, past the run's first 30 min
    and 20 min after the last defrost."""
    if not steady:
        return False
    if run_start is not None and now - run_start < SETTLE_RUN_S:
        return False
    return not (last_defrost is not None and 0 <= now - last_defrost < DEFROST_RECOVER_S)


@dataclass
class Reading:
    """One tick: time, leaving water, its target, compressor speed, settled."""

    t: float
    lwt: float | None
    sp: float | None
    rps: float | None
    settled: bool
    curve_ok: bool = False   # #660: current same-source, unassisted measurement


@dataclass
class Judgement:
    """What the time frame says (``hold`` None = judged)."""

    hold: str | None
    collected_s: float
    gap: float | None = None          # mean leaving water minus target, settled readings
    rps: float | None = None          # median compressor speed of them


@dataclass
class LwtMotion:
    """The last 60 minutes of leaving water and its target."""

    rows: deque[Reading] = field(default_factory=deque)

    def record(self, now: float, lwt: float | None, setpoint: float | None,
               rps: float | None = None, settled: bool = False, *, curve_ok: bool = False) -> None:
        """One reading per tick (None when unknown); older than 60 min drops."""
        self.rows.append(Reading(now, lwt, setpoint, rps, settled, curve_ok))
        while self.rows and self.rows[0].t < now - WINDOW_S:
            self.rows.popleft()

    def rise(self, now: float) -> float | None:
        """K per 10 min over the last 15 minutes."""
        pts = [(r.t, r.lwt) for r in self.rows if r.lwt is not None and r.t >= now - RISE_SPAN_S]
        return rise_per_10min(pts)

    def step_up(self, now: float) -> float:
        """How far the target rose within the last 30 min (0 when it did not)."""
        sps = [r.sp for r in self.rows if r.sp is not None and r.t >= now - STEP_SPAN_S]
        return sps[-1] - min(sps) if len(sps) >= 2 else 0.0

    def _settled(self) -> tuple[list[Reading], float]:
        rows = list(self.rows)
        good: list[Reading] = []
        span = 0.0
        for i, r in enumerate(rows):
            if not (r.settled and r.lwt is not None and r.sp is not None):
                continue
            good.append(r)
            if i + 1 < len(rows):
                span += min(rows[i + 1].t - r.t, MAX_GAP_S)
        return good, span

    def judge(self, now: float, rps_max: float | None) -> Judgement:
        """Judge the time frame, or say why it cannot be judged yet.

        Holds: ``collecting`` (under 30 min of settled readings in the
        last hour), ``target_raised`` / ``rising`` (the water is on its way
        now, below its target), ``held_back`` (below the target with the
        compressor typically under 85 % of its top speed).
        """
        good, span = self._settled()
        if span < COLLECT_S or not good:
            return Judgement("collecting", span)
        gap = sum(float(r.lwt or 0.0) - float(r.sp or 0.0) for r in good) / len(good)
        speeds = [r.rps for r in good if r.rps is not None]
        rps = median(speeds) if speeds else None
        j = Judgement(None, span, round(gap, 2), rps)
        if gap >= 0:
            return j
        if self.step_up(now) >= STEP_UP_K:
            j.hold = "target_raised"
        elif (r := self.rise(now)) is not None and r >= RISE_K_PER_10MIN:
            j.hold = "rising"
        elif rps is not None and rps_max and rps < TOP_SPEED_SHARE * rps_max:
            j.hold = "held_back"
        return j


@dataclass
class TimeMean:
    """Room temperature over supported intervals within the last hour."""

    rows: deque[tuple[float, float | None]] = field(default_factory=deque)

    def record(self, now: float, value: float | None) -> None:
        if self.rows and now < self.rows[-1][0]:
            self.rows.clear()  # a clock rewind must not overlap observations
        self.rows.append((now, value if value is not None and isfinite(value) else None))
        # Keep a bounded predecessor to clip a supported interval at the
        # start of the rolling window rather than rounding to a sample.
        while self.rows[0][0] < now - WINDOW_S - MAX_GAP_S:
            self.rows.popleft()

    def mean(self, now: float) -> tuple[float, int] | None:
        """Time-weighted mean and covered minutes, after at least 30 min.

        A value holds only between two valid ticks no more than MAX_GAP_S
        apart. Missing polls and longer gaps break coverage; the last point
        never extrapolates forward.
        """
        covered, total = 0.0, 0.0
        cutoff = now - WINDOW_S
        for (start, value), (end, next_value) in pairwise(self.rows):
            if (value is None or next_value is None or end > now
                    or not 0 < end - start <= MAX_GAP_S):
                continue
            seconds = end - max(start, cutoff)
            if seconds > 0:
                covered += seconds
                total += value * seconds
        if covered < COLLECT_S:
            return None
        return total / covered, round(covered / 60.0)
