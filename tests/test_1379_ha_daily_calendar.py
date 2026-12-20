"""HA-local daily reporting must not depend on the process timezone (#1379)."""
from datetime import date, datetime
from types import SimpleNamespace
import time
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine.local_calendar import day_start, report_zone
from tests.test_400_daily_summary_midnight import _ins, _mk_db


@pytest.mark.parametrize("name", ["Unconfigured/TimeZone", ""])
def test_invalid_ha_zone_uses_process_calendar(name):
    assert report_zone(SimpleNamespace(config=SimpleNamespace(time_zone=name))) is None


@pytest.mark.parametrize(("day", "hours"), [("2026-03-29", 23), ("2026-10-25", 25)])
async def test_cycle_rollup_covers_entire_ha_day(tmp_path, monkeypatch, day, hours):
    zone = ZoneInfo("Europe/Brussels")
    day_date = date.fromisoformat(day)
    start = day_start(day_date, zone)
    end = start + hours * 3600
    monkeypatch.setattr(time, "time", lambda: end + 1800)
    db = await _mk_db(tmp_path)
    db.report_tz = zone
    try:
        # A run exceeding both local boundaries must occupy exactly the
        # actual HA day, not the UTC host's fixed-length calendar day.
        await _ins(db, start - 60, end + 60)
        await db.async_rollup_day(day)
        rows = await db.async_daily_summary()
        assert [(r["day"], r["total_duration_s"]) for r in rows] == [(day, hours * 3600)]
    finally:
        await db.async_close()


async def test_startup_does_not_duplicate_closed_legacy_days(tmp_path, monkeypatch):
    zone = ZoneInfo("Europe/Brussels")
    try:
        with monkeypatch.context() as scoped:
            scoped.setenv("TZ", "UTC")
            time.tzset()
            now = datetime(2026, 12, 21, 12, tzinfo=zone).timestamp()
            scoped.setattr(time, "time", lambda: now)
            db = await _mk_db(tmp_path)
            try:
                old_start = datetime(2026, 12, 19, 23, 30, tzinfo=zone).timestamp()
                await _ins(db, old_start, old_start + 3600)
                await db.async_rollup_day("2026-12-19")  # old clock: full run under UTC 19 Dec
                before = await db.async_daily_summary()
                assert {r["day"]: r["total_duration_s"] for r in before} == {"2026-12-19": 3600}

                db.report_tz = zone
                # The missing HA day would duplicate 30 minutes already
                # recorded in a legacy host-clock summary.
                await db.async_backfill_daily_summary_recent(days=3)
                assert await db.async_daily_summary() == before
            finally:
                await db.async_close()
    finally:
        time.tzset()
