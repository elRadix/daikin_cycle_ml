"""Registry metadata describes a linked MQTT device, not physical equipment."""
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.diagnostics import _p1p2_discovery
from custom_components.daikin_cycle_ml.engine.p1p2 import role_entity_prefix


def _device(hass, token, *, version="0.9.58rc34", manufacturer="Home-CliCK",
            model="P1P2MQTT_bridge", domain="mqtt"):
    cfg = MockConfigEntry(domain="mqtt")
    cfg.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=cfg.entry_id, identifiers={(domain, token)}, sw_version=version,
        manufacturer=manufacturer, model=model,
    )
    return cfg, device


def _anchor(hass, cfg, device, entity, *, platform="mqtt"):
    domain, obj = entity.split(".")
    return er.async_get(hass).async_get_or_create(
        domain, platform, entity, config_entry=cfg, suggested_object_id=obj, device_id=device.id if device else None,
    ).entity_id


def _resolution(prefix, rpm, defrost=None):
    mapping = {"compressor_hz": rpm}
    if defrost:
        mapping["defrost"] = defrost
    return {"prefix": prefix, "mapping": mapping, "telemetry": {"role_status": dict.fromkeys(mapping, "valid")}}


def _unknown(reason):
    return {"status": "unknown", "reported_sw_version": None, "reason": reason}


@pytest.mark.asyncio
async def test_selected_registry_device_and_conflicting_anchors(hass):
    cfg_a, a = _device(hass, "unit-a")
    cfg_b, b = _device(hass, "unit-b", version="0.9.59rc14")
    arpm = _anchor(hass, cfg_a, a, "sensor.bridge_a_mode_compressor_rpm")
    brpm = _anchor(hass, cfg_b, b, "sensor.bridge_b_mode_compressor_rpm")
    ade = _anchor(hass, cfg_a, a, "binary_sensor.bridge_a_mode_defrost_active")
    bde = _anchor(hass, cfg_b, b, "binary_sensor.bridge_b_mode_defrost_active")
    for prefix, rpm, defrost, version in (
        ("bridge_a_", arpm, ade, "0.9.58rc34"),
        ("bridge_b_", brpm, bde, "0.9.59rc14"),
        ("bridge_a_", arpm, ade, "0.9.58rc34"),
    ):
        result = _p1p2_discovery(hass, _resolution(prefix, rpm, defrost))
        assert result == {"status": "reported", "reported_sw_version": version, "reason": None}
    assert _p1p2_discovery(hass, _resolution("bridge_a_", arpm, bde)) == _unknown("ambiguous_binding")
    er.async_get(hass).async_remove(ade)
    conflicting = _anchor(hass, cfg_b, b, "binary_sensor.bridge_a_mode_defrost_active")
    assert _p1p2_discovery(hass, _resolution("bridge_a_", arpm, conflicting)) == _unknown("ambiguous_binding")
    assert _p1p2_discovery(hass, _resolution(None, arpm)) == _unknown("ambiguous_binding")
    assert _p1p2_discovery(hass, _resolution("bridge_a_", 7)) == _unknown("ambiguous_binding")


@pytest.mark.asyncio
async def test_missing_and_disabled_registry_records_are_unknown(hass):
    cfg, a = _device(hass, "unit-a")
    absent = "sensor.absent_mode_compressor_rpm"
    assert _p1p2_discovery(hass, {}) == _unknown("not_checked")
    assert _p1p2_discovery(hass, {"telemetry": {}}) == _unknown("not_checked")
    assert _p1p2_discovery(hass, {"mapping": {}, "telemetry": {"role_status": {}}}) == _unknown("no_valid_anchors")
    data = _resolution("absent_", absent)
    assert _p1p2_discovery(hass, data) == _unknown("unverified_metadata")
    data["telemetry"]["role_status"]["compressor_hz"] = "unavailable"
    assert _p1p2_discovery(hass, data) == _unknown("no_valid_anchors")
    unbound = _anchor(hass, cfg, None, "sensor.unbound_mode_compressor_rpm")
    assert _p1p2_discovery(hass, _resolution("unbound_", unbound)) == _unknown("unverified_metadata")
    foreign = _anchor(hass, cfg, a, "sensor.foreign_mode_compressor_rpm", platform="template")
    assert _p1p2_discovery(hass, _resolution("foreign_", foreign)) == _unknown("unverified_metadata")
    rpm = _anchor(hass, cfg, a, "sensor.mode_compressor_rpm")
    data = _resolution("", rpm)
    assert _p1p2_discovery(hass, data)["reported_sw_version"] == "0.9.58rc34"
    reg = er.async_get(hass)
    devs = dr.async_get(hass)
    reg.async_update_entity(rpm, disabled_by=er.RegistryEntryDisabler.USER)
    assert _p1p2_discovery(hass, data) == _unknown("unverified_metadata")
    reg.async_update_entity(rpm, disabled_by=None)
    devs.async_update_device(a.id, disabled_by=dr.DeviceEntryDisabler.USER)
    assert _p1p2_discovery(hass, data) == _unknown("unverified_metadata")
    devs.async_update_device(a.id, disabled_by=None)
    with patch.object(devs, "async_get", return_value=None):
        assert _p1p2_discovery(hass, data) == _unknown("unverified_metadata")


