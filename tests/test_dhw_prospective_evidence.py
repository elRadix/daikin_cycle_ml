"""Prospective next-day evidence stays immutable across refits and restarts."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import sqlite3
import time
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.dhw_forecast_evidence import ForecastEvidence
from custom_components.daikin_cycle_ml.engine import dhw_forecast_evidence as v
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from custom_components.daikin_cycle_ml.storage.dhw_history_journal import OWNER_KEY
from tests.test_574_blueprint_support import _setup
from tests.test_651_dhw_profile import _day

UTC = dt.UTC
DAY = dt.date(2026, 12, 21)
SOURCE = "a" * 64
OTHER = "b" * 64


def stamp(day=DAY, hour=12, zone=UTC):
    return dt.datetime.combine(day, dt.time(hour), zone).timestamp()


def report(day=DAY, forecast=None):
    return dict(date=day.isoformat(), days=12, week=[[], forecast if forecast is not None else [(420, 2., .8)]],
                adaptive=True, reserve_kwh=1.5)


def save(state=None, *, now=None, zone=UTC, source=SOURCE, fitted=None, actual=None):
    return v.update(v.restore(None) if state is None else state, now=stamp(zone=zone) if now is None else now,
                    zone=zone, source=source, report=report() if fitted is None else fitted,
                    observations={} if actual is None else actual)


def test_frozen_forecast_is_not_rewritten_after_restart_or_refit():
    s = save()
    r = s["rows"][0]
    assert r["issued"] == stamp() < r["start"] < r["end"]
    assert r["day"] == (DAY + dt.timedelta(days=1)).isoformat() and r["forecast"] == [[420, 2., .8]]
    restored = v.restore(json.loads(json.dumps(s)))
    assert restored == s
    assert save(restored, now=stamp(hour=18), fitted=report(forecast=[(600, 4., 1.)])) == s
    assert not save(fitted=report(DAY - dt.timedelta(days=1)))["rows"]
    assert not save(source=None)["rows"]
    assert not save(fitted=dict(report(), days=6))["rows"]
    # An empty *ready* forecast is a prediction of no draws, not a missing day.
    assert save(fitted=report(forecast=[]))["rows"][0]["forecast"] == []


def test_score_once_after_maturation_and_keep_missing_distinct():
    s = save()
    r = s["rows"][0]
    due = r["end"] + v.balance.MAX_PERIOD_S
    actual_day = DAY + dt.timedelta(days=1)
    actual = {actual_day: [(430, 3.)]}
    assert save(s, now=due - 1, actual=actual, fitted={}) == s
    mature = save(s, now=due, actual=actual, fitted={})
    assert mature["rows"][0]["score"] == [1, 1, 1, 1.]
    assert mature["rows"][0]["forecast"] == []
    assert save(mature, now=due+3600, actual={actual_day: [(600, 9.)]}, fitted={}) == mature
    assert v.restore(json.loads(json.dumps(mature))) == mature
    summary = v.summarize(mature)
    assert summary["current_epoch"]["mae"] == 1 and summary["current_epoch"]["days"] == 1
    assert "forecast" not in json.dumps(summary) and SOURCE not in json.dumps(summary)
    missing = save(s, now=due, fitted={})
    assert missing["rows"][0]["status"] == "missing"
    assert v.summarize(missing)["missing"] == 1 and v.summarize(missing)["current_epoch"]["mae"] is None
    assert save(missing, now=due+3600, actual=actual, fitted={}) == missing
    # A complete zero-use day is a valid negative, unlike insufficient coverage.
    quiet = save(s, now=due, actual={actual_day: []}, fitted={})
    assert quiet["rows"][0]["score"] == [1, 0, 0, -2.]
    assert save(mature, now=due + (v.KEEP_DAYS + 2)*86400, fitted={})["rows"] == []


def test_source_epoch_changes_invalidate_pending_and_do_not_mix_scores():
    assert v.fingerprint(None, 230., UTC, "a") is None
    assert v.fingerprint("sensor.a", None, UTC, "a") is None
    assert v.fingerprint("sensor.a", float("nan"), UTC, "a") is None
    assert v.fingerprint("sensor.a", 0., UTC, "a") is None
    assert v.fingerprint("sensor.a", 230., UTC, "a") != v.fingerprint("sensor.a", 240., UTC, "a")
    s = save()
    changed = v.observe(s, OTHER)
    restored = v.observe(changed, SOURCE)
    assert restored["generation"] == 3 and restored["rows"][0]["status"] == "source_changed"
    assert save(restored) == restored  # cannot replace an invalidated day
    assert v.summarize(restored)["source_changed"] == 1 and v.summarize(restored)["pending"] == 0
    mature = save(s, now=s["rows"][0]["end"] + v.balance.MAX_PERIOD_S, fitted={},
                  actual={DAY + dt.timedelta(days=1): [(420, 2.)]})
    assert v.summarize(v.observe(mature, OTHER))["current_epoch"]["days"] == 0


@pytest.mark.parametrize(("day", "hours", "count"), [(dt.date(2026,3,28), 23, 0), (dt.date(2026,10,24),25,1)])
def test_dst_horizon_is_civil_day_and_fold_does_not_duplicate(day, hours, count):
    zone = ZoneInfo("Europe/Brussels")
    s = save(now=stamp(day, zone=zone), zone=zone, fitted=report(day, [(150, 2., 1.)]))
    r = s["rows"][0]
    assert r["end"] - r["start"] == hours * 3600 and len(r["forecast"]) == count
    assert save(s, now=stamp(day,hour=23,zone=zone), zone=zone, fitted=report(day)) == s


@pytest.mark.parametrize("modify", [
    lambda x: x.update(version=99), lambda x: x.update(source="bad"), lambda x: x.update(generation=-1),
    lambda x: x.update(rows=[*x["rows"], *x["rows"]]), lambda x: x["rows"][0].update(day="bad"),
    lambda x: x["rows"][0].update(issued=x["rows"][0]["start"]), lambda x: x["rows"][0].update(status="bad"),
    lambda x: x["rows"][0].update(forecast=[[1440, 1., 1.]]), lambda x: x["rows"][0].update(status="scored",score=[0,0,1,1]),
])
def test_corrupt_storage_is_not_evidence(modify):
    s = save()
    modify(s)
    assert v.restore(s) == v.restore(None)


class Store:
    def __init__(self):
        self.saved: Any = None
        self.fail = False
        self.writes = 0

    async def async_get_model_state(self, key):
        # Unbound legacy stores have no historical owner or import marker.
        if key in (OWNER_KEY, ds.BACKFILL_MARKER):
            return None
        assert key == v.KEY
        return self.saved

    async def async_set_model_state(self, key, value):
        assert key == v.KEY
        if self.fail:
            raise sqlite3.OperationalError("unavailable")
        self.saved = json.loads(json.dumps(value))
        self.writes += 1


async def test_persistence_adapter_idempotency_and_retry_after_failed_save():
    db = Store()
    e = ForecastEvidence()
    assert e.summary() == {}
    await e.record(None, SOURCE, stamp(), UTC)
    await e.record(SimpleNamespace(async_get_model_state=db.async_get_model_state), SOURCE, stamp(), UTC)
    assert e.summary() == {}
    await e.record(db, SOURCE, stamp(), UTC, report(), {})
    assert db.writes == 2 and e.summary()["pending"] == 1
    again = ForecastEvidence()
    await again.record(db, SOURCE, stamp(hour=18), UTC, report(forecast=[]), {})
    assert db.writes == 2 and again.summary()["pending"] == 1
    db.fail = True
    await again.record(db, OTHER, stamp(), UTC)
    assert again.summary() == {}
    db.fail = False
    await again.record(db, OTHER, stamp(), UTC)
    assert db.writes == 3 and again.summary()["source_changed"] == 1


async def test_first_failed_write_cannot_be_scored_after_horizon():
    db = Store()
    e = ForecastEvidence()
    db.fail = True
    await e.record(db, SOURCE, stamp(), UTC, report(), {})
    assert db.saved is None and e.state["rows"][0]["status"] == "draft" and e.summary() == {}
    target = DAY + dt.timedelta(days=1)
    due = e.state["rows"][0]["end"] + v.balance.MAX_PERIOD_S
    db.fail = False
    await e.record(db, SOURCE, due, UTC, {}, {target: [(420, 2.)]})
    row = db.saved["rows"][0]
    assert row["status"] == "unpersisted" and row["forecast"] == [] and "score" not in row
    assert e.summary()["unpersisted"] == 1 and e.summary()["current_epoch"]["days"] == 0
    assert v.restore(db.saved) == db.saved


async def test_before_start_failed_write_retry_is_valid_and_source_change_invalidates_draft():
    db = Store()
    e = ForecastEvidence()
    db.fail = True
    await e.record(db, SOURCE, stamp(), UTC, report(), {})
    draft = e.state
    assert v.observe(draft, OTHER)["rows"][0]["status"] == "source_changed"
    db.fail = False
    await e.record(db, SOURCE, stamp(hour=18), UTC)
    assert db.saved["rows"][0]["status"] == "pending" and db.writes == 2
    due = db.saved["rows"][0]["end"] + v.balance.MAX_PERIOD_S
    await e.record(db, SOURCE, due, UTC, {}, {DAY + dt.timedelta(days=1): [(420, 2.)]})
    assert db.saved["rows"][0]["status"] == "scored" and db.writes == 3


async def test_durable_commit_completing_after_start_is_not_prospective():
    next_day = DAY + dt.timedelta(days=1)
    start = stamp(next_day, 0)
    clock = [start - 1]

    class SlowStore(Store):
        async def async_set_model_state(self, key, value):
            await super().async_set_model_state(key, value)
            if self.writes == 1:
                assert self.saved["rows"][0]["status"] == "draft"
                clock[0] = start + 1

    db = SlowStore()
    e = ForecastEvidence(lambda: clock[0])
    await e.record(db, SOURCE, clock[0], UTC, report(), {})
    assert db.writes == 2 and db.saved["rows"][0]["status"] == "unpersisted"


async def test_restart_after_draft_commit_can_retry_only_before_start():
    initial = save()
    initial["rows"][0]["status"] = "draft"
    start = initial["rows"][0]["start"]
    assert v.restore(initial) == initial
    early = Store()
    early.saved = json.loads(json.dumps(initial))
    new = ForecastEvidence()
    await new.record(early, SOURCE, start - 60, UTC)
    assert early.saved["rows"][0]["status"] == "pending"
    late = Store()
    late.saved = json.loads(json.dumps(initial))
    await ForecastEvidence().record(late, SOURCE, start, UTC)
    assert late.saved["rows"][0]["status"] == "unpersisted"


async def test_second_write_failure_keeps_verified_original_confirmation_in_memory():
    class FailPromotion(Store):
        async def async_set_model_state(self, key, value):
            if self.writes == 1 and self.fail:
                raise sqlite3.OperationalError("promotion unavailable")
            await super().async_set_model_state(key, value)

    db = FailPromotion()
    e = ForecastEvidence()
    # First commit succeeds; second commit fails.
    original = db.async_set_model_state

    async def write(key, value):
        await original(key, value)
        db.fail = db.writes == 1

    db.async_set_model_state = write
    await e.record(db, SOURCE, stamp(), UTC, report(), {})
    assert db.saved["rows"][0]["status"] == "draft" and e.summary() == {}
    assert e.state["rows"][0]["status"] == "pending"
    due = e.state["rows"][0]["end"] + v.balance.MAX_PERIOD_S
    db.fail = False
    await e.record(db, SOURCE, due, UTC, {}, {DAY + dt.timedelta(days=1): [(420, 2.)]})
    assert db.saved["rows"][0]["status"] == "scored"


async def test_actual_ha_learning_records_forecast_without_controlling_heat_pump(hass, monkeypatch):
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    tank = c.dhw_tank
    monkeypatch.setattr(tank, "tank_entity", lambda: "sensor.tank_test")
    now = time.time()
    today = dt.datetime.fromtimestamp(now,UTC).date()
    midnight = stamp(today,0)
    samples = [(ts,temp,f|v.learning.tank.OBSERVED) for i in range(35,0,-1)
               for ts,temp,f in _day(midnight-i*86400, [(7.,4.), (19.,3.)])]
    await ds.insert(tank._conn(), samples)
    await tank.async_learn(now)
    saved = await c.db.async_get_model_state(v.KEY)
    assert len(saved["rows"]) == 1 and saved["rows"][0]["day"] == (today+dt.timedelta(days=1)).isoformat()
    assert saved["rows"][0]["issued"] >= now and saved["rows"][0]["status"] == "pending"
    assert saved["rows"][0]["observation_cutoff"] == now
    pair = saved["rows"][0]["pair_forecasts"]
    assert set(pair) == {"incumbent", "candidate"}
    assert pair == {key: [list(row) for row in values] for key, values in tank.learner.replay.next_pair.items()}
    assert pair["incumbent"] == saved["rows"][0]["forecast"]
    assert tank.forecast_evidence.summary()["pending"] == 1
    await tank.async_learn(now)
    assert await c.db.async_get_model_state(v.KEY) == saved
    # Startup with a previously persisted journal but no selected tank.
    tank.forecast_evidence = ForecastEvidence()
    monkeypatch.setattr(tank, "tank_entity", lambda: None)
    from custom_components.daikin_cycle_ml import dhw_usage
    monkeypatch.setattr(dhw_usage, "sample_of", lambda _, *, absent_heaters=frozenset(): None)
    assert not await tank.async_sample(now)
    monkeypatch.setattr(dhw_usage, "sample_of", lambda _, *, absent_heaters=frozenset(): (48., 0))
    monkeypatch.setattr(tank, "_tank_observation", lambda: (None, None, None))
    with pytest.raises(ds.SampleBusy, match="tank learning source not durably bound"):
        await tank.async_sample(now)
    assert not tank._pending_samples
    assert await tank.async_learn(now) == {}
    assert tank.forecast_evidence.summary() == {}
    assert await c.db.async_get_model_state(v.KEY) == saved
    monkeypatch.setattr(tank, "tank_entity", lambda: "sensor.tank_test")
    await tank.async_learn(now)
    assert await c.db.async_get_model_state(v.KEY) == saved


async def test_learning_cutoff_ignores_future_dated_reheat_and_samples(hass, monkeypatch, freezer):
    """Clock rollback / queued telemetry cannot make a future reheat available early."""
    from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
    from custom_components.daikin_cycle_ml.engine import dhw_learning as learning
    from custom_components.daikin_cycle_ml.engine import dhw_tank as tank_engine
    from tests.test_1668_shower_after_reheat import _site

    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    tank = c.dhw_tank
    monkeypatch.setattr(tank, "tank_entity", lambda: "sensor.tank_test")
    now = stamp(DAY, 0)
    freezer.move_to(dt.datetime.fromtimestamp(now, UTC))
    # Full historical days plus a late-day pair and its *later* refill.
    rows = [(ts, temp, f | tank_engine.OBSERVED) for i in range(28, 1, -1)
            for ts, temp, f in _day(now-i*86400, [(7.,4.), (19.,3.)])]
    series, runs = _site(20., 9.)
    offset = now-5*3600-series[0][0]
    series = [(ts+offset, temp, f|tank_engine.OBSERVED) for ts,temp,f in series]
    runs = [{**r, "start_ts": r["start_ts"]+offset, "end_ts": r["end_ts"]+offset} for r in runs]
    rows += [(ts,temp,f|tank_engine.OBSERVED) for ts,temp,f in _day(now-86400, [(7.,4.)], cover=19/24)]
    prefix = rows + [s for s in series if s[0] <= now]
    future = [s for s in series if s[0] > now]
    assert future and runs[-1]["end_ts"] > now
    # Positive control: the historical evaluation of the same trace after
    # the refill is entitled to revise the earlier inferred use.
    inferred = tank_engine.draws(prefix, 230.)
    reconciled = balance.reconcile(tank_engine.draws(prefix + future, 230.), prefix + future, runs, 230., 0.)
    assert any(d.get("reconciled_at", 0) > now and d["onset_ts"] < now for d in reconciled)
    assert sum(d["kwh"] for d in inferred) != sum(d["kwh"] for d in reconciled)
    conn = tank._conn()
    await ds.insert(conn, prefix)
    async def insert_run(run):
        length = run["end_ts"]-run["start_ts"]
        await conn.execute("INSERT INTO cycles (start_ts,end_ts,duration_s,mode,thermal_kw_avg,buh_used) VALUES (?,?,?,'dhw',?,0)",
                           (run["start_ts"],run["end_ts"],length,run["kwh"]*3600/length))
        await conn.commit()
    await insert_run(runs[0])
    observed = []
    real_executor = hass.async_add_executor_job
    async def capture(func, *args):
        result = await real_executor(func, *args)
        # Observe each incumbent forecast input once. The midnight research
        # worker also calls facts internally, but never supplies production labels.
        if func is learning.facts:
            observed.append(result)
        return result
    monkeypatch.setattr(hass, "async_add_executor_job", capture)
    await tank.async_learn(now)
    first = await c.db.async_get_model_state(v.KEY)
    original_report = json.loads(json.dumps(tank.learner.report))
    original_profile = json.loads(json.dumps(tank.profile))
    assert first["rows"][0]["status"] == "pending"
    # Simulate arrival of future-dated telemetry before the clock is corrected.
    await ds.insert(conn, future)
    await insert_run(runs[1])
    # A second future calibration with a different end temperature/loss
    # must also be excluded, not just the first future run.
    extra, extra_runs = _site(40., 4.)
    shift = now+6*3600-extra[0][0]
    await ds.insert(conn, [(ts+shift, temp-2., flags|tank_engine.OBSERVED) for ts,temp,flags in extra])
    for run in extra_runs:
        await insert_run({**run, "start_ts": run["start_ts"]+shift, "end_ts": run["end_ts"]+shift})
    tank.learner = learning.Learner()
    tank.forecast_evidence = ForecastEvidence(time.time)
    await tank.async_learn(now)
    assert len(observed) == 2
    assert observed[0] == observed[1]  # red: a future refill revised yesterday
    assert json.loads(json.dumps(tank.learner.report)) == original_report
    assert json.loads(json.dumps(tank.profile)) == original_profile
    assert await c.db.async_get_model_state(v.KEY) == first
    # Once the observations really are in the past, learning may revise the
    # mature references. The forecast chosen and saved before them stays fixed.
    later = now+12*3600
    freezer.move_to(dt.datetime.fromtimestamp(later, UTC))
    await tank.async_learn(later)
    assert len(observed) == 3
    assert observed[2] != observed[0]
    assert await c.db.async_get_model_state(v.KEY) == first


def test_prospective_retention_stays_bounded_over_repeated_days_and_restart():
    state = v.restore(None)
    for offset in range(v.KEEP_DAYS * 2):
        day = DAY + dt.timedelta(days=offset)
        state = save(state, now=stamp(day), fitted=_paired_report(day), actual={})
        restored = v.restore(json.loads(json.dumps(state)))
        assert restored == state
        assert len(state["rows"]) <= v.KEEP_DAYS + 2
        assert len({r["day"] for r in state["rows"]}) == len(state["rows"])
        assert all(not r["forecast"] and "pair_forecasts" not in r for r in state["rows"] if r["status"] == "missing")
        assert save(restored, now=stamp(day, 18), fitted=report(day, [(600, 4., 1.)]), actual={}) == state


def _paired_report(day=DAY, **extra):
    return {**report(day), "observation_cutoff": stamp(day, 11),
            "adaptive": False, "prospective_pair": {"incumbent": [(420, 2., .8)], "candidate": [(430, 3., .9)]}, **extra}


def test_paired_forecasts_freeze_same_day_and_mature_on_same_reference_only():
    s = save(fitted=_paired_report())
    r = s["rows"][0]
    actual_day = DAY + dt.timedelta(days=1)
    due = r["end"] + v.balance.MAX_PERIOD_S
    assert r["observation_cutoff"] == stamp(hour=11) and r["issued"] == stamp()
    assert r["pair_forecasts"] == {"incumbent": [[420, 2., .8]], "candidate": [[430, 3., .9]]}
    restored = v.restore(json.loads(json.dumps(s)))
    assert save(restored, now=stamp(hour=18), fitted=_paired_report(prospective_pair={"incumbent": [], "candidate": []})) == s
    actual = {actual_day: [(430, 3.)]}
    # The learning pass began before maturity even if its completion crosses it.
    assert save(s, now=due, actual=actual, fitted={"observation_cutoff": due-1, "pair_labels": [str(actual_day)]}) == s
    mature = save(s, now=due, actual=actual, fitted={"observation_cutoff": due, "pair_labels": [str(actual_day)]})
    scored = mature["rows"][0]
    assert "pair_forecasts" not in scored and scored["pair_scores"] == {"incumbent": [1,1,1,1.], "candidate": [1,1,1,0.]}
    paired = v.summarize(mature)["paired"]
    assert paired["days"] == paired["incumbent"]["days"] == paired["candidate"]["days"] == 1
    assert paired["incumbent"]["mae"] == 1 and paired["candidate"]["mae"] == 0
    assert v.restore(json.loads(json.dumps(mature))) == mature
    corrupt = json.loads(json.dumps(mature))
    corrupt["rows"][0]["pair_scores"]["candidate"][1] = 2
    assert v.restore(corrupt) == v.restore(None)
    assert save(mature, now=due+3600, actual={actual_day: [(500, 7.)]}, fitted={}) == mature
    assert v.summarize(v.observe(mature, OTHER))["paired"]["days"] == 0
    assert v.summarize(save(s, now=due, actual=actual, fitted={}))["paired"]["unreconciled"] == 1
    assert v.summarize(save(s, now=due, fitted={}))["paired"]["missing"] == 1
    assert v.summarize(save(save(), now=due, actual=actual, fitted={}))["paired"]["unpaired"] == 1
    assert "pair_forecasts" not in v.observe(s, OTHER)["rows"][0]
    assert "pair_forecasts" not in v.expire_drafts({**s, "rows": [{**r, "status": "draft"}]}, r["start"])["rows"][0]
    assert not save(fitted=_paired_report(observation_cutoff=stamp()+1))["rows"]
    assert not save(fitted=_paired_report(observation_cutoff=-1e30))["rows"]
    assert not save(fitted=_paired_report(observation_cutoff=10**400))["rows"]
    too_many = [(0,1.,1.)] * (v.MAX_PAIR_EVENTS+1)
    assert "pair_forecasts" not in save(fitted=_paired_report(prospective_pair={"incumbent": [], "candidate": too_many}))["rows"][0]


def test_paired_label_eligibility_distinguishes_complete_quiet_and_unreconciled():
    days = {DAY: [(420, 2.)], DAY+dt.timedelta(days=1): [], DAY-dt.timedelta(days=1): [(420, 2.)]}
    old = DAY-dt.timedelta(days=1)
    draws = [{"onset_ts": stamp(DAY,7), "end_ts": stamp(DAY,8), "measured": True, "reconciled_at": stamp(DAY,9)},
             {"onset_ts": stamp(old,7), "end_ts": stamp(old,8), "measured": False}]
    assert v.eligible_labels(days, draws, stamp(DAY,12), UTC) == [str(DAY), str(DAY+dt.timedelta(days=1))]
    draws[0]["reconciled_at"] = stamp(DAY,13)
    assert v.eligible_labels(days, draws, stamp(DAY,12), UTC) == [str(DAY+dt.timedelta(days=1))]


@pytest.mark.parametrize("modify", [
    lambda r: r.update(observation_cutoff=r["issued"]+1),
    lambda r: r.update(pair_forecasts={"incumbent": [], "candidate": [[1440,1.,1.]]}),
    lambda r: r.update(pair_status="scored"),
])
def test_malformed_paired_evidence_is_not_restored(modify):
    s = save(fitted=_paired_report())
    modify(s["rows"][0])
    assert v.restore(s) == v.restore(None)


async def test_paired_draft_failure_after_horizon_is_not_prospective():
    db = Store()
    e = ForecastEvidence()
    db.fail = True
    await e.record(db, SOURCE, stamp(), UTC, _paired_report(), {})
    assert not e.summary()
    r = e.state["rows"][0]
    assert r["status"] == "draft" and "pair_forecasts" in r
    db.fail = False
    await e.record(db, SOURCE, r["start"], UTC, {}, {})
    persisted = db.saved["rows"][0]
    assert persisted["status"] == "unpersisted" and "pair_forecasts" not in persisted
    assert e.summary()["paired"]["days"] == 0


@pytest.mark.parametrize(("day", "length"), [(dt.date(2026,3,28), 0), (dt.date(2026,10,24), 1)])
def test_paired_dst_forecasts_use_same_civil_horizon(day, length):
    zone = ZoneInfo("Europe/Brussels")
    event = [(150, 2., 1.)]
    fitted = _paired_report(day, observation_cutoff=stamp(day,11,zone), week=[[],event], prospective_pair={"incumbent": event,"candidate": event})
    state = save(now=stamp(day,zone=zone), zone=zone, fitted=fitted)
    assert all(len(value) == length for value in state["rows"][0]["pair_forecasts"].values())


@pytest.mark.parametrize("stage", ["bind", "week", "facts", "coverage", "journal", "advice", "research"])
async def test_learning_discards_pair_after_observed_source_round_trip(hass, monkeypatch, stage):
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    tank = c.dhw_tank
    source = "sensor.source_a"
    monkeypatch.setattr(tank, "tank_entity", lambda: source)
    now = time.time()
    today = dt.datetime.fromtimestamp(now,UTC).date()
    midnight = stamp(today,0)
    rows = [(ts,temp,f|v.learning.tank.OBSERVED) for i in range(14,0,-1)
            for ts,temp,f in _day(midnight-i*86400, [(7.,4.), (19.,3.)])]
    await ds.insert(tank._conn(), rows)
    original_observe = tank._observe_forecast_source

    async def switched():
        await original_observe(time.time(), "sensor.source_b")
        await original_observe(time.time(), source)

    if stage == "bind":
        async def change_during_bind(*args, **kwargs):
            result = await original_observe(*args, **kwargs)
            if kwargs.get("establish_training"):
                await switched()
                return False
            return result
        monkeypatch.setattr(tank, "_observe_forecast_source", change_during_bind)
    elif stage == "week":
        original_week = tank.week.async_learn
        async def change_during_week(*args):
            await switched()
            await original_week(*args)
        monkeypatch.setattr(tank.week, "async_learn", change_during_week)
    elif stage in ("facts", "coverage", "research"):
        target = {"facts": v.learning.facts, "coverage": v.learning.coverage_diagnostics,
                  "research": v.learning.window_shadow}[stage]
        original_executor = hass.async_add_executor_job
        async def change_during_facts(func, *args):
            result = await original_executor(func, *args)
            if func is target:
                await switched()
            return result
        monkeypatch.setattr(hass, "async_add_executor_job", change_during_facts)
    elif stage == "journal":
        async def change_during_journal(*args, **kwargs):
            if len(args) > 2:
                await switched()
            return await original_observe(*args, **kwargs)
        monkeypatch.setattr(tank, "_observe_forecast_source", change_during_journal)
    else:
        original_advise = tank.async_advise
        async def change_during_advice(*args):
            result = await original_advise(*args)
            await switched()
            return result
        monkeypatch.setattr(tank, "async_advise", change_during_advice)

    await tank.async_learn(now)
    # A true probe transition during learning must withhold both the
    # prospective journal and any old-source publishable learning.
    assert not tank.learner.report
    assert not tank.profile
    assert not tank.advice
    saved = await c.db.async_get_model_state(v.KEY)
    assert not any(row["status"] in ("pending", "scored") for row in saved["rows"])


async def test_auto_source_switch_during_learning_keeps_the_pattern_but_issues_no_forecast(hass, monkeypatch):
    """The same probe through another route: the weeks stay, tomorrow's forecast waits for a stable route."""
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    tank = c.dhw_tank
    monkeypatch.setattr(tank, "tank_entity", lambda: "sensor.tank_test")
    monkeypatch.setattr(c, "_source_resolution", {"mode": "auto", "chosen": "individual"})
    now = time.time()
    midnight = stamp(dt.datetime.fromtimestamp(now,UTC).date(),0)
    await ds.insert(tank._conn(), [(ts,temp,f|v.learning.tank.OBSERVED) for i in range(35,0,-1)
                                   for ts,temp,f in _day(midnight-i*86400, [(7.,4.), (19.,3.)])])
    original_executor = hass.async_add_executor_job

    async def switch_during_facts(func, *args):
        result = await original_executor(func, *args)
        if func is v.learning.facts:
            c._source_resolution = {"mode": "auto", "chosen": "monolithic"}
        return result

    monkeypatch.setattr(hass, "async_add_executor_job", switch_during_facts)
    await tank.async_learn(now)
    saved = await c.db.async_get_model_state(v.KEY)
    assert tank.profile["days"] and tank.learner.report
    assert saved["rows"] == [] and "source_since" not in saved
    await tank.async_learn(now)
    assert len((await c.db.async_get_model_state(v.KEY))["rows"]) == 1


