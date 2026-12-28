"""#1606: how fast the room cools without heat and warms up with it.

Room start/stop turns heating off when the room is warm and may turn it on
again after the minimum rest. In a home whose air changes quickly (fan coils,
little mass) two things go wrong with a narrow margin: the room is cold before
the rest is over, or the run that follows is so short that the compressor
starts too often. The earlier pauses and runs of the same home tell both. A
pause is a stop of heating or a hot-water run: both leave the room without
heat. A run after hot water does not count: the water is still hot then and the
room warms much faster. Everything is measured in the room, so floor heating,
radiators and fan coils need no setting. Pure functions, no Home Assistant.
"""
from __future__ import annotations

import math
import statistics
from bisect import bisect_right
from collections.abc import Sequence
from typing import Any, NamedTuple

from .dhw_room import MAX_OUTAGE_S, SAME_K, Point, _last_before, _outage

# How long it lasted (min), and after how many minutes the room had changed 0.1, 0.2, ... K.
Span = tuple[float, tuple[float, ...]]

MIN_PAUSE_S = 1200.0    # shorter: the unit's own cycling, still the same run
STEPS = 40              # up to 4 K
KEEP = 12               # the latest ones
MIN_SPANS = 3
CEILING_K = 1.0         # this far over the stop limit heating always goes off


class Learned(NamedTuple):
    pauses: tuple[Span, ...] = ()
    runs: tuple[Span, ...] = ()     # each after a stop of heating


def learn(points: Sequence[Point], heating: Sequence[tuple[float, float]], water: Sequence[tuple[float, float]], now: float) -> Learned:
    """The finished pauses between runs of space heating and the runs after them, oldest first."""
    pts = [p for p in points if p[0] <= now]
    times = [p[0] for p in pts]
    runs: list[tuple[float, float]] = []
    for start, end in sorted(heating):
        if runs and start - runs[-1][1] < MIN_PAUSE_S:
            runs[-1] = (runs[-1][0], max(end, runs[-1][1]))
        else:
            runs.append((start, end))
    cooled = [_span(pts, times, before[1], after[0], -1) for before, after in zip(runs, runs[1:], strict=False)]
    warmed = [_span(pts, times, after[0], after[1], 1) for before, after in zip(runs, runs[1:], strict=False)
              if not any(a < after[0] and b > before[1] for a, b in water)]
    return Learned(tuple(s for s in cooled if s)[-KEEP:], tuple(s for s in warmed if s)[-KEEP:])


def _span(points: Sequence[Point], times: Sequence[float], start: float, end: float, sign: int) -> Span | None:
    first = _last_before(points, times, start)
    if first is None or _outage(points, times, start - MAX_OUTAGE_S, end):
        return None
    found: list[float] = []
    for when, value in points[bisect_right(times, start):bisect_right(times, end)]:
        while value is not None and len(found) < STEPS and sign * (value - first) >= (len(found) + 1) / 10 - SAME_K:
            found.append((when - start) / 60)
    return (end - start) / 60, tuple(found)


def _known(rows: Sequence[Span], change_k: float, need_min: float) -> list[float]:
    """Minutes until the room changed that much, of every span that can tell whether it took ``need_min``."""
    step = max(1, math.ceil(change_k * 10 - 0.5))
    minutes = [(lasted, spans[step - 1] if len(spans) >= step else math.inf) for lasted, spans in rows]
    return [m for lasted, m in minutes if m < math.inf or lasted >= need_min]


def _too_short(rows: Sequence[Span], change_k: float, need_min: float) -> bool | None:
    known = _known(rows, change_k, need_min)
    return sum(m < need_min for m in known) * 2 > len(known) if len(known) >= MIN_SPANS else None


def _expected(rows: Sequence[Span], change_k: float) -> int | None:
    known = _known(rows, change_k, 0)
    middle = statistics.median_low(known) if len(known) >= MIN_SPANS else math.inf
    return round(middle) if middle < math.inf else None


def review(learned: Learned, *, room_c: float, target_c: float, hysteresis_k: float, rest_min: float, run_min: float,
           stop_k: float | None = None) -> dict[str, Any]:
    """What a stop would give in this home, and why a warm room is not stopped yet.

    ``wait`` is "rest" when the room is cold before the minimum rest is over,
    "run" when it is warm again before the minimum run is over, else None."""
    on_below, off_above = target_c - hysteresis_k, target_c + (hysteresis_k if stop_k is None else stop_k)

    def short(at_c: float) -> str | None:
        change = at_c - on_below
        return "rest" if _too_short(learned.pauses, change, rest_min) else "run" if _too_short(learned.runs, change, run_min) else None

    wait = short(room_c) if off_above < room_c < off_above + CEILING_K else None
    stop_c = off_above
    if wait:
        stop_c = next((c for step in range(1, int(CEILING_K * 10))
                       if (c := room_c + step / 10) < off_above + CEILING_K and not short(c)), off_above + CEILING_K)
    change = max(room_c, off_above) - on_below
    return {"wait": wait, "cool_min": _expected(learned.pauses, change), "warm_min": _expected(learned.runs, change),
            "rest_min": round(rest_min), "run_min": round(run_min), "on_below_c": round(on_below, 1), "stop_c": round(stop_c, 1),
            # Slow homes (floor heating): not seen to the end, but long enough.
            "rest_ok": _too_short(learned.pauses, change, rest_min) is False, "run_ok": _too_short(learned.runs, change, run_min) is False,
            "pauses": len(learned.pauses), "runs": len(learned.runs)}
