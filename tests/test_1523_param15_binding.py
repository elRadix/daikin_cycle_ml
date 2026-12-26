"""Regression for actual rc34 discovery shape: Mode and Param15 subdevices.

Reference: Arnold-n/P1P2MQTT#312 (comment 6875048247); firmware discovery
and parameter routing at 56fa520da628e480125ab091a955b59ac53c95c3.
Names are illustrative; canonical discovery IDs and state topics are the authority.
"""
from __future__ import annotations

import builtins
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from custom_components.daikin_cycle_ml import defrost_capture
from custom_components.daikin_cycle_ml.const import SOURCE_TYPE_P1P2
from custom_components.daikin_cycle_ml.p1p2_mqtt_receipts import verified_param15_entity
from homeassistant.components.mqtt.models import DATA_MQTT
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from tests.test_defrost_capture import _inputs

NOW = 1_800_000_000.0


@pytest.fixture
def rc34(hass):
    config = MockConfigEntry(domain="mqtt")
    config.add_to_hass(hass)
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    mode = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("mqtt", "bridge0_Mode")})
    param15 = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("mqtt", "bridge0_15_param")})
    infos = {}

    def add(domain, key, category, device, suffix, object_id, *, bridge="bridge0", src="1", cfg=config):
        uid = f"P1P2MQTT_{bridge}_{category}{src}_{key}_{src}"
        eid = registry.async_get_or_create(domain, "mqtt", uid, config_entry=cfg, device_id=device.id,
                                           suggested_object_id=object_id).entity_id
        body = {"unique_id": uid, "state_topic": f"P1P2/P/P1P2MQTT/{bridge}/{category}/{src}/{key}",
                "payload_on": 1, "payload_off": 0,
                "device": {"manufacturer": "Home-CliCK", "model": "P1P2MQTT_bridge",
                           "identifiers": [bridge + suffix]}}
        infos[eid] = {"discovery_data": {"discovery_payload": body}}
        return eid

    wide = add("binary_sensor", "Defrost_Active", "S", mode, "_Mode", "bridge0_mode_defrost_active")
    phase = add("binary_sensor", "Defrost_Active_param15", "T", param15, "_15_param", "bridge0_15_param_defrost_active")
    compressor = add("sensor", "Compressor_RPM", "M", mode, "_Mode", "bridge0_mode_compressor_rpm")
    heating = add("binary_sensor", "Climate_Heating", "S", mode, "_Mode", "bridge0_mode_climate_heating")
    hass.config.components.add("mqtt")
    hass.data[DATA_MQTT] = SimpleNamespace(debug_info_entities=infos)
    for eid, value in ((wide, "off"), (phase, "on"), (compressor, "20"), (heating, "on")):
        hass.states.async_set(eid, value, timestamp=NOW)
    return SimpleNamespace(config=config, registry=registry, devices=devices, mode=mode, param15=param15,
                           add=add, wide=wide, phase=phase, compressor=compressor, heating=heating, infos=infos)


async def test_real_two_subdevice_phase_through_observation(hass, rc34):
    assert verified_param15_entity(hass, rc34.wide) == rc34.phase
    coord, snap, _, meter = _inputs(NOW)
    coord.hass = hass
    coord.source_type = SOURCE_TYPE_P1P2
    coord._source_resolution = {"mapping": {"defrost": rc34.wide, "compressor_hz": rc34.compressor,
                                          "op_heating": rc34.heating}}
    obs = defrost_capture._observe(coord, snap, None, {}, meter, {})
    assert obs and obs.phase is True and obs.phase_ts == NOW and obs.defrost is False
    # Another bridge can even use the same presentation slug after a rename:
    # its distinct canonical topic/UID cannot be taken as bridge0's phase.
    other = rc34.devices.async_get_or_create(config_entry_id=rc34.config.entry_id,
                                             identifiers={("mqtt", "bridge1_15_param")})
    foreign = rc34.add("binary_sensor", "Defrost_Active_param15", "T", other, "_15_param",
                       "same_visible_name", bridge="bridge1")
    hass.states.async_set(foreign, "on", timestamp=NOW)
    rc34.registry.async_remove(rc34.phase)
    assert verified_param15_entity(hass, rc34.wide) is None
    obs = defrost_capture._observe(coord, snap, None, {}, meter, {})
    assert obs and obs.phase is None and obs.phase_ts is None and obs.defrost is False


