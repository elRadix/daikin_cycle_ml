"""Cross-layer qualification of persisted heater proof, Off latch and final dispatch."""
from types import SimpleNamespace as NS

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import dhw_follow as df
from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1, ATTR_BUH_STEP2
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage, OFF_KEY, sample_of
from custom_components.daikin_cycle_ml.engine import dhw_tank as dtank
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_1614_tank_target import heat_pump  # noqa: F401
from tests.test_1957_follow_advice import DAY, RUN, tank  # noqa: F401
from tests.test_v2_restart_open_cycle_e2e import _mk_db

OFF = {ATTR_BUH_STEP1: "OFF", ATTR_BUH_STEP2: "OFF", "BSH": "OFF"}


@pytest.mark.parametrize(("scenario", "learned", "expected"), [
    ("unknown_high", 57.0, 53.0),
    ("verified_lower", 53.0, 53.0),
    ("unknown_only_downward", 46.0, 46.0),
    ("off_after_pending", 53.0, None),
])
async def test_real_history_and_latch_at_final_send(tank, tmp_path, monkeypatch, scenario, learned, expected):  # noqa: F811
    db = await _mk_db(tmp_path)
    await ds.migrate_v36(db._require())
    rows = []

    async def report(ts, temp, heating, evidence):
        snap = NS(state="running" if heating else "idle", mode="dhw",
                  attrs={"DHW tank temp. (R5T)": temp, **evidence})
        sample = sample_of(snap)
        assert sample is not None
        row = (float(ts), sample[0], sample[1] | dtank.OBSERVED)
        await ds.insert_live(db.path, row, lambda restored: None, [])
        rows.append(row)

    try:
        if scenario != "unknown_only_downward":
            await report(60, 50.0, True, OFF)
            await report(120, 53.0, True, OFF)
            await report(180, 53.0, False, OFF)
        await report(600, 50.0, True, {})
        await report(660, 58.0, True, {})
        await report(720, 58.0, False, {})
        assert await ds.fetch(db._require(), 0) == rows
    finally:
        await db.async_close()

    db = CycleDB(str(tmp_path / "cycle.db"))
    await db.async_open()
    f = tank.follow
    c = tank.coordinator
    c.db = db
    now = RUN - 600
    stored = await ds.fetch(db._require(), 0)
    assert stored == rows
    history = dtank.usage(stored, 230.0, 0, week_start=0)
    assert history["hp_max_tank_c"] == 58.0
    assert history["hp_max_proven_tank_c"] == (None if scenario == "unknown_only_downward" else 53.0)
    c.dhw_usage.update(history)
    c.control = NS(native=NS(status={"requested_modes": {"solar_boost": "off"},
                                    "function_modes": {"solar_boost": "off"}}))
    c.data = NS(attrs={"BSH": 0})
    tank.found.update(target_c=51.0, by="set")
    tank.live(now)
    tank.hold(51.0, ceiling=61.0)
    heater = er.async_get(tank.hass).async_get_or_create("water_heater", "daikin_onecta", "p1_integrated_latch").entity_id
    monkeypatch.setattr(DhwUsage, "_onecta_entity", lambda self: heater)

    def usage(store):
        return DhwUsage(tank.hass, NS(entry=None, source_entity="sensor.tank", data=None,
                                      options={}, dhw_schedule={}, db=store))

    tracker = usage(db)
    tank.hass.states.async_set(heater, "heat_pump")
    await tracker.keep_off(now)
    assert tracker.water_off(now) is False
    tank.water_off = tracker.water_off
    commit = db.async_set_model_state
    pending_goals = []

    async def save_then_off(key, state):
        await commit(key, state)
        pending = state.get("pending") if key == df.KEY and isinstance(state, dict) else None
        if isinstance(pending, dict) and pending.get("sent") is False:
            assert (await db.async_get_model_state(key))["pending"] == pending
            pending_goals.append(pending["goal"])
            if scenario == "off_after_pending":
                tank.hass.states.async_set(heater, "off")
                await tracker.keep_off(now)
                assert tracker.water_off(now) is True
                assert (await db.async_get_model_state(OFF_KEY))["entity"] == heater

    try:
        await f.async_load()
        assert await f.turn(True, tank.found)
        f.days.clear()
        f.learn([{"reheat_ts": RUN, "target_c": learned}, {"reheat_ts": RUN + DAY, "target_c": 46.0}], RUN - DAY)
        monkeypatch.setattr(db, "async_set_model_state", save_then_off)
        calls = async_mock_service(tank.hass, "number", "set_value")
        await f.async_tick(now)
        values = [call.data["value"] for call in calls]
        assert values == ([] if expected is None else [expected])
        if expected is not None:
            assert values[0] in pending_goals
        if scenario == "unknown_high":
            # Current beta clamps the requested learned 57 to the independently
            # proven 53, rather than suppressing a legitimate safe lower command.
            assert values == [53.0] and max(pending_goals) == 53.0
            assert all(value <= history["hp_max_proven_tank_c"] for value in values)
            assert 57.0 not in pending_goals
            saved = await db.async_get_model_state(df.KEY)
            assert saved["pending"]["goal"] == 53.0
        if scenario == "off_after_pending":
            assert pending_goals and all(goal == 53.0 for goal in pending_goals)
            assert (await db.async_get_model_state(df.KEY))["pending"]["sent"] is False
    finally:
        f.close()
        tank.target_change.close()
        await db.async_close()

    if scenario == "off_after_pending":
        reopened = CycleDB(str(tmp_path / "cycle.db"))
        await reopened.async_open()
        try:
            tank.hass.states.async_set(heater, "unavailable")
            restored = usage(reopened)
            await restored.load_off()
            assert restored.water_off(now) is True
            assert (await reopened.async_get_model_state(OFF_KEY))["entity"] == heater
        finally:
            await reopened.async_close()


