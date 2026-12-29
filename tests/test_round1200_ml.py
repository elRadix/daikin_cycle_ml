"""Regression contracts for live EMHASS recovery and archived report chronology."""
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import emhass_bridge as bridge
from custom_components.daikin_cycle_ml.ml import kmeans_v2
from custom_components.daikin_cycle_ml.ml.adaptive_thresholds import AdaptiveThresholds
from custom_components.daikin_cycle_ml.storage import report_builder, reports
from tests.test_717_718_report_regressions import db
from tests.test_877_emhass_bridge import CFG, T, clock, evidence, packets, prepare


async def test_emhass_fresh_plan_survives_clock_rollback(hass, freezer, monkeypatch):
    obj = await prepare(hass, freezer, monkeypatch)
    obj.report(T + 7200)
    clock(freezer, T - 60)
    obj.report(T - 60)
    run, plan = packets()
    monkeypatch.setattr(bridge, "request", AsyncMock(side_effect=[run, plan, run]))
    await obj.capture(None)
    obj.report(T - 60)
    assert obj.latest is not None
    clock(freezer, T + 1800)
    evidence(hass)
    assert obj.report(T + 1800)["paired_slots"] == 1


async def test_emhass_conflict_does_not_repeat_storage_write(hass, freezer, monkeypatch):
    obj = await prepare(hass, freezer, monkeypatch)
    clock(freezer, T + 1800)
    evidence(hass)
    obj.report(T + 1800)
    evidence(hass, value=.5)
    obj.report(T + 1800)
    assert T in obj.conflicts
    await obj.history.flush()
    obj.report(T + 1800)
    assert not obj.history.dirty
    evidence(hass, complete=False)
    obj.report(T + 1800)
    assert not obj.history.dirty


@pytest.mark.parametrize("plans", [
    [[T + .5, 1200, T-90, T-30]],
    [[T, 1200, T-90, T-30], [T, 2000, T-90, T-30]],
])
async def test_emhass_invalid_restored_plan_cannot_certify_meter(hass, freezer, plans):
    clock(freezer, T + 3600)
    obj = bridge.Bridge(hass, "a", bridge.CONNECTION(CFG))
    await obj.history.store.async_save({"revision":"A", "rows": {str(T): [.4, True]}, "plans": plans})
    await obj.history.load()
    obj.restore_history(T + 3600)
    assert not obj.frozen and not obj.readings


@pytest.fixture
def historical(freezer):
    today = "2026-12-10"
    freezer.move_to(today + "T12:00:00Z")
    return today, reports.day_start_ts(today, UTC)


@pytest.mark.parametrize("mode", [None, "cooling"])
async def test_future_daily_archive_hidden_without_deleting(db, historical, mode):
    day, start = historical
    future = (datetime.fromtimestamp(start, UTC).date() + timedelta(days=1)).isoformat()
    conn = db._require()
    await conn.executemany("INSERT INTO daily_summary(day,mode,cycles,total_duration_s,updated_ts) VALUES(?,?,?,?,?)",
                           [(day, "cooling", 1, 1800,start), (future, "cooling", 1, 1800,start)])
    await conn.commit()
    assert [r["day"] for r in await db.async_daily_summary(mode=mode)] == [day]
    async with conn.execute("SELECT COUNT(*) FROM daily_summary") as cur:
        assert (await cur.fetchone())[0] == 2


async def test_future_end_does_not_expand_day_rebuild(db, historical):
    day, start = historical
    await db.async_insert_cycle({"start_ts":start+100, "end_ts":start+1800, "duration_s":1700,"mode":"heating"})
    await db.async_insert_cycle({"start_ts":start+3600, "end_ts":start+3*86400, "duration_s":100000,"mode":"cooling"})
    assert await db._summary_cycle_days() == [day]


async def test_future_run_does_not_supply_carry_quality(db, historical):
    day, start = historical
    for end, score in [(start+1800, 80), (start+86400, 10)]:
        await db.async_insert_cycle({"start_ts":start-3600-score,"end_ts":end,"duration_s":end-start+3600,
                                     "mode":"cooling","quality_score":score,"quality_version":2})
    conn = db._require()
    await conn.execute("INSERT INTO daily_summary(day,mode,cycles,runs,total_duration_s,updated_ts) VALUES(?,?,?,?,?,?)",
                       (day,"cooling",0,1,1800,start))
    await conn.commit()
    row, = await db.async_daily_summary(mode="cooling")
    assert row["quality_run"] == 80


async def test_future_run_excluded_from_daily_duration_and_quality(db, historical):
    day, start = historical
    for end, score in [(start+1800, 80), (start+86400, 10)]:
        await db.async_insert_cycle({"start_ts":start+60 if score==80 else start+120,"end_ts":end,"duration_s":end-start-60,
                                     "mode":"cooling","quality_score":score,"quality_version":2})
    await db.async_rollup_day(day)
    row, = rows = await db.async_daily_summary(mode="cooling")
    await db.async_quality_now(rows,{})
    assert row["run_mins"] == [29.0] and row["part_mins"] == [29.0]
    assert row["quality_now"] == 80


async def test_missing_raw_archive_is_not_live_run(db, historical):
    _, start = historical
    yesterday = datetime.fromtimestamp(start-86400, UTC).date().isoformat()
    await db._require().execute("INSERT INTO daily_summary(day,mode,cycles,runs,total_duration_s,updated_ts) VALUES(?,?,?,?,?,?)",
                                (yesterday,"cooling",1,1,1800,start))
    await db._require().commit()
    row, = rows = await db.async_daily_summary(mode="cooling")
    await db.async_quality_now(rows,{})
    assert not row["part_open"]


async def test_raw_only_recorder_day_is_report_source(db, historical):
    day, start = historical
    await db.async_insert_cop_sample({"ts":start+3600,"mode":"heating","cop":2.0,"r1t":30,"r4t":28,
                                     "flow_lmin":15.0,"power_w":1000.0})
    assert await reports.first_source_day(db._require()) == day


async def test_future_archive_excluded_from_current_period(db, historical):
    day, start = historical
    future = datetime.fromtimestamp(start+86400, UTC).date().isoformat()
    conn = db._require()
    await reports.upsert_days(conn, [(day,"all",{"el_kwh":2.0},[],True),(future,"all",{"el_kwh":100.0},[],True)])
    result = await report_builder._period_rows(conn,"month","2026-12",day,day,8)
    assert result[0][5]["el_kwh"] == 2.0


def test_malformed_adaptive_state_recovers():
    assert AdaptiveThresholds.from_dict(["damaged"]).total_samples() == 0


@pytest.mark.parametrize("state", [
    {"modes":["damaged"]},
    {"modes":{"heating":{"dims":["duration_s"],"mu":[0.0],"sd":[0.0],"centroids":[[0.0]],"id_base":0}}},
])
def test_malformed_cluster_state_cannot_abort_assignment(state):
    assert kmeans_v2.assign(state,"heating",{"duration_s":1200.0}) is None
