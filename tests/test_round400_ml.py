"""Round 400: prevent future persisted evidence and premature backfill completion."""
from __future__ import annotations

import time

import pytest
from freezegun import freeze_time

from custom_components.daikin_cycle_ml.const import DAILY_SUMMARY_BACKFILL_KEY
from custom_components.daikin_cycle_ml.storage import building_history as bh
from custom_components.daikin_cycle_ml.storage import reports as rs
from tests.test_495_building_history import _cycle, _sample
from tests.test_508_period_reports_coordinator import _mk_db


@pytest.fixture
async def db(tmp_path):
    actual = await _mk_db(tmp_path)
    try:
        yield actual
    finally:
        await actual.async_close()


async def _runs(db, now):
    valid = await db.async_insert_cycle({
        "start_ts": now - 9000, "end_ts": now - 8400, "duration_s": 600,
        "mode": "heating", "defrost_used": True, "defrost_s": 120,
    })
    future = await db.async_insert_cycle({
        "start_ts": now - 4000, "end_ts": now + 8000, "duration_s": 12000,
        "mode": "heating", "defrost_used": True, "defrost_s": 600,
    })
    assert valid is not None and future is not None
    return valid, future


async def test_status_counts_and_duration_ignore_future_end(db):
    now = time.time()
    await _runs(db, now)
    assert await db.async_count_cycles_since(now - 10000) == 1
    assert await db.async_avg_duration_since(now - 10000) == 600


async def test_defrost_duration_ignores_future_ending_cycle(db):
    now = time.time()
    await _runs(db, now)
    assert await db.async_defrost_duration_since(now - 10000) == 120


async def test_diagnostics_latest_features_ignore_future_end(db):
    now = time.time()
    valid, future = await _runs(db, now)
    await db.async_insert_features(valid, [1.0] * 12)
    await db.async_insert_features(future, [2.0] * 12)
    assert await db.async_get_latest_feature_vector() == {
        "cycle_id": valid, "vector": [1.0] * 12,
    }


async def test_future_alert_is_not_ranked_as_todays_latest(db):
    now = time.time()
    await db.async_insert_alert("test", "warning", "seen", ts=now - 300)
    await db.async_insert_alert("test", "warning", "future", ts=now + 3600)
    assert await db.async_count_alerts_since(now - 600) == 1
    rows = await db.async_fetch_alerts_since(now - 600, limit=1)
    assert [r["message"] for r in rows] == ["seen"]


async def test_failed_historical_rollup_can_retry_after_sqlite_error(db):
    now = time.time()
    start = now - 30 * 86400
    await db.async_insert_cycle({
        "start_ts": start, "end_ts": start + 600, "duration_s": 600, "mode": "heating",
    })
    conn = db._require()
    await conn.execute(
        "CREATE TRIGGER reject_daily BEFORE INSERT ON daily_summary "
        "BEGIN SELECT RAISE(ABORT, 'temporary failure'); END"
    )
    await conn.commit()
    assert await db.async_backfill_daily_summary() == 0
    assert await db.async_get_model_state(DAILY_SUMMARY_BACKFILL_KEY) is None
    await conn.execute("DROP TRIGGER reject_daily")
    await conn.commit()
    assert await db.async_backfill_daily_summary() > 0
    assert await db.async_get_model_state(DAILY_SUMMARY_BACKFILL_KEY)
    assert (await db.async_daily_summary(days=40))[0]["cycles"] == 1


@freeze_time("2026-12-01T12:00:00Z")
async def test_building_history_rejects_future_room_and_heat_evidence(db):
    now = time.time()
    day = rs.local_day(now)
    start = rs.day_start_ts(day) + 60
    conn = db._require()
    # Entirely elapsed sample and feature evidence, then a clock-skewed cycle/sample.
    await _cycle(conn, start, start + 600, 20.0)
    await _cycle(conn, start + 1200, now + 86400, 25.0)
    await _sample(conn, start + 60)
    await _sample(conn, now + 600)
    await rs.upsert_days(conn, [(day, "all", {}, [], False)])
    await bh.rebuild(conn)
    row = (await rs.fetch_days(conn, day, day, "all"))[0]["data"]
    assert row["indoor_mean"] == 20.0
    assert row["indoor_s"] == 600
    assert row["heat_sh_s"] == bh.SAMPLE_CAP_S


async def test_daily_summary_does_not_count_future_ending_as_closed(db):
    now = time.time()
    # Both start on the same UTC day, well before its end.
    day = rs.local_day(now - 86400)
    start = rs.day_start_ts(day) + 3600
    await db.async_insert_cycle({
        "start_ts": start, "end_ts": start + 600, "duration_s": 600,
        "mode": "heating",
    })
    await db.async_insert_cycle({
        "start_ts": start + 1200, "end_ts": now + 8000, "duration_s": 12000,
        "mode": "heating",
    })
    await db.async_rollup_day(day)
    daily = (await db.async_daily_summary(days=3))[0]
    assert daily["cycles"] == 1
    assert daily["total_duration_s"] == 600


async def test_midnight_continuation_has_valid_average_run_length(db):
    yesterday = rs.local_day(time.time() - 86400)
    midnight = rs.day_start_ts(yesterday)
    await db.async_insert_cycle({
        "start_ts": midnight - 600, "end_ts": midnight + 1200, "duration_s": 1800,
        "mode": "heating",
    })
    await db.async_rollup_day(yesterday)
    daily = next(r for r in await db.async_daily_summary(days=3) if r["day"] == yesterday)
    assert daily["cycles"] == 0
    assert daily["runs"] == 1
    assert daily["duration_avg"] == 1200
    assert daily["quality_avg"] is None


async def test_historical_backfill_does_not_replace_complete_day_with_retained_fragment(db):
    yesterday = rs.local_day(time.time() - 86400)
    start = rs.day_start_ts(yesterday) + 3600
    first = await db.async_insert_cycle({
        "start_ts": start, "end_ts": start + 600, "duration_s": 600,
        "mode": "heating",
    })
    await db.async_insert_cycle({
        "start_ts": start + 1200, "end_ts": start + 2400, "duration_s": 1200,
        "mode": "heating",
    })
    await db.async_rollup_day(yesterday)
    conn = db._require()
    # Only the second raw cycle survives a legacy retention/restore.
    await conn.execute("DELETE FROM cycles WHERE id = ?", (first,))
    await conn.commit()
    await db.async_backfill_daily_summary()
    daily = next(r for r in await db.async_daily_summary(days=3) if r["day"] == yesterday)
    assert daily["cycles"] == 2
    assert daily["total_duration_s"] == 1800


@freeze_time("2026-12-01T12:00:00Z")
async def test_zero_duration_completed_row_at_now_is_retained(db):
    now = time.time()
    conn = db._require()
    await conn.execute(
        "INSERT INTO cycles (start_ts, end_ts, duration_s, mode) VALUES (?,?,?,?)",
        (now, now, None, "heating"),
    )
    await conn.commit()
    assert await db.async_rollup_day(rs.local_day(now)) == 1
    row = (await db.async_daily_summary(days=1))[0]
    assert row["cycles"] == 1
    assert row["total_duration_s"] == 0
