"""#2032: hot water switched off while DCM prepares a command, and what counts as proof that it is off or on."""
import datetime as dt
import threading
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import Context
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import dhw_once, native_fleet
from custom_components.daikin_cycle_ml.dhw_usage import OFF_KEY, DhwUsage
from tests.test_1581_onecta_schedule import blueprint, real_reload, unit  # noqa: F401
from tests.test_1614_tank_target import heat_pump  # noqa: F401
from tests.test_1957_follow_advice import RUN, tank  # noqa: F401
from tests.test_646_dhw_ownership import DATA, display, register, tracker

NOW = RUN


@pytest.fixture
def heater(hass, freezer, monkeypatch):
    """The real DhwUsage.water_off on a state of the Onecta water heater."""
    freezer.move_to(dt.datetime.fromtimestamp(NOW, dt.UTC))
    entity = er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "gw_dhw").entity_id
    monkeypatch.setattr(DhwUsage, "_onecta_entity", lambda self: entity)
    return entity


def _unit(hass):
    return DhwUsage(hass, NS(entry=None, source_entity="sensor.tank", data=None, options={}, dhw_schedule={}))


@pytest.mark.parametrize("doubt", ["retained", "restored", "assumed_state", "unavailable", "unknown", "stale", "future"])
async def test_an_unconfirmed_report_is_neither_on_nor_off(hass, freezer, heater, doubt):
    def read(state):
        stamp = {"stale": NOW - 4501, "future": NOW + 60}.get(doubt)
        if doubt in ("unavailable", "unknown"):
            state = doubt
        hass.states.async_set(heater, state, {doubt: True} if doubt in ("retained", "restored", "assumed_state") else {}, timestamp=stamp)
        return state

    water = _unit(hass)
    for state in ("off", "heat_pump"):
        read(state)
        assert water.water_off(NOW) is None              # never seen for certain
    hass.states.async_remove(heater)
    hass.states.async_set(heater, "off")
    assert water.water_off(NOW) is True
    hass.states.async_remove(heater)
    read("heat_pump")
    assert water.water_off(NOW) is True                  # doubt does not undo an off that was confirmed
    hass.states.async_remove(heater)
    hass.states.async_set(heater, "heat_pump")
    assert water.water_off(NOW) is False


async def test_a_person_switching_off_counts_at_once_and_on_waits_for_onecta(hass, freezer, heater):
    water, person = _unit(hass), Context(user_id="someone")
    hass.states.async_set(heater, "heat_pump", context=person)
    assert water.water_off(NOW) is None                  # only the echo of a button
    hass.states.async_set(heater, "off", context=person)
    assert water.water_off(NOW) is True
    hass.states.async_set(heater, "heat_pump", context=person)
    assert water.water_off(NOW) is True
    freezer.move_to(dt.datetime.fromtimestamp(NOW + 1800, dt.UTC))
    hass.states.async_set(heater, "heat_pump")          # the next poll says the same
    assert water.water_off(NOW + 1800) is False


async def test_confirmed_off_survives_a_restart_without_onecta(hass, heater, monkeypatch):
    rows = {}
    db = NS(async_get_model_state=AsyncMock(side_effect=rows.get), async_set_model_state=AsyncMock(side_effect=rows.__setitem__))
    water = _unit(hass)
    water.coordinator.db = db
    hass.states.async_set(heater, "off")
    await water.keep_off(NOW)
    await water.keep_off(NOW)
    assert rows == {OFF_KEY: {"entity": heater}} and db.async_set_model_state.await_count == 1
    hass.states.async_set(heater, "unavailable")
    again = _unit(hass)
    again.coordinator.db = db
    await again.load_off()
    assert again.water_off(NOW) is True


