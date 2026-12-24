"""Offline beta tank isolation, recorder retry and thermal advice regressions."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import dhw_advice as adv, dhw_tank as tank
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from tests.test_508_period_reports_coordinator import _mk_db

T = dt.datetime(2026, 12, 9, tzinfo=dt.UTC).timestamp()


def test_gap_cannot_learn_coverage_and_midnight_uses_draw_onset():
    samples = du.resample([(T, 50.0), (T + 2 * 86400, 45.0)], [], T, T + 3 * 86400)
    assert len(samples) == 60 and tank.draws(samples, 180) == []
    samples = du.resample([(T, 50.0), (T+60, None), (T+180, 45.0)], [], T, T+240)
    assert [row[0] for row in samples] == [T, T+180]
    samples = [(T + i*60, 50.0 if i < 0 else 45.0, 0) for i in range(-10,30)]
    current = tank.usage(samples, 180, T, week_start=T-86400)
    assert current["draws_today"] == current["draws_week"] == 1


async def test_backfill_retries_without_overwriting_native_samples(hass, monkeypatch, tmp_path):
    db = await _mk_db(tmp_path)
    try:
        usage = du.DhwUsage(hass, SimpleNamespace(db=db))
        conn = db._require()
        await ds.migrate_v36(conn)
        observed = AsyncMock(side_effect=[[], [(T, 50.0), (T+60, 49.0)]])
        monkeypatch.setattr(du, "_recorder_points", observed)
        monkeypatch.setattr(du, "history_entity", lambda *_: ("sensor.r5t", False))
        now = T + 240
        assert not await usage._maybe_backfill(now)
        await ds.insert(conn, [(T+60, 45.0, tank.HEATING)])
        after_restart = du.DhwUsage(hass, usage.coordinator)
        assert not await after_restart._maybe_backfill(now + 60)
        assert observed.await_count == 1
        assert await after_restart._maybe_backfill(now + du.BACKFILL_RETRY_S)
        assert (T+60, 45.0, tank.HEATING) in await ds.fetch(conn, T)
        assert not await after_restart._maybe_backfill(now + 2*du.BACKFILL_RETRY_S)
        assert observed.await_count == 2
    finally:
        await db.async_close()


async def test_onecta_and_recorder_are_bound_to_entry(hass, monkeypatch):
    entries = {}
    for unit, c in (("b", 56), ("a", 44)):
        sid = f"sensor.mono_{unit}"
        hid = f"water_heater.tank_{unit}"
        tid = f"sensor.r5t_{unit}"
        for eid in (sid, hid, tid):
            entries[eid] = SimpleNamespace(entity_id=eid, device_id=unit,
                                           platform=du.ONECTA, domain=eid.split(".")[0])
        hass.states.async_set(tid, "48")
        hass.states.async_set(hid, "auto", {"temperature": c})
    read = AsyncMock(return_value={})
    fake = SimpleNamespace(states=hass.states, config_entries=hass.config_entries,
                           services=SimpleNamespace(has_service=lambda *_: True, async_call=read))
    original_registry = er.async_get
    registry = SimpleNamespace(entities=entries, async_get=entries.get)
    monkeypatch.setattr(er, "async_get", lambda h: registry if h is fake else original_registry(h))
    for unit, c in (("a", 44), ("b", 56)):
        coord = SimpleNamespace(source_entity=f"sensor.mono_{unit}")
        usage = du.DhwUsage(fake, coord)
        assert du.history_entity(fake, coord) == (f"sensor.r5t_{unit}", False)
        assert usage.setpoint() == (c, "onecta")
        assert await usage._read_onecta() is None
        assert read.await_args.args[2] == {"entity_id": f"water_heater.tank_{unit}"}
    assert du.history_entity(fake, SimpleNamespace()) is None
    assert await du.DhwUsage(fake, SimpleNamespace())._read_onecta() is None
    hass.states.async_set("water_heater.tank_b", "unavailable", {"temperature": 56})
    assert usage.setpoint() == (None, None)
    assert await usage._read_onecta() is None
    assert read.await_count == 2


@pytest.mark.parametrize("shape", ["schedule", "schedules"])
async def test_read_only_accepts_the_bound_onecta_schedule(hass, monkeypatch, shape):
    ent = "water_heater.bound"
    foreign = "water_heater.foreign"
    body = {shape: {"heating": {"bound_schedule": {}}}}
    other = {shape: {"heating": {"foreign_schedule": {}}}}
    read = AsyncMock(side_effect=[{foreign: other}, {foreign: other, ent: body}])
    fake = SimpleNamespace(states=hass.states,
                           services=SimpleNamespace(has_service=lambda *_: True, async_call=read))
    usage = du.DhwUsage(fake, SimpleNamespace())
    hass.states.async_set(ent, "auto")
    monkeypatch.setattr(usage, "_onecta_entity", lambda: ent)
    assert await usage._read_onecta() is None
    raw = await usage._read_onecta()
    assert raw == {ent: body}
    if shape == "schedules":
        assert du.dmove.entity_schedules(raw) == (ent, body[shape])


@pytest.mark.parametrize(("reheats", "cap", "needed", "reason"), [
    ({"daily":[21600]}, 70.0, 63.0, None),
    ({"daily":[21600, 36000]}, 70.0, 52.0, "setpoint_ok"),
    ({"daily":[21600]}, 51.2, 63.0, "insufficient_capacity"),
])
def test_advice_counts_consecutive_draws_and_never_uses_cap_as_requirement(reheats, cap, needed, reason):
    prof = {"ready":True, "weekdays":{"monday":{"slots":[
        {"slot":s,"time":time,"p":1,"kwh_draw":2} for s,time in [(16,"08:00"),(22,"11:00")]
    ]}}}
    out = adv.advise(prof, litres=180, setpoint_c=52, loss={"hp_max_tank_c":cap},
                     reheats=reheats, last_reheat_s=None, cop=None, cop_per_k=.01, price=None)
    assert (out["needed_c"], out["reason"]) == (needed, reason)
    if reason == "insufficient_capacity":
        assert out["advice"] is None and "covers" not in adv.text(out, "en")


def test_advice_finds_real_previous_weekday_reheat():
    prof = {"ready":True,"weekdays":{"monday":{"slots":[{"slot":16,"time":"08:00","p":1,"kwh_draw":2}]}}}
    out = adv.advise(prof, litres=180, setpoint_c=55, loss={"standing_loss_k_per_h":.3},
                     reheats={"monday":[72000],"sunday":[21600]}, last_reheat_s=None,
                     cop=None, cop_per_k=.01, price=None)
    assert out["days"][0]["events"][0]["hours"] == 26


def test_tank_history_prefers_unique_prefix_without_borrowing_foreign_device(hass, monkeypatch):
    source, preferred, duplicate, foreign = (
        "sensor.pump", "sensor.unit_a_r5t", "sensor.unit_a_dhw_tank_temp", "sensor.unit_b_r5t")
    devices = {source: "a", preferred: "a", duplicate: "a", foreign: "b"}
    registry = SimpleNamespace(async_get=lambda eid: SimpleNamespace(device_id=devices[eid]) if eid in devices else None)
    coord = SimpleNamespace(source_entity=source, individual_prefix="unit_a_")
    config_entries = SimpleNamespace(async_entries=lambda _: [])
    fake = SimpleNamespace(states=hass.states, config_entries=config_entries)
    original_registry = er.async_get
    monkeypatch.setattr(er, "async_get", lambda h: registry if h is fake else original_registry(h))
    hass.states.async_set(foreign, "63")
    assert du.history_entity(fake, coord) is None
    assert du._bound_entity(fake, coord, [foreign], allow_separate_device=True) == foreign
    hass.states.async_set(preferred, "49")
    assert du.history_entity(fake, coord) == (preferred, False)
    hass.states.async_set(duplicate, "49")
    assert du.history_entity(fake, coord) is None


async def test_backfill_waits_for_a_grid_sample_then_refreshes_model(hass, monkeypatch, tmp_path):
    db = await _mk_db(tmp_path)
    try:
        coord = SimpleNamespace(db=db, entry=MockConfigEntry(domain=du.DOMAIN))
        usage = du.DhwUsage(hass, coord)
        conn = db._require()
        await ds.migrate_v36(conn)
        observed = AsyncMock(return_value=[(T + 10, 48.0)])
        monkeypatch.setattr(du, "_recorder_points", observed)
        monkeypatch.setattr(du, "history_entity", lambda *_: ("sensor.r5t", False))
        assert not await usage._maybe_backfill(T + 30)
        assert usage.backfill["reason"] == "no_history"
        assert await ds.fetch(conn, T) == []
        now = T + 30 + du.BACKFILL_RETRY_S
        usage.schedule_ts = now
        monkeypatch.setattr(usage.sources, "async_update", AsyncMock())
        monkeypatch.setattr(du.time, "time", lambda: now)
        await usage._on_interval()
        assert usage.cache[0] == (T + 60, 48.0, 0)
        assert coord.dhw_usage["profile"] == usage.profile
        assert usage.profile_ts == now
        assert observed.await_count == 2
    finally:
        await db.async_close()
