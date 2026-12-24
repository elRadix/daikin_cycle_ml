"""#1623: the unit confirms a tank target between two samples, and ESPAltherma ends it by itself.

Replay of a real installation: asked for 51 °C, the unit reported it 6 s later, and
was back on its own curve 5 minutes after the request. The sensor samples every 5 minutes.
"""
from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import MagicMock

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.daikin_cycle_ml import dhw_target_set as dts
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from tests.test_1614_tank_target import OWN, TANK, heat_pump  # noqa: F401  (fixture)

NUMBER, READING = "number.espaltherma_hot_water_target", "sensor.espaltherma_dhw_setpoint"
SET = {**OWN, "curve_orig_hi": 58, "curve_orig_lo": 60}
T0 = 1_800_000_000.0


@pytest.fixture
def unit(hass: Any, heat_pump: Any, monkeypatch: pytest.MonkeyPatch) -> Any:       # noqa: F811
    clock = [T0]
    monkeypatch.setattr(dts.time, "time", lambda: clock[0])
    heat_pump.add("number", "espaltherma_hot_water_target", "58", **OWN)
    heat_pump.add("sensor", "espaltherma_dhw_setpoint", "58.2")
    updates = MagicMock()
    coordinator = NS(dhw_usage={"state": 1.0}, async_update_listeners=updates, entry=heat_pump.coordinator.entry, control=None)
    usage = DhwUsage(hass, coordinator)
    monkeypatch.setattr(usage, "tank_entity", lambda: TANK)
    monkeypatch.setattr(usage, "setpoint", lambda: (float(hass.states.get(READING).state), "espaltherma"))

    async def report(entity: str, value: str, at: float, **attrs: Any) -> None:
        clock[0] = T0 + at
        hass.states.async_set(entity, value, attrs, timestamp=T0 + at)
        await hass.async_block_till_done()

    def sample(at: float) -> dict[str, Any]:
        clock[0] = T0 + at
        coordinator.dhw_usage = {"state": 1.0, "tank_target": usage.target()}
        return coordinator.dhw_usage["tank_target"].get("request", {})

    def ask(value: float | None) -> None:
        clock[0] = T0
        usage.target_change.begin(usage.target(), value, TANK, T0)
        sample(0)

    def shown() -> dict[str, Any]:
        return coordinator.dhw_usage["tank_target"].get("request", {})

    hass.states.async_set(NUMBER, "58", OWN, timestamp=T0 - 60)
    hass.states.async_set(READING, "58.2", timestamp=T0 - 60)
    yield NS(change=usage.target_change, report=report, sample=sample, ask=ask, shown=shown, updates=updates,
             coordinator=coordinator, clock=clock)
    getattr(usage.target_change, "close", lambda: None)()


async def test_replay_of_a_target_that_lasted_five_minutes(unit: Any) -> None:
    unit.ask(51.0)
    await unit.report(NUMBER, "51", 1, **SET)
    assert unit.shown()["state"] == "wait"                       # the control took it, the unit did not say so yet
    await unit.report(READING, "51", 6)
    assert unit.shown() == {"at": T0, "value": 51.0, "state": "done", "confirmed": T0 + 6}
    assert unit.updates.called
    await unit.report(NUMBER, "58", 301, **OWN)
    await unit.report(READING, "58.2", 307)
    released = {"at": T0, "value": 51.0, "state": "released", "confirmed": T0 + 6, "released": T0 + 301}
    assert unit.sample(320) == released                          # it was "late": not confirmed
    assert unit.sample(3600) == released                         # still there when the user looks later
    assert unit.sample(301 + dts.RELEASED_S + 1) == {} and unit.change.request is None


async def test_the_same_number_again_is_seen_too(unit: Any) -> None:
    await unit.report(NUMBER, "51", -30, **SET)
    await unit.report(READING, "51", -30)
    unit.ask(51.0)
    await unit.report(NUMBER, "51", 1, **SET)                          # reported, not changed
    await unit.report(READING, "51", 6)
    assert unit.shown()["state"] == "done"


async def test_a_late_end_is_told_as_well(unit: Any) -> None:
    unit.ask(51.0)
    await unit.report(NUMBER, "51", 1, **SET)
    await unit.report(READING, "51", 6)
    assert unit.sample(dts.KEEP_S + 1) == {}                     # the confirmation is old news
    await unit.report(NUMBER, "51", 7000, **SET)
    assert unit.shown() == {}
    await unit.report(NUMBER, "58", 14400, **OWN)                      # released after 240 minutes
    assert unit.shown()["state"] == "released" and unit.shown()["released"] == T0 + 14400