@pytest.mark.parametrize("kind", ["wrong_bridge", "wrong_unit", "wrong_src", "same_device", "different_config",
                                  "wrong_stem", "bad_identifiers", "many_identifiers", "bad_token",
                                  "empty_stem", "missing_device", "unregistered_identifier",
                                  "not_in_device_config", "missing_wide_stem", "missing_phase_payload",
                                  "wrong_phase_uid", "disabled_phase", "invalid_wide", "missing_config",
                                  "no_mqtt", "no_infos", "unsupported_import"])
async def test_invalid_partial_binding_is_unknown(hass, rc34, kind, monkeypatch):
    phase, wide = rc34.phase, rc34.wide
    raw = rc34.infos[phase]["discovery_data"]["discovery_payload"]
    if kind in {"wrong_bridge", "wrong_unit", "wrong_src"}:
        # Even canonical discovery with another endpoint cannot impersonate the
        # exact UID sought. The supplied UID remains bridge0/src1 in these conflicts.
        raw["state_topic"] = {"wrong_bridge": "P1P2/P/P1P2MQTT/bridge1/T/1/Defrost_Active_param15",
                             "wrong_unit": "P1P2/P/other/bridge0/T/1/Defrost_Active_param15",
                             "wrong_src": "P1P2/P/P1P2MQTT/bridge0/T/2/Defrost_Active_param15"}[kind]
    elif kind == "same_device":
        rc34.registry.async_update_entity(phase, device_id=rc34.mode.id)
    elif kind == "different_config":
        foreign = MockConfigEntry(domain="mqtt")
        foreign.add_to_hass(hass)
        rc34.registry.async_update_entity(phase, config_entry_id=foreign.entry_id)
    elif kind == "wrong_stem":
        dev = rc34.devices.async_get_or_create(config_entry_id=rc34.config.entry_id,
                                                identifiers={("mqtt", "bridge1_15_param")})
        rc34.registry.async_update_entity(phase, device_id=dev.id)
        raw["device"]["identifiers"] = ["bridge1_15_param"]
    elif kind == "bad_identifiers":
        raw["device"]["identifiers"] = None
    elif kind == "many_identifiers":
        raw["device"]["identifiers"].append("other")
    elif kind == "bad_token":
        raw["device"]["identifiers"] = [5]
    elif kind == "empty_stem":
        raw["device"]["identifiers"] = ["_15_param"]
    elif kind == "missing_device":
        with patch.object(rc34.devices, "async_get", return_value=None):
            assert verified_param15_entity(hass, wide) is None
        return
    elif kind == "unregistered_identifier":
        raw["device"]["identifiers"] = ["fake_15_param"]
    elif kind == "not_in_device_config":
        monkeypatch.setattr(rc34.devices, "async_get", lambda *a: SimpleNamespace(config_entries=set(), identifiers=set()))
    elif kind == "missing_wide_stem":
        rc34.infos[wide]["discovery_data"]["discovery_payload"]["device"]["identifiers"] = ["wrong"]
    elif kind == "missing_phase_payload":
        rc34.infos.pop(phase)
    elif kind == "wrong_phase_uid":
        raw["unique_id"] = "foreign"
    elif kind == "disabled_phase":
        rc34.registry.async_update_entity(phase, disabled_by=er.RegistryEntryDisabler.USER)
    elif kind == "invalid_wide":
        rc34.infos.pop(wide)
    elif kind == "missing_config":
        monkeypatch.setattr(hass.config_entries, "async_get_entry", lambda *a: None)
    elif kind == "no_mqtt":
        hass.config.components.remove("mqtt")
    elif kind == "no_infos":
        hass.data.pop(DATA_MQTT)
    elif kind == "unsupported_import":
        original = builtins.__import__
        def guarded(name, *args, **kwargs):
            if name == "homeassistant.components.mqtt.models":
                raise ImportError("unsupported MQTT backend")
            return original(name, *args, **kwargs)
        monkeypatch.setattr(builtins, "__import__", guarded)
    assert verified_param15_entity(hass, wide) is None


async def test_entity_rename_preserves_discovery_identity(hass, rc34):
    renamed = "binary_sensor.optional_renamed_phase"
    rc34.registry.async_update_entity(rc34.phase, new_entity_id=renamed)
    rc34.infos[renamed] = rc34.infos.pop(rc34.phase)
    assert verified_param15_entity(hass, rc34.wide) == renamed
