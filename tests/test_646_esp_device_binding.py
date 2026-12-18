"""Replay two ESPAltherma installations with real HA registries and fixture states."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import blueprint_support as bs, control, planner_automation as planner
from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.helpers import device_registry as dr, entity_registry as er

FIX = Path(__file__).parent / "fixtures" / "states"


@pytest.mark.parametrize("order", ["ab", "ba"])
async def test_selected_device_is_rechecked_before_use(hass, order, freezer, monkeypatch):
    registry = er.async_get(hass)
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    source = json.loads((FIX / "espaltherma_v2_etvx12s23.json").read_text())
    target = json.loads((FIX / "espaltherma_v2_hot_water_target.json").read_text())
    devices = {}
    for name in order:
        device = devices[name] = dr.async_get(hass).async_get_or_create(
            config_entry_id=mqtt.entry_id, identifiers={("mqtt", name)})
        for domain, role, value, attrs in [
            ("sensor", "flow", "15", {}), ("number", "lwt_target", "33", {}),
            ("number", "power_limit", "5", {}), ("number", "dhw_target", target["state"], target["attributes"]),
        ]:
            key = f"espaltherma_{name}_{role}"
            ent = registry.async_get_or_create(domain, "mqtt", key, config_entry=mqtt, suggested_object_id=key, device_id=device.id)
            hass.states.async_set(ent.entity_id, value, attrs)

    src = registry.async_get_or_create("sensor", "mqtt", "althermasensors", config_entry=mqtt, suggested_object_id="althermasensors", device_id=devices["b"].id)
    hass.states.async_set(src.entity_id, source["state"], source["attributes"])
    entry = MockConfigEntry(domain=DOMAIN, data={"source_type": "auto", "individual_prefix": "sensor.espaltherma_b_"})
    entry.add_to_hass(hass)
    snap = SimpleNamespace(source_entity_ids=(src.entity_id,))
    entry.runtime_data = SimpleNamespace(data=snap, source_type="auto", source_entity=src.entity_id,
                                         individual_prefix=entry.data["individual_prefix"])
    def current():
        return bs.controls_cached(hass, entry)["espaltherma_v2"]

    expected = {role: f"number.espaltherma_b_{role}" for role in ("power_limit", "lwt_target", "dhw_target")}
    registry.async_get_or_create("number", "template", "foreign", device_id=devices["b"].id,
                                 suggested_object_id="espaltherma_template_dhw_target")
    assert current() == expected
    own, other = expected["dhw_target"], "number.espaltherma_a_dhw_target"
    attrs = {"configured_entry_id": entry.entry_id, "controls": bs.controls_cached(hass, entry)}
    hass.states.async_set("sensor.cycle", "running", attrs)
    cycle = hass.states.get("sensor.cycle")
    def draft():
        return planner._target(hass, {entry.entry_id: cycle}, cycle, "smart_hot_water")

    assert draft() == ("target", own)
    for bp in ("smart_hot_water", "solar_boost"):
        assert control._target(bp, {}, attrs["controls"]) == own
    assert control._target("damped_lwt_comfort_trim", {}, attrs["controls"]) is None
    hass.states.async_set(own, "unavailable")
    assert "dhw_target" not in current() and draft() is None
    hass.states.async_set(own, target["state"], target["attributes"])
    assert current() == expected
    duplicate = registry.async_get_or_create("number", "mqtt", "second", config_entry=mqtt, suggested_object_id="espaltherma_b_second_dhw_target",
                                             device_id=devices["b"].id)
    assert "dhw_target" not in current() and draft() is None
    registry.async_update_entity(duplicate.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    assert current() == expected
    registry.async_update_entity(own, device_id=devices["a"].id)
    assert "dhw_target" not in current() and draft() is None
    registry.async_update_entity(own, device_id=devices["b"].id)

    # The cycle sensor still carries B. Reject stale or forged controls at point of use.
    info = {"enabled": True, "blueprint": "smart_hot_water", "source_entry_id": entry.entry_id,
            "inputs": {"control_entity": other, "method": "target", "strategy": "extra", "run_mode": "act"},
            "source_controls": attrs["controls"], "control_sensor": "sensor.gate"}
    monkeypatch.setattr(control, "discover_instances", lambda _: {"automation.tank": info})
    hass.states.async_set("sensor.gate", "ready", {"act_gate": {"automation.tank": {"allowed": True}}})
    tracker = SimpleNamespace(entry_id=entry.entry_id, coordinator=entry.runtime_data)
    data = {"automation": "automation.tank", "blueprint": "smart_hot_water", "method": "target",
            "entity": other, "operation": "start", "new": 55}
    assert not control._dhw_authorized(hass, tracker, data)
    data["entity"] = info["inputs"]["control_entity"] = own
    assert control._dhw_authorized(hass, tracker, data)
    snap.source_entity_ids = ("sensor.espaltherma_b_flow",)
    assert current() == expected
    hass.config_entries.async_update_entry(entry, data={**entry.data, "individual_prefix": "sensor.espaltherma_a_"})
    assert not current() and draft() is None
    entry.runtime_data.individual_prefix = entry.data["individual_prefix"]
    assert not current()  # The old source IDs are still in the snapshot.
    snap.source_entity_ids = ("sensor.espaltherma_a_flow",)
    assert current()["dhw_target"] == other and draft() is None
    assert not control._dhw_authorized(hass, tracker, data)
    registry.async_get_or_create("sensor", "mqtt", "mixed", config_entry=mqtt, suggested_object_id="espaltherma_a_foreign",
                                 device_id=devices["b"].id)
    for ids in [(), ("sensor.espaltherma_a_missing",), ("sensor.espaltherma_a_flow", "sensor.espaltherma_a_foreign")]:
        snap.source_entity_ids = ids
        assert not current()
    snap.source_entity_ids = ("sensor.espaltherma_a_flow",)
    hass.states.async_set(snap.source_entity_ids[0], "unknown")
    assert not current()
    hass.states.async_set(snap.source_entity_ids[0], "15")
    assert current()["dhw_target"] == other
    for name in order:
        eid = f"espaltherma_{name}_powerful"
        registry.async_get_or_create("switch", "mqtt", eid, config_entry=mqtt, suggested_object_id=eid, device_id=devices[name].id)
        hass.states.async_set(f"switch.{eid}", "off")
    data.update(method="switch", new="on")
    info["inputs"]["method"] = "switch"
    for name in order:
        data["entity"] = info["inputs"]["control_entity"] = f"switch.espaltherma_{name}_powerful"
        assert control._dhw_authorized(hass, tracker, data) == (name == "a")
    freezer.tick(301)
    assert not current()
