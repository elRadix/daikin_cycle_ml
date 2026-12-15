"""#676: replay the released automation paths with real HA and fake devices."""
from __future__ import annotations

from typing import Any

import pytest

from homeassistant.core import Context, HomeAssistant
from tests.test_574_blueprints import (
    DCM,
    GUARD,
    HASS,
    ROOM,
    ROOM_CTL,
    TRIM,
    _automation_attrs,
    _run,
    _setup,
    _stop,
    _vals,
)


@HASS
@pytest.mark.parametrize(("mode", "expected"), [("heat", {"off"}), ("cool", set()), ("dry", set()),
                                                 ("fan_only", set()), ("heat_cool", set())])
async def test_heating_stop_only_stops_heating(hass: HomeAssistant, tmp_path: Any, freezer: Any,
                                                mode: str, expected: set[str]) -> None:
    hass.states.async_set("climate.hp_room", mode)
    attrs = _automation_attrs(controls=ROOM_CTL, automation={"room_c": 25, "outdoor_c": 10, "mode": mode})
    calls = await _setup(hass, tmp_path, ROOM, {"setpoint": 21}, attrs)
    freezer.tick(7200)
    await _run(hass)
    assert set(_vals(calls["climate.set_hvac_mode"], "hvac_mode")) == expected
    await _stop(hass)


@HASS
@pytest.mark.parametrize(("current", "after"), [("5", 4), ("0.5", 1.5)])
async def test_trim_cooldown_does_not_change_offset(hass: HomeAssistant, tmp_path: Any, freezer: Any,
                                                     current: str, after: float) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", current)
    calls = await _setup(hass, tmp_path, TRIM, {"max_offset": 3, "cooldown_hours": 0.5}, _automation_attrs())
    freezer.tick(60)
    await _run(hass)
    assert not calls["number.set_value"]
    freezer.tick(3600)
    await _run(hass)
    assert set(_vals(calls["number.set_value"], "value")) == {after}
    await _stop(hass)


@HASS
async def test_trim_esp_watchdog_preserves_current_target_in_cooldown(
    hass: HomeAssistant, tmp_path: Any, freezer: Any,
) -> None:
    # Drive a single manual run without the /10 trigger refreshing the same target.
    freezer.move_to("2026-12-14T12:01:30+00:00")
    hass.states.async_set("number.esp_lwt_target", "34.5")
    inputs = {"backend": "espaltherma_v2", "esp_target_entity": "number.esp_lwt_target",
              "esp_working_memory": True, "max_offset": 3, "cooldown_hours": 0.5}
    calls = await _setup(hass, tmp_path, TRIM, inputs, _automation_attrs())
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [34.5]
    assert not calls["daikin_cycle_ml.report_action"]
    await _stop(hass)


@HASS
@pytest.mark.parametrize(("method", "entity", "service"), [
    ("climate", "climate.hp_room", "climate.set_hvac_mode"), ("switch", "switch.hp", "switch.turn_on"),
])
@pytest.mark.parametrize("user_id", [None, "person"])
async def test_turnover_guard_does_not_release_foreign_hold(hass: HomeAssistant, tmp_path: Any, method: str,
                                                            entity: str, service: str, user_id: str | None) -> None:
    hass.states.async_set(entity, "off", context=Context(parent_id="external-automation", user_id=user_id))
    attrs = _automation_attrs(controls=ROOM_CTL, automation={"outdoor_c": 5, "blocked": ["automation.bp"]})
    calls = await _setup(hass, tmp_path, GUARD, {"method": method, "control_entity": entity}, attrs)
    await _run(hass)
    assert not calls[service] and not calls["daikin_cycle_ml.report_action"]
    await _stop(hass)


@HASS
@pytest.mark.parametrize("replace", [False, True])
async def test_turnover_guard_only_releases_unchanged_owned_hold(hass: HomeAssistant, tmp_path: Any, freezer: Any,
                                                                 replace: bool) -> None:
    entity = "climate.hp_room"
    hass.states.async_set(entity, "off")
    attrs = _automation_attrs(controls=ROOM_CTL, automation={"outdoor_c": 5, "blocked": ["automation.bp"]})
    attrs["entity_map"]["sensor"]["control"] = "sensor.dcm_control"
    stamp = hass.states.get(entity).last_changed.timestamp()
    hass.states.async_set("sensor.dcm_control", "ok", {"controllers": {
        "automation.bp": {"hold": {"entity": entity, "changed_ts": stamp}, "last": {}}}})
    calls = await _setup(hass, tmp_path, GUARD, {"method": "climate", "control_entity": entity}, attrs)
    if replace:
        freezer.tick(1)
        hass.states.async_set(entity, "heat")
        hass.states.async_set(entity, "off", context=Context(parent_id="external-automation"))
        hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert _vals(calls["climate.set_hvac_mode"], "hvac_mode") == ([] if replace else ["heat"])
    await _stop(hass)
