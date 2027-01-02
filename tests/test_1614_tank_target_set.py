"""#1614: a change from the Planner is checked again when it is sent, and only the unit confirms it."""
from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import dhw_target_set as dts
from tests.test_1614_tank_target import OWN, TANK, heat_pump  # noqa: F401  (fixture)

NUMBER, READING = "number.espaltherma_hot_water_target", "sensor.espaltherma_dhw_setpoint"
T0 = 1_800_000_000.0


@pytest.fixture
def pump(hass: Any, heat_pump: Any, monkeypatch: pytest.MonkeyPatch) -> Any:       # noqa: F811
    clock = [T0]
    monkeypatch.setattr(dts.time, "time", lambda: clock[0])
    change = dts.TargetChange(hass)
    entry = MockConfigEntry(domain="daikin_cycle_ml")
    entry.add_to_hass(hass)

    def report(entity: str, value: str, at: float, **attrs: Any) -> None:
        hass.states.async_set(entity, value, attrs, timestamp=at, force_update=True)

    heat_pump.add("number", "espaltherma_hot_water_target", "58", **OWN)
    heat_pump.add("sensor", "espaltherma_dhw_setpoint", "58")
    report(NUMBER, "58", T0 - 60, **OWN)
    report(READING, "58", T0 - 60)

    def target() -> Any:
        unit = float(hass.states.get(READING).state)
        return change.with_request(heat_pump.facts(unit), TANK)

    usage = NS(target_change=change, target=target, tank_entity=lambda: TANK)
    entry.runtime_data = NS(dhw_tank=usage)
    connection = MagicMock()
    connection.user.permissions.check_entity.return_value = True

    async def send(**msg: Any) -> Any:
        connection.reset_mock()
        await dts.tank_target.__wrapped__(hass, connection, {
            "id": 1, "type": dts.COMMAND, "entry_id": entry.entry_id, "route": "espaltherma", "entity": NUMBER, "by": "curve", **msg})
        return connection.send_error.call_args.args[1] if connection.send_error.called else connection.send_result.call_args.args[1]

    return NS(hass=hass, change=change, clock=clock, report=report, target=target, usage=usage, send=send, connection=connection,
              entry=entry, add=heat_pump.add)


SET = {**OWN, "curve_orig_hi": 58, "curve_orig_lo": 60}


async def test_the_unit_confirms_a_new_target(pump: Any) -> None:
    calls = async_mock_service(pump.hass, "number", "set_value")
    assert await pump.send(value=55.0) == {"at": T0}
    assert [c.data for c in calls] == [{"value": 55.0, "entity_id": NUMBER}]
    assert calls[0].context is pump.connection.context.return_value
    assert pump.target()["request"] == {"at": T0, "value": 55.0, "state": "wait"}
    pump.report(NUMBER, "55", T0 + 5, **SET)                     # the control answers, the unit has not
    assert pump.target()["request"]["state"] == "wait"
    pump.clock[0] = T0 + 200
    assert pump.target()["request"]["state"] == "late"
    pump.report(READING, "55", T0 + 210)
    assert pump.target()["request"]["state"] == "done"
    pump.report(READING, "52", T0 + 220)
    assert pump.target()["request"]["state"] == "done"           # that was confirmed; what happens later is not this request
    pump.clock[0] = T0 + dts.KEEP_S + 1
    assert "request" not in pump.target() and "request" not in pump.target()


async def test_an_equal_number_is_no_confirmation(pump: Any) -> None:
    """58 °C from the curve and 58 °C asked for look the same (review of #1615)."""
    async_mock_service(pump.hass, "number", "set_value")
    await pump.send(value=58.0)
    assert pump.target()["request"]["state"] == "wait"           # nothing was reported since
    pump.report(READING, "58", T0 + 30)
    assert pump.target()["request"]["state"] == "wait"           # still the curve, as far as the control says
    pump.report(NUMBER, "58", T0 + 40, **SET)
    assert pump.target()["request"]["state"] == "done"


@pytest.mark.parametrize(("held", "unit", "silent", "state"), [
    (50, "50", 0, "done"), (50, "58", 0, "late"), (52, "50", 0, "late"), (50, "50", 600, "late")])
async def test_the_same_target_again_needs_no_new_report(pump: Any, held: int, unit: str, silent: float, state: str) -> None:
    """#2035: ESPAltherma reports only a change, so a repeat of the target in use stays silent."""
    async_mock_service(pump.hass, "number", "set_value")
    at = T0 + dts.WAIT_S + 1 - silent
    pump.report(NUMBER, str(held), T0 - 60, **{**SET, "held": held})
    pump.report(READING, unit, T0 - 29)
    assert await pump.send(by="set", value=50.0) == {"at": T0}
    alive = pump.add("sensor", "espaltherma_lwt", "35")
    pump.report(alive, "35", at - 5)                              # the same controller still reads the heat pump
    pump.clock[0] = T0 + dts.WAIT_S + 1
    assert pump.target()["request"]["state"] == state


