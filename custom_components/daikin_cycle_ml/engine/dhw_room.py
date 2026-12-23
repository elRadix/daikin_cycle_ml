"""#1570: what a hot-water run costs the room, and how long it takes to come back.

While the heat pump heats the tank it cannot heat the house. For every run:
the last room temperature reported before it, the lowest one after that, and
the time from the end of the run until the room is back at that temperature.

The expected time comes from the earlier runs: how long the room needed after
each of them to gain as many degrees. The first degree comes back in minutes,
the next tenths take an hour, so a room that is 1.4 K down cannot be compared
with one that was 0.2 K below the same temperature. A run after which the room
never gained that much counts as slower than all others (#1588).
Pure functions, no Home Assistant.
"""
from __future__ import annotations

import math
import statistics
from bisect import bisect_right
from collections.abc import Sequence
from typing import Any

Point = tuple[float, float | None]
Run = tuple[float, float | None]        # start, end (None: still going)

MERGE_GAP_S = 900.0       # a short pause does not start a new run
MIN_RUN_S = 600.0         # shorter runs say nothing about the room
MAX_AGE_S = 6 * 3600.0    # an older report is not "before the run"
LIMIT_S = 12 * 3600.0     # no recovery after this: something else changed the room
MAX_OUTAGE_S = 600.0      # longer without a sensor: that part is not known
MIN_LOSS_K = 0.15         # below a sensor step: the room did not cool
STEP_K = 0.1              # what a room sensor reports
SAME_K = 0.049            # rounding of a tenth
FAIR_S = 6 * 3600.0       # followed this long without the rise: slower than the others
MIN_RUNS = 3              # earlier runs needed for an expectation
KEEP = 4                  # runs shown


def merge(runs: Sequence[Run]) -> list[Run]:
    """Runs in order, joined over short pauses, without the very short ones."""
    out: list[Run] = []
    for start, end in sorted(runs, key=lambda r: r[0]):
        if out:
            before, last = out[-1]
            if last is None or start - last <= MERGE_GAP_S:
                out[-1] = (before, None if last is None or end is None else max(last, end))
                continue
        out.append((start, end))
    return [r for r in out if r[1] is None or r[1] - r[0] >= MIN_RUN_S]


def _last_before(points: Sequence[Point], times: Sequence[float], ts: float) -> float | None:
    """The room temperature last reported at or before ``ts``."""
    for i in range(bisect_right(times, ts) - 1, -1, -1):
        when, value = points[i]
        if ts - when > MAX_AGE_S:
            return None
        if value is not None:
            return value
    return None


def _outage(points: Sequence[Point], times: Sequence[float], start: float, end: float) -> bool:
    """The sensor was unavailable for over ten minutes between ``start`` and
    ``end``. A reading that did not change is no outage: the sensor reports
    on change, and an unavailable one is a point without a value."""
    i = max(0, bisect_right(times, start) - 1)
    since: float | None = None
    for when, value in points[i:bisect_right(times, end)]:
        if value is None:
            since = max(when, start) if since is None else since
        elif since is not None:
            if when - since > MAX_OUTAGE_S:
                return True
            since = None
    return since is not None and end - since > MAX_OUTAGE_S


def _climb(points: Sequence[Point], times: Sequence[float], end: float, until: float, rise: float) -> float | None:
    """Minutes after ``end`` until the room gained ``rise`` kelvin. Infinite if
    it never did; None if it was not measured or not followed long enough."""
    at_end = _last_before(points, times, end)
    if at_end is None:
        return None
    for when, value in points[bisect_right(times, end):bisect_right(times, until)]:
        if value is not None and value >= at_end + rise - SAME_K:
            return None if _outage(points, times, end - MAX_OUTAGE_S, when) else (when - end) / 60.0
    if until - end < FAIR_S or _outage(points, times, end - MAX_OUTAGE_S, until):
        return None
    return math.inf


def _expect(climbs: Sequence[float]) -> tuple[float, float, float | None] | None:
    """Middle, fast and slow time; None when most earlier runs never got there.
    The slow time is None when too many runs never got there to know it."""
    ranked = sorted(climbs)
    last = len(ranked) - 1
    if len(ranked) < MIN_RUNS or ranked[(last + 1) // 2] == math.inf:
        return None
    low, high = ranked[round(last * 0.25)], ranked[round(last * 0.75)]
    return statistics.median(ranked), low, high if high < math.inf else None


def analyse(points: Sequence[Point], runs: Sequence[Run], now: float) -> list[dict[str, Any]]:
    """One row per run, oldest first."""
    pts = [p for p in points if p[0] <= now]
    times = [p[0] for p in pts]
    joined = merge([r for r in runs if r[0] <= now])
    spans: list[tuple[float, float]] = []      # end of a run, end of its recovery window
    rows: list[dict[str, Any]] = []
    for i, (start, end) in enumerate(joined):
        following = joined[i + 1][0] if i + 1 < len(joined) else float("inf")
        limit = min(following, (end if end is not None else now) + LIMIT_S)
        until = min(limit, now)
        before = _last_before(pts, times, start)
        earlier = list(spans)
        if end is not None:
            spans.append((end, until))
        if before is None:
            continue
        reference = _last_before(pts, times, end if end is not None else now)
        rise = max(STEP_K, before - reference if reference is not None else 0.0)
        climbs = [c for a, b in earlier if (c := _climb(pts, times, a, b, rise)) is not None]
        back: float | None = None
        low, low_ts = before, start
        for when, value in pts[bisect_right(times, start):bisect_right(times, until)]:
            if value is None:
                continue
            if end is not None and when >= end and value >= before - SAME_K:
                back = when
                break
            if value < low:
                low, low_ts = value, when
        loss = before - low
        if end is not None and (now_value := _last_before(pts, times, end)) is not None and now_value >= before - SAME_K:
            back = end                          # warm again before the run was over
        gone = _outage(pts, times, start - MAX_OUTAGE_S, back if back is not None else until)
        if gone:
            status, back = "unknown", None
            if end is not None:
                spans.pop()                     # not measured: no example for later runs
        elif end is None:
            status = "running"
        elif loss < MIN_LOSS_K:
            status, back = "no_drop", end
        elif back is not None:
            status = "recovered"
        else:
            status = "recovering" if now < limit else "not_recovered"
        row: dict[str, Any] = {
            "start_ts": round(start), "end_ts": round(end) if end is not None else None, "status": status,
            "before_c": round(before, 1), "low_c": round(low, 1), "low_ts": round(low_ts), "loss_k": round(loss, 1),
            "recovered_ts": round(back) if back is not None else None,
            "recovery_min": round((back - end) / 60) if back is not None and end is not None else None,
            "total_min": round((back - start) / 60) if back is not None and status == "recovered" else None,
            "expected_min": None, "expected_from_min": None, "expected_to_min": None, "expected_runs": len(climbs),
            "expected_runs_back": sum(c < math.inf for c in climbs),
        }
        if status not in ("no_drop", "unknown") and (found := _expect(climbs)) is not None:
            middle, low_q, high_q = found
            row.update(expected_min=max(1, round(middle)), expected_from_min=max(1, round(low_q)),
                       expected_to_min=None if high_q is None else max(1, round(high_q)))
        rows.append(row)
    return rows


def summary(points: Sequence[Point], runs: Sequence[Run], now: float) -> dict[str, Any] | None:
    """The latest runs for the card; None without a room temperature."""
    if not any(value is not None for _, value in points):
        return None
    rows = analyse(points, runs, now)
    return {"needed_runs": MIN_RUNS, "runs": rows[-KEEP:]}
