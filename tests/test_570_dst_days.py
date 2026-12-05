"""#570: the daily rollups took a day as 86400 s.

On 2026-10-25 (Europe/Brussels, 25 h) the hour 23:00-24:00 belonged to no
day; on 2026-03-29 (23 h) one hour was counted on two days.
"""
from __future__ import annotations

import time

import pytest

from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import reports as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB, _next_day_start


@pytest.fixture
def brussels(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Brussels")
    time.tzset()
    yield
    monkeypatch.delenv("TZ")
    time.tzset()


def _ts(day: str, hh: int, mm: int = 0) -> float:
    """Wall-clock time of a day: hours counted from its midnight in real seconds."""
    return store.day_start_ts(day) + hh * 3600 + mm * 60


def test_next_day_start_follows_dst(brussels):
    for day, hours in (("2026-03-29", 23), ("2026-10-25", 25), ("2026-11-28", 24)):
        start = store.day_start_ts(day)
        assert _next_day_start(start) - start == hours * 3600


async def _runtime(db: CycleDB, day: str) -> int:
    await db.async_rollup_day(day)
    async with db._require().execute(
            "SELECT COALESCE(SUM(total_duration_s), 0) FROM daily_summary WHERE day = ?", (day,)) as cur:
        return int((await cur.fetchone())[0])


async def test_the_long_and_short_day_count_every_run_once(tmp_path, brussels):
    db = CycleDB(str(tmp_path / "dst.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        # the last 40 minutes of the 25 h day (24 h 10 min after its midnight)
        s = _ts("2026-10-25", 24, 10)
        await db.async_insert_cycle({"start_ts": s, "end_ts": s + 2400, "duration_s": 2400, "mode": "heating"})
        assert await _runtime(db, "2026-10-25") == 2400
        assert await _runtime(db, "2026-10-26") == 0
        # the last hour of the 23 h day is the first hour of the next only
        s = _ts("2026-03-30", 0, 10)
        await db.async_insert_cycle({"start_ts": s, "end_ts": s + 2400, "duration_s": 2400, "mode": "heating"})
        assert await _runtime(db, "2026-03-29") == 0
        assert await _runtime(db, "2026-03-30") == 2400
    finally:
        await db.async_close()


async def test_hourly_cop_of_the_long_day_keeps_its_last_hour(tmp_path, brussels):
    db = CycleDB(str(tmp_path / "dst2.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        t = _ts("2026-10-25", 24, 5)          # 23:05 local, the 25th hour
        for i in range(6):
            await db.async_insert_cop_sample({"ts": t + i * 300, "cop": 4.0, "lwt": 32.0, "outdoor": 5.0,
                                              "flow_lmin": 14.0, "mode": "heating"})
        await db._rebuild_cop_hourly_for_hours([int(t // 3600)])
        rows = await rb.hourly_cop_by_day(db._require(), "2026-10-25", "2026-10-25")
        assert rows["2026-10-25"] == [(5.0, 4.0, 6)]
    finally:
        await db.async_close()