async def test_the_curve_comes_back(pump: Any) -> None:
    button = pump.add("button", "espaltherma_hot_water_target_restore", "unknown")
    calls = async_mock_service(pump.hass, "button", "press")
    pump.report(NUMBER, "55", T0 - 30, **SET)
    assert await pump.send(by="set", restore="button.another") == "changed"
    assert await pump.send(by="set", restore=button) == {"at": T0}
    assert [c.data for c in calls] == [{"entity_id": button}]
    pump.report(NUMBER, "55", T0 + 5, **{**SET, "restoring": True})
    pump.report(READING, "58", T0 + 6)
    assert pump.target()["request"]["state"] == "wait"
    pump.report(NUMBER, "58", T0 + 20, **OWN)
    assert pump.target()["request"] == {"at": T0, "value": None, "state": "done", "confirmed": T0}


async def test_what_changed_since_the_card_was_drawn_stops_the_command(pump: Any) -> None:
    calls = async_mock_service(pump.hass, "number", "set_value")
    for msg in (dict(value=55.0, by="set"), dict(value=55.0, entity="number.other"), dict(value=55.0, route="onecta"),
                dict(value=70.0), dict(value=55.5), dict(value=44.0), dict(restore="button.gone"), {}, dict(value=55.0, entry_id="x")):
        assert await pump.send(**msg) == "changed", msg
    er.async_get(pump.hass).async_update_entity(NUMBER, disabled_by=er.RegistryEntryDisabler.USER)
    assert await pump.send(value=55.0) == "changed"
    er.async_get(pump.hass).async_update_entity(NUMBER, disabled_by=None)
    pump.report(NUMBER, "58", T0 - 1, **{**OWN, "restoring": True})
    assert await pump.send(value=55.0) == "changed"
    pump.report(NUMBER, "58", T0 - 1, **OWN)
    async with pump.change.lock:
        assert await pump.send(value=55.0) == "changed"
    pump.connection.user.permissions.check_entity.return_value = False
    assert await pump.send(value=55.0) == "unauthorized"
    assert not calls and pump.change.request is None
    pump.usage.target = lambda: None
    pump.connection.user.permissions.check_entity.return_value = True
    assert await pump.send(value=55.0) == "changed"


async def test_a_failed_command_is_never_called_unchanged(pump: Any) -> None:
    pump.hass.services.async_register("number", "set_value", AsyncMock(side_effect=HomeAssistantError("lost")))
    assert await pump.send(value=55.0) == "uncertain"
    assert pump.target()["request"]["state"] == "wait"           # it may have arrived
    pump.report(NUMBER, "55", T0 + 5, **SET)
    pump.report(READING, "55", T0 + 6)
    assert pump.target()["request"]["state"] == "done"


async def test_a_control_without_a_curve_needs_a_reading_that_moved(pump: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = async_mock_service(pump.hass, "water_heater", "set_temperature")
    seen = dict(route="onecta", entity="water_heater.tank", by="set", reason=None, restore=None, min=30, max=60, step=1)
    pump.hass.states.async_set("water_heater.tank", "heat_pump")
    pump.usage.target = lambda: pump.change.with_request(dict(seen), TANK)
    ask = dict(route="onecta", entity="water_heater.tank", by="set")
    await pump.send(value=58.0, **ask)
    assert [c.data for c in calls] == [{"temperature": 58.0, "entity_id": "water_heater.tank"}]
    pump.report(READING, "58", T0 + 5)
    assert pump.usage.target()["request"]["state"] == "wait"     # it was 58 already: not proven
    await pump.send(value=52.0, **ask)
    pump.report(READING, "52", T0 + 9)
    seen["entity"] = "water_heater.other"
    assert pump.usage.target()["request"]["state"] == "wait"     # another control by now
    seen["entity"] = "water_heater.tank"
    assert pump.usage.target()["request"]["state"] == "done"
    await pump.send(value=50.0, **ask)
    pump.hass.states.async_remove(READING)
    assert pump.usage.target()["request"]["state"] == "wait"     # no reading of the unit


def test_without_a_reading_there_is_nothing_to_confirm_with(pump: Any) -> None:
    assert dts._sources(pump.hass, "number.unknown", None) == {} == dts._sources(pump.hass, "number.unknown", "sensor.unknown")
    assert dts._value(pump.hass, "sensor.unknown", None) is None
    assert dts._number(None) is None and pump.change.with_request(None, None) is None
