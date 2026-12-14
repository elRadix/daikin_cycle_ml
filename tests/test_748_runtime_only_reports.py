"""#748: recover weather from the independently persisted runtime accumulator."""
from __future__ import annotations

import asyncio
import datetime as dt
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.const import REPORTS_BACKFILL_MARKER
from custom_components.daikin_cycle_ml.engine import day_expect, period_reports
from custom_components.daikin_cycle_ml.storage import report_builder as builder, report_query as query, reports as store
from tests.test_508_period_reports_coordinator import OUT, _coord, _mk_db

FIRST = "2026-10-25"
LATER = "2026-10-26"
TODAY = "2026-10-30"
WEATHER = {"outdoor_s": 60.0, "outdoor_sum": 360.0, "outdoor_min": 5, "outdoor_max": 7}


@pytest.fixture
async def db(tmp_path):
    instance = await _mk_db(tmp_path)
    try:
        yield instance
    finally:
        await instance.async_close()


async def _report(db, day):
    return await query.get_report(db._require(), period_type="day", key=day, include_days=True)


def _assert_weather_only(report):
    assert report["found"] and report["data"]["degree_days"]["nl18"] == 12.0
    assert report["data"]["el_kwh"] is None and report["data"]["th_kwh"] is None
    (day,) = report["days"]
    assert (day["outdoor_min"], day["outdoor_mean"], day["outdoor_max"]) == (5, 6, 7)
    assert day["el_kwh"] is None and day["th_kwh"] is None and day["runtime_s"] == 0
    assert report["by_mode"] == {} and report["hours"] == []


