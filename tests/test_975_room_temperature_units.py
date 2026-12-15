"""Room Start/Stop compares temperatures on the same Celsius scale."""
import pytest

from tests.test_574_blueprints import HASS, ROOM, ROOM_CTL, _automation_attrs, _run, _setup, _stop


@HASS
@pytest.mark.parametrize(("room", "room_unit", "target", "target_unit", "override", "stops"), [
    (68, "°F", None, None, "auto", False),
    (72, "°F", 68, "°F", "auto", True),
    (22, "°C", 68, None, "fahrenheit", True),
    (22, "°C", 20, None, "auto", True),
    (22, "°C", 68, "native_climate", "auto", True),
])
async def test_manual_room_and_helper_use_common_scale(
    hass, tmp_path, freezer, room, room_unit, target, target_unit, override, stops,
):
    freezer.move_to("2026-12-10 09:01:15+00:00")
    hass.states.async_set("climate.hp_room", "heat")
    hass.states.async_set("sensor.example_room", str(room), {"unit_of_measurement": room_unit})
    inputs = {"room_sensor": "sensor.example_room", "setpoint": 21}
    if override != "auto":
        inputs["setpoint_unit"] = override
    if target_unit == "native_climate":
        hass.states.async_set("climate.example_target", "heat", {"temperature": target})
        inputs["setpoint_entity"] = "climate.example_target"
    elif target is not None:
        attributes = {"unit_of_measurement": target_unit} if target_unit else {}
        hass.states.async_set("input_number.example_target", str(target), attributes)
        inputs["setpoint_entity"] = "input_number.example_target"
    freezer.tick(7200)
    attrs = _automation_attrs(controls=ROOM_CTL, automation={"outdoor_c": 11, "room_c": 20})
    if target_unit == "native_climate":
        attrs["automation"]["temperature_unit"] = "°F"
    calls = await _setup(hass, tmp_path, ROOM, inputs, attrs)
    try:
        await _run(hass)
        assert [c.data["hvac_mode"] for c in calls["climate.set_hvac_mode"]] == (["off"] if stops else [])
    finally:
        await _stop(hass)
