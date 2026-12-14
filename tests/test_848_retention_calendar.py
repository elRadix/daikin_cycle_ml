"""Finalize each affected HA day before pruning raw cycles."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from freezegun import freeze_time

from tests.test_443_ml_v2_wiring import _rec
from tests.test_443_ml_v2_wiring import db as db



@pytest.mark.parametrize(("iso_start", "expected"), [
    ("2026-01-01T23:15:00+00:00", [("2026-01-02", 1800)]),
    ("2026-01-01T22:45:00+00:00", [("2026-01-01", 900), ("2026-01-02", 900)]),
    ("2026-01-01T22:30:00+00:00", [("2026-01-01", 1800)]),  # exclusive midnight end
    ("2026-03-29T21:45:00+00:00", [("2026-03-29", 900), ("2026-03-30", 900)]),
])
async def test_retention_finalizes_local_day_before_removing_cycle(db, iso_start, expected):
    db.report_tz = ZoneInfo("Europe/Brussels")
    start = datetime.fromisoformat(iso_start).timestamp()
    await db.async_insert_cycle(_rec(start, 30))
    with freeze_time("2026-04-04T12:00:00Z"):
        await db.async_run_maintenance(cycle_retention_days=1, vacuum=False)
    assert await db.async_get_cycle_by_start_ts(start) is None
    async with db._require().execute(
        "SELECT day,total_duration_s FROM daily_summary WHERE mode='heating' AND total_duration_s > 0 ORDER BY day"
    ) as cur:
        assert [tuple(r) for r in await cur.fetchall()] == expected
    for day, _ in expected:
        assert await db.async_get_model_state(f"retention.finalized_day.{day}") is True


async def test_pending_open_cycle_protects_the_correct_local_day(db):
    db.report_tz = ZoneInfo("Europe/Brussels")
    previous = datetime.fromisoformat("2026-01-01T22:15:00+00:00").timestamp()
    same_day = datetime.fromisoformat("2026-01-01T23:15:00+00:00").timestamp()
    pending = datetime.fromisoformat("2026-01-01T23:50:00+00:00").timestamp()
    await db.async_insert_cycle(_rec(previous, 30))
    await db.async_insert_cycle(_rec(same_day, 30))
    with freeze_time("2026-01-10T12:00:00Z"):
        await db.async_run_maintenance(cycle_retention_days=1, vacuum=False, open_cycle_start=pending)
    assert await db.async_get_cycle_by_start_ts(previous) is None
    assert await db.async_get_cycle_by_start_ts(same_day) is not None
    assert await db.async_get_model_state("retention.finalized_day.2026-01-02") is None
