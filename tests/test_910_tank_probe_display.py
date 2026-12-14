"""Show a second tank probe without mixing devices or changing control inputs."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.dhw_probe_display import (
    SECOND_ATTRIBUTE,
    companion,
    documented_layout,
)
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

PRIMARY = "sensor.espaltherma_dhw_tank_temp_r5t"
SECOND = "sensor.espaltherma_2nd_domestic_hot_water_temperature"


async def test_report_from_selected_monolithic_source_does_not_change_advice(hass):
    src = "sensor.altherma"
    hass.states.async_set(src, "ok", {ATTR_DHW_TANK_TEMP: 24.2})
    # Use the actual state-machine observation time.
    now = hass.states.get(src).last_updated.timestamp() + 1
    snap = SimpleNamespace(attrs={ATTR_DHW_TANK_TEMP: 24.2}, source_entity_ids=(src,),
                           last_sample_ts=now, last_success_ts=now, state="idle")
    coord = SimpleNamespace(data=snap, source_entity=src, dhw_present=True)
    tracker = DhwUsage(hass, coord)
    before = tracker._comfort(now, {})
    assert "second_probe_display" not in before
    hass.states.async_set(src, "ok", {ATTR_DHW_TANK_TEMP: 24.2, SECOND_ATTRIBUTE: 47.6})
    after = tracker._comfort(now, {})
    reading = after.pop("second_probe_display")
    assert reading["temp_c"] == 47.6
    assert isinstance(datetime.fromtimestamp(reading["reported_ts"]), datetime)
    # Normalize the legitimate observation-time changes caused by a new HA report.
    for field in ("tank_sample_ts", "last_observation"):
        after.pop(field, None)
        before.pop(field, None)
    assert after == before
    hass.states.async_set(src, "ok", {
        ATTR_DHW_TANK_TEMP: 24.2, SECOND_ATTRIBUTE: 47.6, "Unit model": "ETVX12S23EJ6V",
    })
    documented = tracker._comfort(now, {})
    assert documented.pop("tank_layout_r8t_upper") is True
    documented.pop("second_probe_display")
    for field in ("tank_sample_ts", "last_observation"):
        documented.pop(field, None)
    assert documented == before
    hass.states.async_set(src, "unavailable", {SECOND_ATTRIBUTE: 47.6})
    assert companion(hass, src)["temp_c"] is None


@pytest.mark.parametrize(("value", "unit", "expected"), [
    ("47.6", "°C", 47.6), ("117.68", "°F", 47.6), ("nan", "°C", None), ("inf", "°C", None),
    ("-40.7", "°C", None), ("910", "°C", None), ("unknown", "°C", None),
    ("unavailable", "°C", None), ("invalid", "°C", None), ("47.6", "K", None),
])
async def test_exact_sibling_without_registry_device(hass, value, unit, expected):
    hass.states.async_set(PRIMARY, "24.2")
    hass.states.async_set(SECOND, value, {"unit_of_measurement": unit})
    result = companion(hass, PRIMARY)
    if expected is None:
        assert result["temp_c"] is None
    else:
        assert result["temp_c"] == pytest.approx(expected)


async def test_no_primary_no_second_and_unrelated_namespace(hass):
    assert companion(hass, None) is None
    assert companion(hass, PRIMARY) is None
    hass.states.async_set("sensor.other_2nd_domestic_hot_water_temperature", "49")
    hass.states.async_set("sensor.espaltherma_named_tank", "24.2")
    assert companion(hass, "sensor.espaltherma_named_tank") is None
    hass.states.async_set(PRIMARY, "24.2")
    assert companion(hass, PRIMARY) is None


async def test_known_device_id_refuses_mismatch_and_ambiguous_pairs(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    config_entry = MockConfigEntry(domain="mqtt")
    config_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    a, b = [devices.async_get_or_create(config_entry_id=config_entry.entry_id, identifiers={("mqtt", x)})
            for x in ("bridge-a", "bridge-b")]
    reg = er.async_get(hass)
    def register(eid, device, suffix, platform="mqtt"):
        return reg.async_get_or_create("sensor", platform, suffix, config_entry=config_entry,
                                       suggested_object_id=eid.removeprefix("sensor."), device_id=device.id)
    other = register(SECOND, b, "wrong")
    hass.states.async_set(other.entity_id, "70", {"unit_of_measurement": "°C"})
    hass.states.async_set(PRIMARY, "19")
    assert companion(hass, PRIMARY) is None  # name is not allowed to override a known other device
    first = register(PRIMARY, a, "r5t")
    hass.states.async_set(first.entity_id, "19")
    assert companion(hass, first.entity_id) is None
    actual = register("sensor.bridge_a_2nd_domestic_hot_water_temperature", a, "right")
    assert companion(hass, first.entity_id) is None  # registered, but no current state
    hass.states.async_set(actual.entity_id, "47.6", {"unit_of_measurement": "°C"})
    assert companion(hass, first.entity_id)["temp_c"] == 47.6
    another = register("sensor.clone_2nd_domestic_hot_water_temperature", a, "ambiguous")
    hass.states.async_set(another.entity_id, "40", {"unit_of_measurement": "°C"})
    assert companion(hass, first.entity_id) is None

@pytest.mark.parametrize(("code", "allowed"), [
    (" etvx12s23ej6v ", True), ("ETVX12S18EJ6V", False), ("EPRA12EAV3", False),
    ("unknown", False), ("unavailable", False), ("", False), (None, False),
])
async def test_v2_layout_from_exact_sibling_only(hass, code, allowed):
    hass.states.async_set(PRIMARY, "18.8")
    hass.states.async_set("sensor.other_unit_model", "ETVX12S23EJ6V")
    if code is not None:
        hass.states.async_set("sensor.espaltherma_unit_model", code)
    assert documented_layout(hass, PRIMARY) is allowed
    assert not documented_layout(hass, "sensor.missing")
    assert not documented_layout(hass, "sensor.other_unit_model")
    hass.states.async_set(PRIMARY, "unavailable", {"Unit model": "ETVX12S23EJ6V"})
    assert not documented_layout(hass, PRIMARY)


async def test_v2_layout_rejects_mismatched_registered_bridge(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    config_entry = MockConfigEntry(domain="mqtt")
    config_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    a, b = [devices.async_get_or_create(config_entry_id=config_entry.entry_id, identifiers={("mqtt", x)})
            for x in ("bridge-a", "bridge-b")]
    reg = er.async_get(hass)
    for eid, device, suffix in ((PRIMARY, a, "r5t"), ("sensor.espaltherma_unit_model", b, "model")):
        reg.async_get_or_create("sensor", "mqtt", suffix, config_entry=config_entry,
                                suggested_object_id=eid.removeprefix("sensor."), device_id=device.id)
    hass.states.async_set(PRIMARY, "18.8")
    hass.states.async_set("sensor.espaltherma_unit_model", "ETVX12S23EJ6V")
    assert not documented_layout(hass, PRIMARY)
    reg.async_update_entity("sensor.espaltherma_unit_model", device_id=a.id)
    assert documented_layout(hass, PRIMARY)
    reg.async_update_entity("sensor.espaltherma_unit_model", disabled_by=er.RegistryEntryDisabler.USER)
    assert not documented_layout(hass, PRIMARY)