@pytest.mark.parametrize("day", [dt.date(2026,3,28), dt.date(2026,10,24), DAY])
def test_pair_issuance_cannot_move_a_forecast_into_next_day_after_slow_learning(day):
    zone = ZoneInfo("Europe/Brussels")
    cutoff = stamp(day,23,zone)
    completion = stamp(day+dt.timedelta(days=1),0,zone)
    late = _paired_report(day, observation_cutoff=cutoff)
    assert not save(now=completion, zone=zone, fitted=late)["rows"]
    # Even a corrupted report-date cannot relabel a pre-midnight prefix.
    assert not save(now=completion, zone=zone, fitted={**late,"date": str(day+dt.timedelta(days=1))})["rows"]


def test_bad_or_inconsistent_private_pair_is_not_claimed():
    for candidate in (None, [[0, "bad", 1]], [[0, 1, None]], [[False, 1, 1]], [[0, 10**400, 1]]):
        fitted = _paired_report(prospective_pair={"incumbent": [(420,2.,.8)],"candidate": candidate})
        assert "pair_forecasts" not in save(fitted=fitted)["rows"][0]
    inconsistent = _paired_report(week=[[],[(480,2.,.8)]])
    assert "pair_forecasts" not in save(fitted=inconsistent)["rows"][0]


