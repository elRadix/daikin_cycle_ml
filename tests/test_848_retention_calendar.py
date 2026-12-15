"""Finalize each affected HA day before pruning raw cycles."""

import time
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


@freeze_time("2026-03-05T12:00:00Z")
async def test_startup_backfill_visits_both_days_of_a_closed_cycle(db):
    db.report_tz = ZoneInfo("Europe/Brussels")
    start = datetime.fromisoformat("2026-01-01T22:45:00+00:00").timestamp()
    await db.async_insert_cycle(_rec(start, 30))
    assert await db.async_backfill_daily_summary() == 2
    async with db._require().execute(
        "SELECT day,cycles,total_duration_s FROM daily_summary WHERE mode='heating' ORDER BY day"
    ) as cur:
        assert [tuple(row) for row in await cur.fetchall()] == [
            ("2026-01-01", 1, 900), ("2026-01-02", 0, 900)
        ]


@pytest.fixture
def utc_host(monkeypatch):
    try:
        with monkeypatch.context() as patch:
            patch.setenv("TZ", "UTC")
            time.tzset()
            yield
    finally:
        time.tzset()


@freeze_time("2026-03-05T12:00:00Z")
async def test_rebuild_uses_home_assistant_day_not_host_day(db, utc_host):
    db.report_tz = ZoneInfo("Europe/Brussels")
    start = datetime.fromisoformat("2026-01-01T23:15:00+00:00").timestamp()
    await db.async_insert_cycle(_rec(start, 30))
    assert await db._rebuild_all_daily_summary() == 1
    async with db._require().execute(
        "SELECT day,cycles,total_duration_s FROM daily_summary WHERE mode='heating'"
    ) as cur:
        assert [tuple(row) for row in await cur.fetchall()] == [("2026-01-02", 1, 1800)]


@freeze_time("2026-01-02T03:00:00Z")
async def test_summary_cycle_days_excludes_midnight_end_and_filters_open_rows(db):
    db.report_tz = ZoneInfo("Europe/Brussels")
    start = datetime.fromisoformat("2026-01-01T22:30:00+00:00").timestamp()
    await db.async_insert_cycle(_rec(start, 30))
    conn = db._require()
    await conn.execute(
        "INSERT INTO cycles (start_ts, end_ts, duration_s, mode) VALUES (?,NULL,NULL,'heating')",
        (start + 7200,),
    )
    await conn.commit()
    assert await db._summary_cycle_days() == ["2026-01-01"]
    assert await db._summary_cycle_days(include_open=True) == ["2026-01-01", "2026-01-02"]
