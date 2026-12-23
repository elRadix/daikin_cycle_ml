"""#1574: full length of each finished run, on the day it started.

The day table splits a run at midnight, so its figures are parts of runs. A
heating run of 22 hours looked like two runs of about 11.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from . import reports as report_dates


async def annotate(db: Any, rows: Sequence[dict[str, Any]]) -> None:
    """Set ``run_mins`` (minutes, in start order) on the day rows."""
    if not rows:
        return
    lengths: dict[tuple[str, str], list[float]] = {}
    since = report_dates.day_start_ts(min(str(r["day"]) for r in rows), db.report_tz)
    async with db._require().execute(
        "SELECT start_ts, end_ts, mode FROM cycles WHERE end_ts IS NOT NULL AND start_ts >= ? "
        "AND COALESCE(is_transient, 0) = 0 ORDER BY start_ts", (since,),
    ) as cur:
        async for start, end, mode in cur:
            key = (report_dates.local_day(float(start), db.report_tz), mode or "unknown")
            lengths.setdefault(key, []).append(round((float(end) - float(start)) / 60.0, 1))
    for row in rows:
        row["run_mins"] = lengths.get((str(row["day"]), str(row.get("mode") or "unknown")), [])
