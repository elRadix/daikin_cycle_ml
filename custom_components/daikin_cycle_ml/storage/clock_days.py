"""#1574: the day the clocks go back lasts 25 hours; older versions counted 24.

Day rows made then miss the last hour (or, in spring, hold an hour of the
next day). They are rolled up once more from the stored runs. The normal
history guard applies: a day whose runs are no longer complete stays as it is.
"""
from __future__ import annotations

from typing import Any

from . import reports as report_dates

MARKER = "data_migration_clock_days_v1_completed"
DAY_S = 86400.0


async def repair(db: Any) -> int:
    """Roll the clock-change days up again, once; the number of days redone."""
    if await db.async_get_model_state(MARKER):
        return 0
    async with db._require().execute("SELECT DISTINCT day FROM daily_summary ORDER BY day") as cur:
        days = [str(r[0]) for r in await cur.fetchall()]
    redone = 0
    for day in days:
        if report_dates.day_length_s(day, db.report_tz) != DAY_S:
            redone += bool(await db.async_rollup_day(day, preserve_history=True))
    await db.async_set_model_state(MARKER, {"completed": True, "days": redone})
    return redone