async def test_queued_report_cannot_roll_back_newer_source_epoch():
    import asyncio

    db = Store()
    e = ForecastEvidence()
    await e.record(db, SOURCE, stamp(), UTC)
    binding = (SOURCE, e.state["generation"])
    async with e.lock:
        changed = asyncio.create_task(e.record(db, OTHER, stamp(), UTC))
        await asyncio.sleep(0)
        stale = asyncio.create_task(e.record(db, SOURCE, stamp(), UTC, _paired_report(), {}, expected_binding=binding))
        await asyncio.sleep(0)
    await asyncio.gather(changed, stale)
    assert db.saved["source"] == OTHER and db.saved["generation"] == binding[1]+1
    assert db.saved["rows"] == [] and e.summary()["paired"]["days"] == 0


def test_frozen_shadow_is_ordered_not_selected_runtime_predictor():
    from custom_components.daikin_cycle_ml.engine import dhw_learning as learning
    from tests.test_dhw_ordered_forecast import train

    history = train("mixed")
    learner = learning.Learner()
    r = learner.update(history, DAY, UTC, 230.)
    expected = learning.civil_forecast(learning.adaptive(DAY+learning.ONE, learner.replay.prior, ordered_matching=True)[0], DAY+learning.ONE, UTC)
    assert learner.replay.next_pair == {"incumbent": r["week"][1], "candidate": expected}
    # The consecutive-use fixture exercises different candidate predictions.
    assert learner.replay.next_pair["incumbent"] != learner.replay.next_pair["candidate"]


