"""Prospective next-day evidence stays immutable across refits and restarts."""

from __future__ import annotations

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
    assert tank.forecast_evidence.summary()["pending"] == 1
    await tank.async_learn(now)
    assert await c.db.async_get_model_state(v.KEY) == saved