@pytest.mark.asyncio
async def test_child_registry_device_does_not_inherit_bridge_firmware(hass):
    cfg, parent = _device(hass, "physical-bridge")
    registry = dr.async_get(hass)
    create_child = getattr(registry, "async_get_or_create_child", None)
    eid = "sensor.bridge_mode_compressor_rpm"
    if create_child is not None:
        child = create_child(
            config_entry_id=cfg.entry_id,
            identifiers={("mqtt", "linked-child")},
            parent_device_id=parent.id,
        )
        rpm = _anchor(hass, cfg, child, eid)
        assert _p1p2_discovery(hass, _resolution("bridge_", rpm)) == _unknown("unverified_metadata")
    else:
        rpm = _anchor(hass, cfg, parent, eid)
        # Older HA registries have no ChildDeviceEntry; it exposes no version.
        with patch.object(registry, "async_get", return_value=SimpleNamespace(disabled=False)):
            assert _p1p2_discovery(hass, _resolution("bridge_", rpm)) == _unknown("unverified_metadata")


@pytest.mark.asyncio
@pytest.mark.parametrize(("changes", "reason"), [
    ({"manufacturer": "Different"}, "unverified_metadata"),
    ({"model": "Generic bridge"}, "unverified_metadata"),
    ({"domain": "other"}, "unverified_metadata"),
    ({"version": "0.9.58rc34 extra/device/identity"}, "version_not_reported"),
    ({"version": None}, "version_not_reported"),
])
async def test_unverified_metadata_is_never_exported(hass, changes, reason):
    cfg, a = _device(hass, "bad-metadata", **changes)
    rpm = _anchor(hass, cfg, a, "sensor.bridge_mode_compressor_rpm")
    assert _p1p2_discovery(hass, _resolution("bridge_", rpm)) == _unknown(reason)


def test_native_role_and_domain_matching():
    assert role_entity_prefix("unsupported", "sensor.any") is None
    assert role_entity_prefix("defrost", "sensor.mode_defrost_active") is None
    assert role_entity_prefix("defrost", "binary_sensor.unrelated") is None
    assert role_entity_prefix("defrost", "binary_sensor.mode_defrost_active") == ""


@pytest.mark.asyncio
async def test_native_export_reports_only_bridge_discovery_metadata(hass):
    from custom_components.daikin_cycle_ml import async_setup_entry
    from custom_components.daikin_cycle_ml.diagnostics import async_get_config_entry_diagnostics
    from custom_components.daikin_cycle_ml.engine.p1p2 import detect
    from tests.test_512_p1p2_e2e import FIX, _entry, _load, _teardown

    dump = json.loads((FIX / "epra12eav3_bridge0.json").read_text(encoding="utf-8"))["states"]
    cfg, a = _device(hass, "fixture-bridge")
    known = detect(dump).mapping
    for role in ("compressor_hz", "compressor_on", "defrost"):
        if role in known:
            assert _anchor(hass, cfg, a, known[role]) == known[role]
    _load(hass, "epra12eav3_bridge0")
    entry = _entry(hass, "p1p2_advertised_discovery", "epra12eav3")
    try:
        assert await async_setup_entry(hass, entry)
        coord = entry.runtime_data
        await coord.async_refresh()
        exported = await async_get_config_entry_diagnostics(hass, entry)
        assert exported["source"]["available"] is True
        assert exported["source"]["mapped"] == len(known)
        assert exported["source"]["read"] == exported["source_resolution"]["read"] > 0
        assert exported["source"]["configured_mapped"] == 0
        assert exported["source_resolution"]["bridge_discovery"] == {
            "status": "reported", "reported_sw_version": "0.9.58rc34", "reason": None,
        }
        assert "bridge_discovery" not in coord._source_resolution
    finally:
        await _teardown(hass, entry)