@pytest.mark.parametrize("dense", ["one_day", "many_days"])
def test_bound_extra_ordered_shadow_without_truncating_live_history(dense):
    from custom_components.daikin_cycle_ml.engine import dhw_learning as learning
    from tests.test_dhw_ordered_forecast import train

    history = train("fixed")
    if dense == "one_day":
        history[DAY-learning.ONE] = [(i*20, .1) for i in range(learning.SHADOW_MAX_DAY_EVENTS+1)]
    else:
        history = {d: [(i*20, .1) for i in range(20)] for d in history}
    replay = learning.Replay()
    r = learning.learn(history, DAY, replay)
    assert r["days"] >= 7 and len(r["week"]) == 7
    assert replay.next_pair is None


@pytest.mark.parametrize("route", ["espaltherma_v1", "espaltherma_v2", "p1p2", "onecta"])
async def test_startup_unresolved_holds_journal_until_route_is_verified(route):
    source = v.fingerprint("sensor.tank", 230., UTC, route)
    probe = v.probe_id("sensor.tank")
    db = Store()
    initial = ForecastEvidence()
    assert await initial.record(db, source, stamp(), UTC, report(), {}, probe=probe)
    assert await initial.record(db, source, stamp(), UTC, establish_training=True, probe=probe)
    saved = json.loads(json.dumps(db.saved))
    writes = db.writes
    restarted = ForecastEvidence()
    for hour in (13, 14):
        assert not await restarted.record(db, None, stamp(hour=hour), UTC)
        assert restarted.startup_unresolved and restarted.summary() == {}
        assert db.saved == saved and db.writes == writes
    assert await restarted.record(db, source, stamp(hour=15), UTC, probe=probe)
    assert not restarted.startup_unresolved and restarted.summary()["pending"] == 1
    assert db.saved == saved and db.writes == writes
    # A real loss during runtime is not a startup gap.
    assert await restarted.record(db, None, stamp(hour=16), UTC)
    assert await restarted.record(db, source, stamp(hour=17), UTC, probe=probe)
    assert db.saved["generation"] == saved["generation"] + 2
    assert db.saved["rows"][0]["status"] == "source_changed"


