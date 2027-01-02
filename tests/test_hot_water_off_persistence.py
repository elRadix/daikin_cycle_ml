"""Regression: the off latch tracks the exact committed value across concurrent HA observations."""
import asyncio
import datetime as dt
from types import SimpleNamespace
import pytest
from homeassistant.helpers import entity_registry as er
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage, OFF_KEY
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_v2_restart_open_cycle_e2e import _mk_db
from tests.test_1735_small_uses import DAY

@pytest.mark.parametrize("final_off", [False, True])
async def test_committed_latch_reconciles_change_before_save_returns(hass, freezer, monkeypatch, tmp_path, final_off):
    """Independent disk-backed witness: actual SQLite commit, then an HA state event before the await returns."""
    now = DAY[-1][0]
    freezer.move_to(dt.datetime.fromtimestamp(now, dt.UTC))
    heater = er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "review_disk_latch").entity_id
    monkeypatch.setattr(DhwUsage, "_onecta_entity", lambda self: heater)
    db = await _mk_db(tmp_path)
    entered, finish = asyncio.Event(), asyncio.Event()
    real_save = db.async_set_model_state
    delayed = False
    async def write(key,value):
        await real_save(key,value)  # real model_state SQL, commit, writer admission
        if delayed and key == OFF_KEY:
            entered.set()
            await finish.wait()
    monkeypatch.setattr(db,"async_set_model_state",write)
    def create(store):
        return DhwUsage(hass, SimpleNamespace(entry=None, source_entity="sensor.tank", data=None, options={}, dhw_schedule={}, db=store))
    tracker = create(db)
    try:
        hass.states.async_set(heater, "off" if final_off else "heat_pump")
        await tracker.keep_off(now)
        initial = heater if final_off else None
        assert (await db.async_get_model_state(OFF_KEY) or {}).get("entity") == initial
        hass.states.async_set(heater, "heat_pump" if final_off else "off")
        delayed = True
        task = asyncio.create_task(tracker.keep_off(now))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            opposite = None if final_off else heater
            assert (await db.async_get_model_state(OFF_KEY))["entity"] == opposite
            hass.states.async_set(heater, "off" if final_off else "heat_pump")
            assert tracker.water_off(now) is final_off
        finally:
            finish.set()
            await task
        delayed = False
        # The first completed call must already catch up; no extra tick before
        # the simulated restart following this actual durable save.
        persisted = (await db.async_get_model_state(OFF_KEY))["entity"]
    finally:
        await db.async_close()
    # Actual new connection to same disk-backed DB and fresh DhwUsage instance.
    reopened = CycleDB(str(tmp_path / "cycle.db"))
    await reopened.async_open()
    try:
        hass.states.async_set(heater, "unavailable")
        restarted = create(reopened)
        await restarted.load_off()
        actual = restarted.water_off(now)
        assert (persisted, actual) == (heater if final_off else None, True if final_off else None)
    finally:
        await reopened.async_close()


@pytest.mark.parametrize("cancel_first", [False, True])
async def test_overlapping_latch_save_or_cancel_reconciles(hass, freezer, monkeypatch, tmp_path, cancel_first):
    now = DAY[-1][0]
    freezer.move_to(dt.datetime.fromtimestamp(now, dt.UTC))
    heater = er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "review_overlap").entity_id
    monkeypatch.setattr(DhwUsage, "_onecta_entity", lambda self: heater)
    db = await _mk_db(tmp_path)
    entered, finish = asyncio.Event(), asyncio.Event()
    real_save = db.async_set_model_state
    calls=[]
    async def write(key,value):
        await real_save(key,value)
        calls.append(dict(value))
        if len(calls)==1:
            entered.set()
            await finish.wait()
    monkeypatch.setattr(db,"async_set_model_state",write)
    tracker = DhwUsage(hass, SimpleNamespace(entry=None, source_entity="sensor.tank", data=None, options={}, dhw_schedule={}, db=db))
    task = second = None
    try:
        hass.states.async_set(heater, "heat_pump")
        await tracker.keep_off(now)
        assert not calls
        hass.states.async_set(heater, "off")
        task = asyncio.create_task(tracker.keep_off(now))
        await asyncio.wait_for(entered.wait(), 5)
        assert (await db.async_get_model_state(OFF_KEY))["entity"] == heater
        hass.states.async_set(heater, "heat_pump")
        assert tracker.water_off(now) is False
        if cancel_first:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            await tracker.keep_off(now)
        else:
            second = asyncio.create_task(tracker.keep_off(now))
            await asyncio.sleep(0)
            finish.set()
            await task
            await second
        assert calls == [{"entity": heater}, {"entity": None}]
        assert (await db.async_get_model_state(OFF_KEY))["entity"] is None
    finally:
        finish.set()
        for pending in (task,second):
            if pending is not None and not pending.done():
                pending.cancel()
                await asyncio.gather(pending,return_exceptions=True)
        await db.async_close()


async def test_off_latch_coalesces_only_one_new_value_per_tick(hass, freezer, monkeypatch, tmp_path):
    now = DAY[-1][0]
    freezer.move_to(dt.datetime.fromtimestamp(now, dt.UTC))
    heater = er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "review_churn").entity_id
    monkeypatch.setattr(DhwUsage, "_onecta_entity", lambda self: heater)
    db = await _mk_db(tmp_path)
    tracker = DhwUsage(hass, SimpleNamespace(entry=None, source_entity="sensor.tank", data=None, options={}, dhw_schedule={}, db=db))
    real_save = db.async_set_model_state
    calls=[]
    async def write(key,value):
        await real_save(key,value)
        calls.append(dict(value))
        if len(calls) <= 2:
            hass.states.async_set(heater, "heat_pump" if len(calls)==1 else "off")
            assert tracker.water_off(now) is (len(calls)==2)
    monkeypatch.setattr(db,"async_set_model_state",write)
    try:
        hass.states.async_set(heater, "heat_pump")
        await tracker.keep_off(now)
        hass.states.async_set(heater, "off")
        await tracker.keep_off(now)
        # One catch-up is enough for the usual single transition. Repeated
        # churn does not create an unbounded write loop in the interval task.
        assert calls == [{"entity": heater}, {"entity": None}]
        assert (await db.async_get_model_state(OFF_KEY))["entity"] is None
        await tracker.keep_off(now)
        assert calls == [{"entity": heater}, {"entity": None}, {"entity": heater}]
        assert (await db.async_get_model_state(OFF_KEY))["entity"] == heater
    finally:
        await db.async_close()
