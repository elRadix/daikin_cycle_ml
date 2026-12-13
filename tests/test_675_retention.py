"""Regression coverage for retention preserving finalized daily totals (#675)."""
from __future__ import annotations

import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.storage.db import CycleDB

BRUSSELS = ZoneInfo("Europe/Brussels")


def _ts(day: int, hour: int, minute: int = 0) -> float:
    return datetime(2026, 3, day, hour, minute, tzinfo=BRUSSELS).timestamp()


@pytest.fixture
async def db(tmp_path):
    previous_tz = os.environ.get("TZ")
    os.environ["TZ"] = "Europe/Brussels"
    time.tzset()
    database = CycleDB(tmp_path / "retention.db")
    await database.async_initialize()
    try:
        yield database
    finally:
        await database.async_close()
        if previous_tz is None:
            os.environ.pop("TZ")
        else:
            os.environ["TZ"] = previous_tz
        time.tzset()


async def _cycle(db: CycleDB, start: float, end: float, mode: str = "heating") -> int:
    return await db.async_insert_cycle({
        "start_ts": start, "end_ts": end, "duration_s": end - start, "mode": mode,
    })


async def _totals(db: CycleDB, day: int) -> dict[str, tuple[int, int, int]]:
    return {
        r["mode"]: (r["cycles"], r["total_duration_s"], r["runs"])
        for r in await db.async_daily_summary(days=36500)
        if r["day"] == f"2026-03-{day:02d}"
    }


async def _maintenance(db, monkeypatch, now):
    monkeypatch.setattr(time, "time", lambda: now)
    return await db.async_run_maintenance(cycle_retention_days=1, vacuum=False)


async def test_two_cutoffs_do_not_shrink_a_complete_day(db, monkeypatch):
    await _cycle(db, _ts(27, 8), _ts(27, 9))
    await _cycle(db, _ts(27, 12), _ts(27, 13))
    original = {"heating": (2, 7200, 2)}
    await db.async_rollup_day("2026-03-27")
    assert await _totals(db, 27) == original

    await _maintenance(db, monkeypatch, _ts(28, 10))
    await _maintenance(db, monkeypatch, _ts(28, 14))
    assert await _totals(db, 27) == original
    result = await _maintenance(db, monkeypatch, _ts(29, 13))
    assert result["cycles_deleted"] == 2
    assert await _totals(db, 27) == original


async def test_retention_preserves_midnight_dst_and_separate_modes(db, monkeypatch):
    await _cycle(db, _ts(28, 23), _ts(29, 4))
    await _cycle(db, _ts(29, 8), _ts(29, 9), "dhw")
    # Ends after the first whole-day cutoff, but already contributes to the 29th.
    await _cycle(db, _ts(29, 23, 30), _ts(30, 0, 30))
    expected_28 = {"heating": (1, 3600, 1)}
    expected_29 = {"dhw": (1, 3600, 1), "heating": (1, 12600, 2)}
    result = await _maintenance(db, monkeypatch, _ts(31, 12))
    assert result["cycles_deleted"] == 2
    assert await _totals(db, 28) == expected_28
    assert await _totals(db, 29) == expected_29

    # A follow-up rollup or whole-history repair sees only the surviving row.
    await db.async_rollup_day("2026-03-29")
    await db._rebuild_all_daily_summary()
    assert await _totals(db, 29) == expected_29
    assert await _totals(db, 28) == expected_28

    await db.async_close()
    await db.async_open()
    april1 = datetime(2026, 4, 1, 12, tzinfo=BRUSSELS).timestamp()
    result = await _maintenance(db, monkeypatch, april1)
    assert result["cycles_deleted"] == 1
    assert await _totals(db, 29) == expected_29
    assert await _totals(db, 30) == {"heating": (0, 1800, 1)}


async def test_retention_rollup_failure_keeps_rows_and_features_for_retry(db, monkeypatch):
    cycle_id = await _cycle(db, _ts(27, 6), _ts(27, 7))
    conn = db._require()
    await conn.execute("INSERT INTO features(cycle_id, vector_json) VALUES (?, '[]')", (cycle_id,))
    await conn.commit()

    async def fail(*args, **kwargs):
        raise RuntimeError("synthetic rollup failure")

    with monkeypatch.context() as patch:
        patch.setattr(db, "async_rollup_day", fail)
        result = await _maintenance(db, patch, _ts(29, 13))
        assert result["cycles_deleted"] == 0
        assert await db.async_count("cycles") == 1
        assert await db.async_count("features") == 1

    result = await _maintenance(db, monkeypatch, _ts(29, 13))
    assert result["cycles_deleted"] == 1
    assert await db.async_count("features") == 0
    assert await _totals(db, 27) == {"heating": (1, 3600, 1)}


async def test_open_cycle_delays_finalizing_an_overlapping_day(db, monkeypatch):
    await _cycle(db, _ts(27, 8), _ts(27, 9))
    conn = db._require()
    await conn.execute("INSERT INTO cycles(start_ts, mode) VALUES (?, 'heating')", (_ts(27, 23),))
    await conn.commit()

    result = await _maintenance(db, monkeypatch, _ts(29, 13))
    assert result["cycles_deleted"] == 0

    await conn.execute(
        "UPDATE cycles SET end_ts = ?, duration_s = ? WHERE end_ts IS NULL",
        (_ts(28, 1), 7200),
    )
    await conn.commit()
    result = await _maintenance(db, monkeypatch, _ts(29, 13))
    assert result["cycles_deleted"] == 1
    assert await _totals(db, 27) == {"heating": (2, 7200, 2)}


async def test_live_detector_cycle_delays_finalizing_an_overlapping_day(db, monkeypatch):
    await _cycle(db, _ts(27, 8), _ts(27, 9))
    monkeypatch.setattr(time, "time", lambda: _ts(29, 13))
    result = await db.async_run_maintenance(
        cycle_retention_days=1, open_cycle_start=_ts(27, 23), vacuum=False,
    )
    assert result["cycles_deleted"] == 0
    assert await db.async_count("cycles") == 1


async def test_zero_length_midnight_record_prunes_without_finalizing_day(db, monkeypatch):
    midnight = _ts(27, 0)
    await _cycle(db, midnight, midnight)
    result = await _maintenance(db, monkeypatch, _ts(29, 13))
    assert result["cycles_deleted"] == 1
    assert result["days_rolled_up"] == 0
    assert not await _totals(db, 27)

    # This day wasn't finalized, so later valid historical data can be rolled up.
    await _cycle(db, _ts(27, 8), _ts(27, 9))
    assert await db.async_rollup_day("2026-03-27") == 1
    assert await _totals(db, 27) == {"heating": (1, 3600, 1)}