async def test_startup_unresolved_then_replacement_and_stale_report():
    db = Store()
    db.saved = save()
    restarted = ForecastEvidence()
    assert not await restarted.record(db, None, stamp(hour=13), UTC)
    assert not await restarted.record(db, OTHER, stamp(hour=14), UTC,
                                      expected_binding=(SOURCE, db.saved["generation"]))
    assert restarted.startup_unresolved and restarted.summary() == {}
    assert await restarted.record(db, OTHER, stamp(hour=15), UTC)
    assert db.saved["rows"][0]["status"] == "source_changed"
    assert db.saved["generation"] == 2


async def test_startup_unresolved_draft_cannot_be_promoted_after_horizon():
    db = Store()
    db.saved = save()
    db.saved["rows"][0]["status"] = "draft"
    start = db.saved["rows"][0]["start"]
    restarted = ForecastEvidence()
    assert not await restarted.record(db, None, start - 60, UTC)
    assert await restarted.record(db, SOURCE, start + 60, UTC)
    assert db.saved["rows"][0]["status"] == "unpersisted"


@pytest.mark.parametrize("unresolved_first", [False, True])
async def test_restart_same_route_with_changed_training_probe_invalidates(unresolved_first):
    db = Store()
    first = ForecastEvidence()
    assert await first.record(db, SOURCE, stamp(), UTC, report(), {}, probe=SOURCE)
    assert await first.record(db, SOURCE, stamp(), UTC, establish_training=True, probe=SOURCE)
    initial = json.loads(json.dumps(db.saved))
    restarted = ForecastEvidence()
    if unresolved_first:
        assert not await restarted.record(db, None, stamp(hour=13), UTC)
    assert await restarted.record(db, SOURCE, stamp(hour=14), UTC, probe=OTHER)
    assert db.saved["rows"][0]["status"] == "source_changed"
    assert db.saved["generation"] == initial["generation"] + 2
    assert db.saved["training_source"] == OTHER
    assert db.saved["source_since"] == stamp(hour=14)

