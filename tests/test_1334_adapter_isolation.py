"""Model and actuator identity belong to the selected installation."""
from types import SimpleNamespace

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.native_provider import Blocked, resolve


def _device(hass, backend, name):
    config = MockConfigEntry(domain=backend)
    config.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config.entry_id, identifiers={(backend, name)},
    )
    return config, device


def _role(hass, owner, domain, name, key=None, state="1", **attrs):
    config, device = owner
    row = er.async_get(hass).async_get_or_create(
        domain, config.domain, name, suggested_object_id=name, translation_key=key,
        config_entry=config, device_id=device.id,
    )
    hass.states.async_set(row.entity_id, state, attrs)
    return row.entity_id


async def test_mixed_models_and_foreign_actuators_never_enter_native_route(hass):
    bridge_a = _device(hass, "mqtt", "bridge-a")
    bridge_b = _device(hass, "mqtt", "bridge-b")
    cloud = _device(hass, "daikin_onecta", "other-pump")
    source = _role(hass, bridge_a, "sensor", "bridge0_lwt_lwt_setpoint", state="35")
    wrong_target = _role(hass, bridge_b, "climate", "bridge0_lwt_deviation_heating",
                         state="heat", temperature_unit="°C", min_temp=-5, max_temp=5, target_temp_step=1)
    wrong_feedback = _role(hass, bridge_b, "sensor", "bridge0_lwt_deviation_heating",
                           unit_of_measurement="K")
    budget = _role(hass, bridge_b, "number", "bridge0_bridge_write_budget", state="100")
    _role(hass, cloud, "sensor", "foreign_unit_model", state="EVLQ08CV3")
    offset = _role(hass, cloud, "number", "foreign_offset", "leaving_water_offset",
                   device_class="temperature_delta", min=-5, max=5, step=1)
    feedback = _role(hass, cloud, "sensor", "foreign_offset_feedback", "leaving_water_offset_feedback",
                     unit_of_measurement="K")
    entry = MockConfigEntry(domain=DOMAIN, data={
        "source_type": "p1p2", "p1p2_prefix": "bridge0_", "p1p2_map": {"lw_setpoint": source},
        "model": "epra12eav3",
    })
    entry.add_to_hass(hass)
    scoped = bs.controls_cached(hass, entry)
    assert scoped["onecta"] == {} and scoped["p1p2"] == {}
    assert scoped["p1p2_writes"]["kind"] == "full_electric"
    assert scoped["p1p2_writes"]["quiet_mode"] == scoped["p1p2_writes"]["field_settings"] == "no"

    # Even a stale discovery payload containing both foreign roles cannot
    # authorize resolution for this entry. No equipment service runs here.
    unsafe = {
        "p1p2": {"lwt_offset": wrong_target, "write_budget": budget},
        "onecta": {"lwt_offset": offset}, "unit_control": {"setpoint_mode": "weather_dependent"},
        "p1p2_writes": {"lwt_offset": "yes"},
    }
    hass.states.async_set("sensor.entry_cycle", "idle", {"controls": unsafe})
    cycle = hass.states.get("sensor.entry_cycle")
    rt = SimpleNamespace(hass=hass, entry=entry)
    for backend, target, readback in (
        ("p1p2", wrong_target, wrong_feedback), ("onecta", offset, feedback),
    ):
        with pytest.raises(Blocked, match="unverified_installation_pair"):
            resolve(rt, backend, target, readback, cycle)

    # Move the exact selected telemetry identity, then re-read the capability.
    er.async_get(hass).async_update_entity(
        source, config_entry_id=bridge_b[0].entry_id, device_id=bridge_b[1].id,
    )
    selected = bs.controls_cached(hass, entry)
    assert selected["p1p2"]["lwt_offset"] == wrong_target
    assert resolve(rt, "p1p2", wrong_target, wrong_feedback, cycle).feedback.entity == wrong_feedback


async def test_scoped_discovery_rejects_entity_with_wrong_integration_owner(hass):
    cloud = _device(hass, "daikin_onecta", "correct-cloud")
    primary = _role(hass, cloud, "sensor", "selected_telemetry")
    target = _role(hass, cloud, "number", "correct_offset", "leaving_water_offset")
    entry = MockConfigEntry(domain=DOMAIN, data={"source_type": "monolithic", "source_sensor": primary})
    entry.add_to_hass(hass)
    assert bs.controls_cached(hass, entry)["onecta"]["lwt_offset"] == target
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    er.async_get(hass).async_update_entity(target, config_entry_id=mqtt.entry_id)
    assert bs.installation_entity_identity(hass, target, "daikin_onecta") is None
    assert bs.controls_cached(hass, entry)["onecta"] == {}


def test_onecta_room_only_has_no_water_side_control(hass):
    result = bs.unit_control(hass, {"onecta": {"room_climate": "climate.room"}})
    assert result == {"source": "onecta", "control_method": "room_thermostat",
                      "setpoint_mode": None, "trim": "room_thermostat"}


def test_legacy_model_inspection_handles_no_model_and_skips_unavailable(hass):
    hass.states.async_set("sensor.not_a_model", "online")
    hass.states.async_set("sensor.bridge_unit_model", "unavailable")
    assert bs._unit_model(hass) == ""
    assert bs.p1p2_write_support(hass, None)["kind"] == "unknown"
