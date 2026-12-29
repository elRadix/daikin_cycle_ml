"""#1574: how long the runs of a day were, for the bars of the Duration tab.

The day table only keeps sums. ``part_mins`` lists each run's time on that
day, the running one last (``part_open``). ``run_mins`` lists whole runs on
the day they started: the day table cuts a run at midnight, so a heating run
of 22 hours looked like two of about 11.
"""
from __future__ import annotations

import datetime as dt
import time
from collections.abc import Sequence
from typing import Any

from . import reports as report_dates

Key = tuple[str, str]


async def annotate(db: Any, rows: Sequence[dict[str, Any]]) -> None:
    """Set ``run_mins``, ``part_mins`` (minutes, in start order) and ``part_open``."""
    if not rows:
        return
    tz = db.report_tz
    now = time.time()
    today = report_dates.local_day(now, tz)
    whole: dict[Key, list[float]] = {}
    parts: dict[Key, list[float]] = {}
    since = report_dates.day_start_ts(min(str(r["day"]) for r in rows), tz)
    async with db._require().execute(
        "SELECT start_ts, end_ts, mode FROM cycles WHERE end_ts IS NOT NULL AND end_ts > ? "
        "AND end_ts <= ? AND start_ts <= end_ts "
        "AND COALESCE(is_transient, 0) = 0 ORDER BY start_ts", (since, now),
    ) as cur:
        runs = [(float(start), float(end), mode or "unknown") async for start, end, mode in cur]
    for start, end, mode in runs:
        day = report_dates.local_day(start, tz)
        whole.setdefault((day, mode), []).append(round((end - start) / 60.0, 1))
        while (begin := report_dates.day_start_ts(day, tz)) < end:
            left = min(end, begin + report_dates.day_length_s(day, tz)) - max(start, begin)
            parts.setdefault((day, mode), []).append(round(left / 60.0, 1))
            day = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
    for row in rows:
        key = (str(row["day"]), str(row.get("mode") or "unknown"))
        row["run_mins"] = whole.get(key, [])
        mins = parts.get(key, [])
        rest = round(float(row.get("total_duration_s") or 0) / 60.0 - sum(mins), 1)
        row["part_open"] = key[0] == today and int(row.get("runs") or 0) > len(mins) and rest > 0
        row["part_mins"] = [*mins, rest] if row["part_open"] else mins