@pytest.mark.parametrize("worker", ["window_shadow", "midnight_shadow"])
async def test_optional_shadow_failure_keeps_incumbent_and_durable_pair(hass, monkeypatch, worker):
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    tank = c.dhw_tank
    monkeypatch.setattr(tank, "tank_entity", lambda: "sensor.tank_test")
    now = time.time()
    midnight = stamp(dt.datetime.fromtimestamp(now, UTC).date(), 0)
    await ds.insert(tank._conn(), [(ts, temp, f | v.learning.tank.OBSERVED) for i in range(35, 0, -1)
                                   for ts, temp, f in _day(midnight - i * 86400, [(7., 4.), (19., 3.)])])
    await tank.async_learn(now)
    before = json.loads(json.dumps(tank.learner.report))
    pair = json.loads(json.dumps(tank.learner.replay.next_pair))
    durable = await c.db.async_get_model_state(v.KEY)
    original_executor = hass.async_add_executor_job

    async def fail_research(func, *args):
        if func is getattr(v.learning, worker):
            raise RuntimeError("injected optional diagnostic failure")
        return await original_executor(func, *args)

    monkeypatch.setattr(hass, "async_add_executor_job", fail_research)
    await tank.async_learn(now)
    research = tank.profile["research_shadow"]
    assert research["mode"] == "comparison_only"
    if worker == "window_shadow":
        assert research["status"] == "unavailable"
        assert research["midnight"]["outcomes_comparable_to_incumbent"] is False
    else:
        assert research["status"] == "evaluated"
        assert research["midnight"] == {"mode": "comparison_only", "status": "unavailable"}
    assert json.loads(json.dumps(tank.learner.report)) == before
    assert json.loads(json.dumps(tank.learner.replay.next_pair)) == pair
    assert await c.db.async_get_model_state(v.KEY) == durable

