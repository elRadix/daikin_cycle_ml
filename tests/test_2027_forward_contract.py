"""Home Assistant 2027 forward API contracts, with genuine registry/state objects."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import sensor as sensor_mod
from custom_components.daikin_cycle_ml.coordinator import room_setpoint_from_entity
from tests.test_entity_registry_integration import _setup_integration

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "daikin_cycle_ml"


@pytest.fixture
def hass(recorder_db_url, hass):
    """Allocate the Recorder URL before the repo's autouse HA fixture."""
    return hass


def test_forward_api_contract():
    for path in ROOT.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                name = node.func.attr
                if name in {"async_show_form", "async_show_menu", "async_show_progress", "async_external_step"}:
                    assert any(k.arg == "step_id" for k in node.keywords), path
                if name == "async_get_or_create":
                    assert not any(k.arg == "via_device" for k in node.keywords), path
                if name in {"async_publish", "publish"} and isinstance(node.func.value, ast.Name) and node.func.value.id == "mqtt":
                    assert not any(k.arg in {"qos", "retain"} and isinstance(k.value, ast.Constant)
                                   and k.value.value is None for k in node.keywords), path
            if isinstance(node, ast.Attribute):
                assert node.attr != "show_advanced_options", path
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("homeassistant.components."):
                assert not any(a.name.startswith(("ATTR_", "SERVICE_", "DEVICE_CLASS_", "STATE_CLASS_", "HVAC_", "SUPPORT_"))
                               for a in node.names), path
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute):
                assert node.value.attr not in {"device_info", "_attr_device_info"}, path
            if path.name == "repairs.py" and isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
                assert node.attr != "issue_id", path


@pytest.mark.parametrize(("system", "attributes", "expected"), [
    (METRIC_SYSTEM, {"temperature": 68, "temperature_unit": "°F"}, 20),
    (US_CUSTOMARY_SYSTEM, {"temperature": 20, "temperature_unit": "°C"}, 20),
    (US_CUSTOMARY_SYSTEM, {"temperature": 68}, 20),
    (METRIC_SYSTEM, {"temperature": 20}, 20),
    (METRIC_SYSTEM, {"temperature": 20, "temperature_unit": "K"}, None),
    (METRIC_SYSTEM, {"temperature": 20, "temperature_unit": None}, None),
])
async def test_explicit_climate_temperature_units(hass, system, attributes, expected):
    hass.config.units = system
    hass.states.async_set("climate.test_room", "heat", attributes)
    assert room_setpoint_from_entity(hass, "climate.test_room") == expected


async def test_modern_registry_two_sources(hass):
    devices, registry = dr.async_get(hass), er.async_get(hass)
    sources = []
    for label in ("one", "two"):
        entry = MockConfigEntry(domain="mqtt", title="Same heat pump model")
        entry.add_to_hass(hass)
        device = devices.async_get_or_create(config_entry_id=entry.entry_id,
                                            identifiers={("mqtt", label)}, name="Same heat pump")
        row = registry.async_get_or_create("sensor", "mqtt", label, config_entry=entry,
                                           device_id=device.id)
        sources.append((entry, device, row))
    (first, one, first_row), (second, two, second_row) = sources
    assert one.id != two.id
    assert first_row.device_id == one.id and second_row.device_id == two.id
    assert first_row.config_entry_id == first.entry_id and second_row.config_entry_id == second.entry_id
    from types import SimpleNamespace
    from custom_components.daikin_cycle_ml.blueprint_support import installation_source_identity
    for config, device, row in sources:
        selected = SimpleNamespace(data={"source_sensor": row.entity_id}, options={})
        assert installation_source_identity(hass, selected) == (device.id, config.entry_id)


@pytest.mark.expected_lingering_timers(True)
@pytest.mark.expected_lingering_tasks(True)
async def test_entity_rename_preserves_registry_and_history(recorder_mock, hass, monkeypatch):
    from datetime import timedelta
    from homeassistant.components.recorder.history import get_significant_states
    from homeassistant.util import dt as dt_util

    entry, coordinator = await _setup_integration(hass, monkeypatch)
    registry = er.async_get(hass)
    component = hass.data[DATA_INSTANCES]["sensor"]
    old_id = "sensor.daikin_cycle_ml_cycles_today"
    new_id = "sensor.renamed_dcm_cycles"
    old_row = registry.async_get(old_id)
    old_entity = component.get_entity(old_id)
    value = [1]
    monkeypatch.setattr(sensor_mod.DaikinCycleMLSensor, "native_value",
                        property(lambda self: value[0] if self._key == "cycles_today" else None))
    start = dt_util.utcnow() - timedelta(seconds=2)
    old_entity.async_write_ha_state()
    await recorder_mock.async_block_till_done()
    registry.async_update_entity(old_id, new_entity_id=new_id)
    await hass.async_block_till_done()
    new_entity = component.get_entity(new_id)
    assert new_entity is not None
    if hasattr(Entity, "async_entity_id_changed"):
        assert new_entity is old_entity
    assert new_entity.coordinator is coordinator
    new_row = registry.async_get(new_id)
    assert (new_row.id, new_row.unique_id, new_row.device_id, new_row.config_entry_id) == (
        old_row.id, old_row.unique_id, old_row.device_id, entry.entry_id)
    assert registry.async_get(old_id) is None
    value[0] = 2
    new_entity.async_write_ha_state()
    await recorder_mock.async_block_till_done()
    history = await hass.async_add_executor_job(
        get_significant_states, hass, start, dt_util.utcnow() + timedelta(seconds=1), [old_id, new_id])
    assert {"1", "2"} <= {state.state for rows in history.values() for state in rows}


@pytest.mark.parametrize(("system", "attributes", "expected"), [
    (METRIC_SYSTEM, {}, True),
    (METRIC_SYSTEM, {"temperature_unit": "°C"}, True),
    (METRIC_SYSTEM, {"temperature_unit": "°F"}, False),
    (METRIC_SYSTEM, {"temperature_unit": None}, False),
    (US_CUSTOMARY_SYSTEM, {"temperature_unit": "°C"}, False),
    (US_CUSTOMARY_SYSTEM, {"temperature_unit": "°F"}, False),
])
async def test_dhw_and_bridge_writes_fail_closed_on_unverified_units(hass, system, attributes, expected):
    from custom_components.daikin_cycle_ml.dhw_target import _limits
    from custom_components.daikin_cycle_ml.native_p1p2 import live_offset
    from custom_components.daikin_cycle_ml.native_provider import Blocked

    hass.config.units = system
    hass.states.async_set("water_heater.test_dhw", "heat_pump",
                          {"min_temp": 40, "max_temp": 60, "target_temp_step": 1, **attributes})
    state = hass.states.get("water_heater.test_dhw")
    assert (_limits(hass, "onecta", state) is not None) == expected
    hass.states.async_set("climate.test_bridge", "heat", attributes)
    if expected:
        assert live_offset(hass, "climate.test_bridge").entity_id == "climate.test_bridge"
    else:
        with pytest.raises(Blocked):
            live_offset(hass, "climate.test_bridge")
