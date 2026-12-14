"""Read the configured room target through the actual card and guard paths."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature
from homeassistant.const import UnitOfTemperature
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM

from custom_components.daikin_cycle_ml.blueprint_support import live_flags
from custom_components.daikin_cycle_ml.coordinator import resolve_room_setpoint
from custom_components.daikin_cycle_ml.sensor import _live_temps

NATIVE_TARGET = 18.0
PROFILE_TARGET = 19.0


class _FixtureClimate(ClimateEntity):
    _attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_current_temperature = 17.0


def _targets(hass, entity, *, fallback=NATIVE_TARGET):
    opts = {"room_setpoint_entity": entity, "ref_indoor_c": PROFILE_TARGET}
    snapshot = SimpleNamespace(attrs={"RT setpoint": fallback, "Indoor ambient temp. (R1T)": 17.0})
    coord = SimpleNamespace(hass=hass, options=opts)
    guards = live_flags(snapshot, coord)
    card = _live_temps(snapshot, coord)
    return (
        resolve_room_setpoint(hass, opts, fallback),
        (guards["room_setpoint_c"], guards["room_setpoint_source"]),
        (card["room_setpoint_c"], card["room_setpoint_source"]),
    )


@pytest.mark.parametrize(("system", "native_target", "published_target", "expected_c"), [
    (METRIC_SYSTEM, 20.0, 20.0, 20.0),
    (US_CUSTOMARY_SYSTEM, 20.0, 68.0, 20.0),
    (US_CUSTOMARY_SYSTEM, 21.0, 70.0, 38.0 / 1.8),
])
async def test_climate_target_uses_ha_display_temperature(hass, system, native_target, published_target, expected_c):
    hass.config.units = system
    climate = _FixtureClimate()
    climate.hass = hass
    climate._attr_target_temperature = native_target
    attributes = climate.state_attributes
    assert attributes["temperature"] == published_target
    assert "unit_of_measurement" not in attributes
    hass.states.async_set("climate.living", "heat", attributes)
    for value, provenance in _targets(hass, "climate.living"):
        assert value == pytest.approx(expected_c)
        assert provenance == "entity"


@pytest.mark.parametrize(("domain", "unit", "raw"), [
    ("number", "°F", "69.8"), ("input_number", "°F", "69.8"), ("sensor", "°F", "69.8"),
    ("number", "°C", "21"), ("sensor", "°C", "21"),
    ("sensor", "K", "294.15"), ("input_number", None, "21"),
])
async def test_value_target_uses_its_own_unit_even_when_ha_displays_fahrenheit(hass, domain, unit, raw):
    hass.config.units = US_CUSTOMARY_SYSTEM
    entity = f"{domain}.roomtarget"
    hass.states.async_set(entity, raw, {"unit_of_measurement": unit} if unit is not None else {})
    for value, provenance in _targets(hass, entity):
        assert value == pytest.approx(21)
        assert provenance == "entity"


@pytest.mark.parametrize(("entity", "state", "attributes"), [
    ("climate.living", "unavailable", {"temperature": 30.0}),
    ("climate.living", "unknown", {"temperature": 30.0}),
    ("climate.living", "heat", {"temperature": float("inf")}),
    ("climate.living", "heat", {"temperature": float("nan")}),
    ("climate.living", "heat", {"temperature": True}),
    ("climate.living", "heat", {"temperature": 104.0}),
    ("climate.living", "heat", {}),
    ("number.roomtarget", "unavailable", {"unit_of_measurement": "°F"}),
    ("number.roomtarget", "NaN", {"unit_of_measurement": "°F"}),
    ("sensor.roomtarget", "21", {"unit_of_measurement": "%"}),
])
async def test_invalid_targets_use_unchanged_native_then_profile_fallback(hass, entity, state, attributes):
    hass.config.units = US_CUSTOMARY_SYSTEM
    hass.states.async_set(entity, state, attributes)
    assert _targets(hass, entity) == ((NATIVE_TARGET, "controller"),) * 3
    assert _targets(hass, entity, fallback=None) == ((PROFILE_TARGET, "profile"),) * 3