@pytest.mark.parametrize("what", ["other", "smart", "day"])
async def test_what_somebody_else_decides_is_not_an_end_by_itself(unit: Any, monkeypatch: pytest.MonkeyPatch, what: str) -> None:
    unit.ask(51.0)
    await unit.report(NUMBER, "51", 1, **SET)
    await unit.report(READING, "51", 6)
    if what == "other":
        await unit.report(NUMBER, "54", 60, **SET)
    elif what == "smart":
        found = {"route": "espaltherma", "entity": NUMBER, "by": "smart", "reason": "smart"}
        assert "request" not in unit.change.with_request(found, TANK)
    else:
        unit.sample(dts.HELD_S + 1)
    assert unit.change.request is None
    await unit.report(NUMBER, "58", dts.HELD_S + 60, **OWN)
    assert unit.sample(dts.HELD_S + 61) == {}


async def test_restoring_and_an_offline_control_say_nothing(unit: Any) -> None:
    unit.ask(51.0)
    await unit.report(NUMBER, "51", 1, **SET)
    await unit.report(READING, "51", 6)
    await unit.report(NUMBER, "unavailable", 20)
    await unit.report(NUMBER, "51", 40, **{**SET, "restoring": True})
    assert unit.shown()["state"] == "done"


async def test_going_back_to_the_curve_stays_confirmed(unit: Any) -> None:
    await unit.report(NUMBER, "51", -30, **SET)
    unit.ask(None)
    await unit.report(NUMBER, "58", 5, **OWN)
    await unit.report(READING, "58.2", 6)
    await unit.report(NUMBER, "58", 60, **OWN)
    assert unit.sample(300)["state"] == "done"


async def test_no_answer_is_told_after_three_minutes(hass: Any, unit: Any) -> None:
    unit.ask(51.0)
    unit.clock[0] = T0 + dts.WAIT_S + 1
    async_fire_time_changed(hass, dt_util.utc_from_timestamp(unit.clock[0] + 2 * dts.WAIT_S))
    await hass.async_block_till_done()
    assert unit.shown()["state"] == "late"
    assert unit.sample(dts.KEEP_S + 1) == {} and unit.change.request is None


async def test_nothing_is_published_before_the_first_sample(unit: Any) -> None:
    unit.ask(51.0)
    unit.coordinator.dhw_usage = {"state": None}
    unit.updates.reset_mock()
    await unit.report(NUMBER, "51", 1, **SET)
    assert unit.coordinator.dhw_usage == {"state": None} and not unit.updates.called


@pytest.fixture
def own_sensor(heat_pump: Any) -> str:                         # noqa: F811
    """A real installation: the source sensor sits on another MQTT device than ESPAltherma's own discovery."""
    return str(heat_pump.add("sensor", "althermasensors", "Online", heat_pump.another("own"), **{"DHW setpoint": 58.2}))


async def test_the_reading_is_found_on_the_device_of_the_control(hass: Any, unit: Any, own_sensor: str) -> None:
    unit.clock[0] = T0
    unit.change.begin({"route": "espaltherma", "entity": NUMBER}, 51.0, own_sensor, T0)
    assert unit.change.request["before"] == {READING: 58.2, own_sensor: 58.2}
    found = {"route": "espaltherma", "entity": NUMBER, "by": "set", "reason": None}
    await unit.report(NUMBER, "51", 1, **SET)
    assert unit.change.with_request(found, own_sensor)["request"]["state"] == "wait"
    unit.updates.reset_mock()
    await unit.report(READING, "51", 28)
    assert unit.change.with_request(found, own_sensor)["request"] == {
        "at": T0, "value": 51.0, "state": "done", "confirmed": T0 + 28}


async def test_one_sensor_with_every_value_confirms_too(hass: Any, unit: Any, own_sensor: str) -> None:
    unit.clock[0] = T0
    unit.change.begin({"route": "onecta", "entity": "water_heater.tank"}, 51.0, own_sensor, T0)
    found = {"route": "onecta", "entity": "water_heater.tank", "by": "set", "reason": None}
    hass.states.async_set("water_heater.tank", "heat_pump", timestamp=T0 + 1)
    await unit.report(own_sensor, "Online", 5, **{"DHW setpoint": 58.2})
    assert unit.change.with_request(found, own_sensor)["request"]["state"] == "wait"
    await unit.report(own_sensor, "Online", 28, **{"DHW setpoint": 51})
    assert unit.change.with_request(found, own_sensor)["request"]["state"] == "done"


FOUND = {"route": "espaltherma", "entity": NUMBER, "by": "set", "reason": None}


def state_of(unit: Any, tank: str, found: dict[str, Any] = FOUND) -> str:
    return str(unit.change.with_request(found, tank)["request"]["state"])