@pytest.mark.parametrize("scenario", ["switch_to_saver", "switch_away_and_back", "unchanged_plenty", "saver_solar"])
async def test_profile_authority_at_durable_pending_boundary(tank, tmp_path, monkeypatch, scenario):  # noqa: F811
    """A saved profile change while the old pending command waits must be respected."""
    import asyncio

    db = await _mk_db(tmp_path)
    c = tank.coordinator
    c.db = db
    now = RUN - 600
    c.dhw_usage.update(litres=230, hp_max_tank_c=59.0, hp_max_proven_tank_c=59.0)
    solar = "act" if scenario == "saver_solar" else "off"
    c.control = NS(native=NS(status={"requested_modes": {"solar_boost": solar},
                                    "function_modes": {"solar_boost": solar}}))
    c.data = NS(attrs={"BSH": 0})
    c.solar_plan = {"ts": now - 60, "plan": {"base_src": "learned", "rows": [
        {"ts": RUN, "spare": 5.0}, {"ts": RUN + 3600, "spare": 5.0}]}}
    tank.found.update(target_c=51.0, by="set")
    tank.live(now)
    tank.hold(51.0, ceiling=61.0)
    f = tank.follow
    commit = db.async_set_model_state
    entered = asyncio.Event()
    hold = tank.target_change.lock
    locked = False
    captured = []
    task = None

    async def commit_and_hold(key, state):
        nonlocal locked
        await commit(key, state)
        pending = state.get("pending") if key == df.KEY and isinstance(state, dict) else None
        if isinstance(pending, dict) and pending.get("sent") is False and not captured:
            assert (await db.async_get_model_state(key))["pending"] == pending
            captured.append(dict(pending))
            # The journal has actually committed. Hold only the existing
            # send lock, so the state-save lock can release normally.
            await hold.acquire()
            locked = True
            entered.set()

    try:
        await f.async_load()
        assert await f.turn(True, tank.found)
        assert await f.choose_profile("saver" if scenario == "saver_solar" else "plenty")
        f.days.clear()
        f.learn([{"reheat_ts": RUN, "target_c": 57.0}, {"reheat_ts": RUN + DAY, "target_c": 46.0}], RUN - DAY)
        monkeypatch.setattr(db, "async_set_model_state", commit_and_hold)
        calls = async_mock_service(tank.hass, "number", "set_value")
        task = asyncio.create_task(f.async_tick(now))
        await asyncio.wait_for(entered.wait(), 5)
        assert captured and not calls
        if scenario in ("switch_to_saver", "switch_away_and_back"):
            assert captured[0]["goal"] == 57.0 and captured[0]["sun_k"] == 0
            assert await f.choose_profile("saver")
            assert (await db.async_get_model_state(df.KEY))["profile"] == "saver"
            assert f.public(tank.found, now)["next"]["c"] == 50.0
            if scenario == "switch_away_and_back":
                assert await f.choose_profile("plenty")
                saved = await db.async_get_model_state(df.KEY)
                assert saved["profile"] == "plenty" and saved["profile_epoch"] != captured[0]["profile_epoch"]
        hold.release()
        locked = False
        await task
        values = [call.data["value"] for call in calls]
        if scenario in ("switch_to_saver", "switch_away_and_back"):
            assert not values, ("obsolete non-solar target sent", values, captured)
        elif scenario == "unchanged_plenty":
            assert values == [57.0]
        else:
            assert values == [60.0] and captured[0]["sun_k"] > 0
    finally:
        if locked and hold.locked():
            hold.release()
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        f.close()
        tank.target_change.close()
        await db.async_close()