async def test_backfill_takes_runtime_commit_even_without_the_following_energy_commit(db):
    c = _coord(db)
    c._runtime_day_key = c._energy_day_key = FIRST
    c._last_runtime_persist_ts = c._last_energy_persist_ts = 0
    now = dt.datetime(2026, 10, 25, 16, tzinfo=dt.UTC).timestamp()
    c._last_runtime_tick_ts = now - 60
    c._tick_buh_and_defrost({OUT: 5.0}, now - 30)
    c._tick_buh_and_defrost({OUT: 7.0}, now)
    next_step = asyncio.Event()

    async def hold_forecast():
        next_step.set()
        await asyncio.Future()

    c._persist_forecast_acc = hold_forecast
    c._maybe_refresh_weather = AsyncMock()
    task = asyncio.create_task(c._maybe_persist_accumulators(now))
    await asyncio.wait_for(next_step.wait(), timeout=3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await db.async_get_model_state("energy_acc." + FIRST) is None
    assert await store.first_source_day(db._require()) == FIRST
    built = await builder.build_reports(db, today=LATER)
    assert built["days"] == 1
    _assert_weather_only(await _report(db, FIRST))

    c._runtime_day_key = c._energy_day_key = LATER
    await c._persist_runtime_acc()
    await c._persist_energy_acc()
    await builder.build_reports(db, today=TODAY)
    _assert_weather_only(await _report(db, FIRST))
    later = await _report(db, LATER)
    assert later["data"]["el_kwh"] == later["data"]["th_kwh"] == 0
    assert later["data"]["degree_days"]["nl18"] == 12.0


@pytest.mark.parametrize("weather", [
    {"outdoor_s": 0, "outdoor_sum": 360}, {"outdoor_s": 60},
    {"outdoor_s": 60, "outdoor_sum": "bad"}, {"outdoor_s": True, "outdoor_sum": 6},
    {"outdoor_s": 60, "outdoor_sum": 10 ** 400}, {"outdoor_s": 1e-308, "outdoor_sum": 1e308},
])
async def test_invalid_runtime_weather_does_not_create_a_source_day(db, weather):
    await db.async_set_model_state("runtime_acc." + FIRST, weather)
    assert await store.first_source_day(db._require()) is None
    assert (await builder.build_reports(db, today=TODAY))["days"] == 0


async def test_upgrade_recovers_missing_pre_cursor_day_without_rewriting_archived_totals(db):
    from freezegun import freeze_time

    conn = db._require()
    # Recreate an already-current old report cache before restoring retained weather.
    await db.async_set_model_state("energy_acc." + LATER, {"heating_el_kwh": 0, "heating_th_kwh": 0})
    await db.async_set_model_state("runtime_acc." + LATER, WEATHER)
    await builder.build_reports(db, today=TODAY)
    later = await _report(db, LATER)
    assert later["data"]["el_kwh"] == 0
    existing = {"outdoor_mean": 7.0, "el_kwh": 91.25, "th_kwh": 366.0}
    await store.upsert_period(conn, "month", "2026-10", "all", "2026-10-01", "2026-10-31",
                              existing, True, force=True)
    await db.async_set_model_state("runtime_acc." + FIRST, WEATHER)
    await db.async_set_model_state("runtime_acc.2026-10-23", {"outdoor_s": 60})
    # Another older runtime source already has a finalized day: it is not replaced.
    saved = {"outdoor_mean": 33.0, "el_kwh": 42.0}
    await store.upsert_days(conn, [("2026-10-24", "all", saved, [], True)])
    await db.async_set_model_state(REPORTS_BACKFILL_MARKER, {"completed": True})
    state = await db.async_get_model_state(builder.REPORTS_STATE_KEY)
    state = {k: v for k, v in state.items() if k != builder.RUNTIME_WEATHER_REPAIR_KEY}
    await db.async_set_model_state(builder.REPORTS_STATE_KEY, {
        **state, "expect_v": day_expect.EXPECT_VERSION, "checks_v": period_reports.CHECKS_VERSION,
    })
    c = _coord(db)
    c.async_refresh_report_summary = AsyncMock()
    with freeze_time(TODAY + " 12:00", tick=True):
        assert await c._maybe_backfill_reports() is False
        _assert_weather_only(await _report(db, FIRST))
        rows = await store.fetch_periods(conn, "month", ["2026-10"], mode="all")
        assert rows[0]["data"] == existing
        assert (await store.fetch_days(conn, "2026-10-24", "2026-10-24"))[0]["data"] == saved
        assert not (await _report(db, "2026-10-23"))["found"]
        assert (await _report(db, LATER))["data"] == later["data"]
        c.async_build_reports = AsyncMock()
        assert await c._maybe_backfill_reports() is False
        c.async_build_reports.assert_not_awaited()


async def test_upgrade_rolls_back_day_when_the_report_index_cannot_be_written(db):
    from sqlite3 import IntegrityError

    await db.async_set_model_state("energy_acc." + LATER, {"heating_el_kwh": 0})
    await builder.build_reports(db, today=TODAY)
    await db.async_set_model_state("runtime_acc." + FIRST, WEATHER)
    state = await db.async_get_model_state(builder.REPORTS_STATE_KEY)
    state.pop(builder.RUNTIME_WEATHER_REPAIR_KEY)
    await db.async_set_model_state(builder.REPORTS_STATE_KEY, state)
    conn = db._require()
    await conn.execute("""
        CREATE TEMP TRIGGER reject_recovery BEFORE INSERT ON period_reports
        WHEN NEW.period_type='day' AND NEW.period_key='2026-10-25'
        BEGIN SELECT RAISE(ABORT, 'cannot index recovered report'); END
    """)
    with pytest.raises(IntegrityError, match="cannot index recovered report"):
        await builder.build_reports(db, today=TODAY)
    assert await store.fetch_days(conn, FIRST, FIRST) == []
    assert not (await db.async_get_model_state(builder.REPORTS_STATE_KEY)).get(builder.RUNTIME_WEATHER_REPAIR_KEY)
    await conn.execute("DROP TRIGGER reject_recovery")
    await builder.build_reports(db, today=TODAY)
    _assert_weather_only(await _report(db, FIRST))


async def test_upgrade_respects_pre_cursor_days_with_other_evidence(db):
    await db.async_set_model_state("energy_acc." + LATER, {"heating_el_kwh": 0})
    await builder.build_reports(db, today=TODAY)
    await db.async_set_model_state("runtime_acc." + FIRST, WEATHER)
    await db.async_set_model_state("energy_acc." + FIRST, {"heating_el_kwh": 5.0, "heating_th_kwh": 20.0})
    state = await db.async_get_model_state(builder.REPORTS_STATE_KEY)
    state.pop(builder.RUNTIME_WEATHER_REPAIR_KEY)
    await db.async_set_model_state(builder.REPORTS_STATE_KEY, state)
    await builder.build_reports(db, today=TODAY)
    # This targeted weather repair must not insert a weather-only row and
    # finalize away the richer source evidence.
    assert not (await _report(db, FIRST))["found"]
    assert (await db.async_get_model_state("energy_acc." + FIRST))["heating_el_kwh"] == 5.0


async def test_invalid_runtime_date_or_json_does_not_take_precedence(db):
    conn = db._require()
    await conn.executemany("INSERT INTO model_state (key, value_json, updated_ts) VALUES (?,?,0)", [
        ("runtime_acc.2026-00-01", '{"outdoor_s": 60, "outdoor_sum": 360}'),
        ("runtime_acc.20261020", '{"outdoor_s": 60, "outdoor_sum": 360}'),
        ("runtime_acc.2026-07-01", '[bad-json'),
    ])
    await conn.commit()
    await db.async_set_model_state("runtime_acc." + FIRST, WEATHER)
    assert await store.first_source_day(conn) == FIRST


async def test_repair_does_not_overwrite_a_day_saved_after_discovery(db, monkeypatch):
    await db.async_set_model_state("energy_acc." + LATER, {"heating_el_kwh": 0})
    await builder.build_reports(db, today=TODAY)
    await db.async_set_model_state("runtime_acc." + FIRST, WEATHER)
    state = await db.async_get_model_state(builder.REPORTS_STATE_KEY)
    state.pop(builder.RUNTIME_WEATHER_REPAIR_KEY)
    await db.async_set_model_state(builder.REPORTS_STATE_KEY, state)
    original_fetch = store.fetch_sources
    saved = {"outdoor_mean": 7.2, "el_kwh": 11, "th_kwh": 44}

    async def save_concurrently(conn, first, last, *, sample_interval_s, tz=None):
        rows = await original_fetch(conn, first, last, sample_interval_s=sample_interval_s, tz=tz)
        if last == FIRST:
            await store.upsert_days(conn, [(FIRST, "all", saved, [], True)])
        return rows

    monkeypatch.setattr(store, "fetch_sources", save_concurrently)
    await builder.build_reports(db, today=TODAY)
    (row,) = await store.fetch_days(db._require(), FIRST, FIRST)
    assert row["data"] == saved


async def test_repair_is_noop_when_all_retained_days_are_already_saved(db):
    await db.async_set_model_state("runtime_acc." + FIRST, WEATHER)
    await builder.build_reports(db, today=TODAY)
    before = await store.fetch_days(db._require(), FIRST, FIRST)
    state = await db.async_get_model_state(builder.REPORTS_STATE_KEY)
    state.pop(builder.RUNTIME_WEATHER_REPAIR_KEY)
    await db.async_set_model_state(builder.REPORTS_STATE_KEY, state)
    assert (await builder.build_reports(db, today=TODAY))["days"] == 0
    assert await store.fetch_days(db._require(), FIRST, FIRST) == before
