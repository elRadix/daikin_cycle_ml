"""Conservative pairing of local recorder observations for #655."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

STEP_S = 1800
WINDOW_S = 8 * 3600
QUIET_S = 2 * 3600
TEMP_MAX_AGE_S = 3600
HEAT_MAX_AGE_S = 5 * 60
SUN_MAX_AGE_S = 16 * 3600


@dataclass(frozen=True)
class Trace:
    """An ordered step series; a null explicitly interrupts coverage."""

    ts: tuple[float, ...]
    val: tuple[float | None, ...]

    @classmethod
    def from_rows(cls, rows: Sequence[tuple[float, float | None]]) -> Trace:
        points = sorted(dict(rows).items())
        return cls(tuple(t for t, _ in points), tuple(v for _, v in points))

    def at(self, ts: float, max_age: int) -> float | None:
        i = bisect_right(self.ts, ts) - 1
        if i < 0 or ts - self.ts[i] > max_age:
            return None
        return self.val[i]

    def integral(self, start: float, end: float, max_age: int) -> float | None:
        """Integrate only fully covered intervals; do not bridge missing states."""
        i = bisect_right(self.ts, start) - 1
        area = 0.0
        while start < end:
            if i < 0:
                return None
            value = self.val[i]
            stop = min(end, self.ts[i + 1]) if i + 1 < len(self.ts) else end
            if value is None or stop - self.ts[i] > max_age:
                return None
            area += value * (stop - start)
            start = stop
            i += 1
        return area


@dataclass(frozen=True)
class Run:
    """A closed device-specific cycle and whether it is clean space heat."""

    start: float
    end: float
    clean_heat: bool


def window(start: int, *, room: Trace, outdoor: Trace, heat: Trace, sun: Trace,
           runs: Sequence[Run]) -> dict[str, Any] | None:
    end = start + WINDOW_S
    overlapping = [r for r in runs if r.start < end and r.end > start]
    if not overlapping or any(not r.clean_heat or r.start < start + QUIET_S for r in overlapping):
        return None
    if sun.integral(start, end, SUN_MAX_AGE_S) != 0:
        return None
    intervals: list[dict[str, Any]] = []
    total_kwh = 0.0
    for at in range(start, end, STEP_S):
        nxt = at + STEP_S
        a, b = room.at(at, TEMP_MAX_AGE_S), room.at(nxt, TEMP_MAX_AGE_S)
        o = outdoor.integral(at, nxt, TEMP_MAX_AGE_S)
        room_covered = room.integral(at, nxt, TEMP_MAX_AGE_S) is not None
        power = heat.integral(at, nxt, HEAT_MAX_AGE_S)
        if a is None or b is None or o is None or power is None or not room_covered:
            return None
        if power > 0 and not any(r.start < nxt and r.end > at for r in overlapping):
            return None
        total_kwh += power / 3600
        intervals.append({"offset_s": at - start, "room_start_c": a, "room_end_c": b,
                          "outdoor_mean_c": o / STEP_S, "heat_kw": power / STEP_S})
    if total_kwh < 4.0 or any(r["heat_kw"] != 0 for r in intervals[:QUIET_S // STEP_S]):
        return None
    return {"start_ts": start, "paired_and_unconfounded": True, "intervals": intervals}