@pytest.mark.parametrize("own", ["unavailable", "missing", "stale"])
async def test_a_silent_sensor_does_not_hide_the_other_one(hass: Any, unit: Any, own_sensor: str, own: str) -> None:
    """Both exist: ESPAltherma's own setpoint sensor says nothing, the combined sensor does."""
    if own == "missing":
        hass.states.async_remove(READING)
    elif own == "unavailable":
        hass.states.async_set(READING, "unavailable", timestamp=T0 - 60)
    await unit.report(own_sensor, "Online", -30, **{"DHW setpoint": 55})
    unit.clock[0] = T0
    unit.change.begin(FOUND, 51.0, own_sensor, T0)
    assert unit.change.request["before"] == {READING: 58.2 if own == "stale" else None, own_sensor: 55.0}
    await unit.report(NUMBER, "51", 1, **SET)
    assert state_of(unit, own_sensor) == "wait"                  # the control alone is no proof
    looked: list[float] = []
    unit.change._publish = lambda: looked.append(unit.clock[0])
    unit.change._watch([NUMBER, *unit.change.request["before"]])
    await unit.report(own_sensor, "Online", 9, **{"DHW setpoint": 51})
    assert looked == [T0 + 9]                                    # at the report, not at the next sample
    assert state_of(unit, own_sensor) == "done"


async def test_sources_that_disagree_prove_nothing(unit: Any, own_sensor: str) -> None:
    unit.change.begin(FOUND, 51.0, own_sensor, T0)
    await unit.report(NUMBER, "51", 1, **SET)
    await unit.report(own_sensor, "Online", 5, **{"DHW setpoint": 58.2})
    await unit.report(READING, "51", 6)
    assert state_of(unit, own_sensor) == "wait"
    await unit.report(own_sensor, "Online", 35, **{"DHW setpoint": 51})
    assert state_of(unit, own_sensor) == "done"
    unit.change.begin({**FOUND, "by": "set"}, None, own_sensor, T0 + 40)          # back to the unit's own curve
    curve = {**FOUND, "by": "curve"}
    await unit.report(NUMBER, "58", 41, **OWN)
    await unit.report(READING, "58.2", 46)
    await unit.report(own_sensor, "Online", 47, **{"DHW setpoint": 51})
    assert state_of(unit, own_sensor, curve) == "wait"
    await unit.report(own_sensor, "Online", 77, **{"DHW setpoint": 58.2})
    assert state_of(unit, own_sensor, curve) == "done"


async def test_a_source_only_counts_with_its_own_reading_from_before(hass: Any, unit: Any, own_sensor: str) -> None:
    """Onecta does not tell who set the target. The baseline of one source says nothing about another."""
    onecta = {"route": "onecta", "entity": "water_heater.tank", "by": "set", "reason": None}
    hass.states.async_set("water_heater.tank", "heat_pump", timestamp=T0 - 5)
    hass.states.async_set(READING, "unavailable", timestamp=T0 - 60)
    await unit.report(own_sensor, "Online", -30, **{"DHW setpoint": 58.2})
    unit.change.begin(onecta, 51.0, own_sensor, T0)
    await unit.report(READING, "51", 6)                          # back with a value it can have had all along
    assert state_of(unit, own_sensor, onecta) == "wait"
    await unit.report(own_sensor, "Online", 28, **{"DHW setpoint": 51})
    assert state_of(unit, own_sensor, onecta) == "done"


async def test_another_tank_or_an_unrelated_sensor_never_confirms(unit: Any, heat_pump: Any, own_sensor: str) -> None:  # noqa: F811
    other = heat_pump.add("sensor", "neighbour", "Online", heat_pump.another("neighbour"), **{"DHW setpoint": 58.2})
    unit.change.begin(FOUND, 51.0, own_sensor, T0)
    await unit.report(NUMBER, "51", 1, **SET)
    await unit.report(other, "Online", 5, **{"DHW setpoint": 51})
    assert state_of(unit, own_sensor) == "wait"                  # a matching number elsewhere
    assert state_of(unit, other) == "wait"                       # the tank sensor was changed meanwhile
    await unit.report(own_sensor, "Online", 9, **{"DHW setpoint": 51})
    assert state_of(unit, other) == "wait" and state_of(unit, own_sensor) == "done"


async def test_two_setpoint_sensors_on_one_device_are_not_chosen_from(unit: Any, heat_pump: Any) -> None:      # noqa: F811
    heat_pump.add("sensor", "second_dhw_setpoint", "58")
    unit.change.begin(FOUND, 51.0, None, T0)
    assert unit.change.request["before"] == {}
    await unit.report(NUMBER, "51", 1, **SET)
    await unit.report(READING, "51", 6)
    assert unit.change.with_request(FOUND, None)["request"]["state"] == "wait"