@pytest.mark.parametrize("off", [None, False, True])
async def test_tank_target_is_not_sent_when_switched_off_during_the_save(tank, off, monkeypatch):  # noqa: F811
    calls = async_mock_service(tank.hass, "number", "set_value")
    f = tank.follow
    assert await f.turn(True, tank.found)
    save = f._save

    async def saving(*args, **kw):
        done = await save(*args, **kw)
        if kw.get("pending"):
            tank.water_off = lambda now: off            # the person is just ahead of the service call
        return done

    monkeypatch.setattr(f, "_save", saving)
    await tank.tick(f, RUN - 600)
    assert len(calls) == (0 if off else 1)
    if off:
        await tank.tick(f, RUN - 540)
        assert not calls and f.state["pending"] is None and f.state["override"] is None      # nothing to give back


async def test_an_own_target_is_given_back_while_hot_water_is_off(tank):  # noqa: F811
    calls = async_mock_service(tank.hass, "number", "set_value")
    f = tank.follow
    assert await f.turn(True, tank.found)
    await tank.tick(f, RUN - 600)
    tank.hold(45)
    await tank.tick(f, RUN - 540)
    assert f.state["override"]["phase"] == "held"
    tank.water_off = lambda now: True
    tank.next(RUN + 86400, heating=True)
    await tank.tick(f, RUN + 60)
    tank.next(RUN + 86400, heating=False)
    await tank.tick(f, RUN + 180)
    assert [c.data["value"] for c in calls] == [45.0, 51.0]


async def test_blueprint_boost_is_not_sent_when_switched_off_during_the_save(hass):
    calls = async_mock_service(hass, "number", "set_value")
    register(hass)
    display(hass)
    t, off = tracker(hass), []
    t.coordinator = NS(dhw_tank=NS(water_off=lambda now: bool(off), one_off=None))
    t._store.async_save.side_effect = lambda _: off.append(1)
    assert not (await t.async_dhw_write(DATA, Context(), []))["applied"]
    assert not calls and not t.state["held"]
    t._store.async_save.side_effect = None
    off.clear()
    assert (await t.async_dhw_write(DATA, Context(), []))["applied"] and len(calls) == 1
    off.append(1)
    display(hass, DATA["new"], held=DATA["new"])
    assert (await t.async_dhw_write({**DATA, "operation": "release"}, Context(), []))["applied"]     # the way back stays open


async def test_schedule_move_is_not_sent_when_switched_off_during_the_save(hass, unit, monkeypatch):  # noqa: F811
    """The native route reads everything again after the save, so also the real Onecta water heater."""
    s, off, saved = unit, [], []
    save, report = native_fleet.save, s.onecta.report

    def reporting():
        report()
        if off:
            hass.states.async_set(s.tank, "off")

    def saving(*args):
        save(*args)
        if args[3].pending and not off:
            saved.append(args[3].pending)
            off.append(1)
            done = threading.Event()
            hass.loop.call_soon_threadsafe(lambda: (reporting(), done.set()))
            assert done.wait(5)

    monkeypatch.setattr(s.onecta, "report", reporting)
    monkeypatch.setattr(native_fleet, "save", saving)
    await s.allow()
    seen = [await s.scan() for _ in range(6)]
    assert saved == [1] and not s.onecta.writes and seen[-1] == "dhw_off", seen
    off.clear()
    monkeypatch.setattr(native_fleet, "save", save)
    seen = [await s.scan() for _ in range(6)]
    assert len(s.onecta.writes) == 1, seen              # no command was left waiting for an answer


async def test_an_extra_run_is_not_added_when_switched_off_during_the_save(monkeypatch):
    off, sent = [], AsyncMock()
    db = NS(async_set_model_state=AsyncMock(side_effect=lambda *_: off.append(1)))
    usage = NS(water_off=lambda now: bool(off), coordinator=NS(db=db))
    once = dhw_once.ExtraRun(NS(usage=usage))
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_week.fresh", AsyncMock(return_value=None))
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_week.current_request", lambda *_: None)
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_week.send", sent)
    monkeypatch.setattr(once, "_plan", lambda *_: ({}, {"start_ts": dhw_once.time.time() + 86400}, None))
    person = NS(user=NS(permissions=NS(check_entity=lambda *_: True)), context=lambda msg: Context())
    assert await once.start(NS(usage=usage), {"entity": "water_heater.a"}, person) == "changed"
    assert once.row == {} and not sent.await_count