@pytest.mark.parametrize("change", ["source_since", "route", "epoch"])
@pytest.mark.parametrize("worker", ["window_shadow", "midnight_shadow"])
async def test_shadow_only_snapshot_fence(hass, monkeypatch, change, worker):
    """Late research cannot overwrite a new probe or route's diagnostics."""
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    tank = c.dhw_tank
    monkeypatch.setattr(tank, "tank_entity", lambda: "sensor.tank_test")
    monkeypatch.setattr(c, "_source_resolution", {"mode": "auto", "chosen": "individual"})
    now = time.time()
    midnight = stamp(dt.datetime.fromtimestamp(now, UTC).date(), 0)
    await ds.insert(tank._conn(), [(ts, temp, f | v.learning.tank.OBSERVED) for i in range(14, 0, -1)
                                   for ts, temp, f in _day(midnight - i * 86400, [(7., 4.), (19., 3.)])])
    original_executor = hass.async_add_executor_job

    async def change_during_research(func, *args):
        result = await original_executor(func, *args)
        if func is getattr(v.learning, worker):
            if change == "source_since":
                # Journal state may advance before the separate profile fence.
                tank.forecast_evidence.state["source_since"] = time.time()
            elif change == "route":
                c._source_resolution = {"mode": "auto", "chosen": "monolithic"}
            else:
                tank.forecast_evidence.state["generation"] += 1
        return result

    monkeypatch.setattr(hass, "async_add_executor_job", change_during_research)
    result = await tank.async_learn(now)
    assert "research_shadow" not in result
    if change == "source_since":
        assert not result and not tank.learner.report and not tank.advice
    else:
        assert result["days"] and tank.learner.report


@pytest.mark.parametrize("change", ["route", "epoch"])
async def test_shadow_original_cutoff_fence(hass, monkeypatch, change):
    """A pre-worker route/epoch transition must not relabel old data."""
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    tank = c.dhw_tank
    monkeypatch.setattr(tank, "tank_entity", lambda: "sensor.tank_test")
    monkeypatch.setattr(c, "_source_resolution", {"mode": "auto", "chosen": "individual"})
    now = time.time()
    midnight = stamp(dt.datetime.fromtimestamp(now, UTC).date(), 0)
    await ds.insert(tank._conn(), [(ts, temp, f | v.learning.tank.OBSERVED) for i in range(14, 0, -1)
                                   for ts, temp, f in _day(midnight - i * 86400, [(7., 4.), (19., 3.)])])
    original_advice = tank.async_advise
    original_executor = hass.async_add_executor_job

    async def change_before_research(*args):
        advice = await original_advice(*args)
        if change == "route":
            c._source_resolution = {"mode": "auto", "chosen": "monolithic"}
        else:
            tank.forecast_evidence.state["generation"] += 1
        return advice

    async def guard_research(func, *args):
        assert func is not v.learning.window_shadow
        return await original_executor(func, *args)

    monkeypatch.setattr(tank, "async_advise", change_before_research)
    monkeypatch.setattr(hass, "async_add_executor_job", guard_research)
    result = await tank.async_learn(now)
    assert "research_shadow" not in result
    assert result["days"] and tank.learner.report


async def test_midnight_worker_cancellation_propagates(hass, monkeypatch):
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    tank = c.dhw_tank
    monkeypatch.setattr(tank, "tank_entity", lambda: "sensor.tank_test")
    now = time.time()
    midnight = stamp(dt.datetime.fromtimestamp(now, UTC).date(), 0)
    await ds.insert(tank._conn(), [(ts, temp, f | v.learning.tank.OBSERVED) for i in range(14, 0, -1)
                                   for ts, temp, f in _day(midnight - i * 86400, [(7., 4.), (19., 3.)])])
    original_executor = hass.async_add_executor_job

    async def cancel_midnight(func, *args):
        if func is v.learning.midnight_shadow:
            raise asyncio.CancelledError
        return await original_executor(func, *args)

    monkeypatch.setattr(hass, "async_add_executor_job", cancel_midnight)
    with pytest.raises(asyncio.CancelledError):
        await tank.async_learn(now)
    assert "research_shadow" not in tank.profile
    assert tank.learner.report
