"""Real HA MQTT discovery suppresses state writes for unchanged control values."""
from __future__ import annotations

import json

from homeassistant.components.mqtt.client import MQTT
from homeassistant.components.mqtt.models import DATA_MQTT
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message


async def test_same_value_offset_and_budget_mqtt_receipts_are_not_state_updates(
    hass, mqtt_mock_entry, mock_hass_config, monkeypatch, freezer,
):
    """The receipt is fresh, not the state timestamp; don't manufacture evidence."""
    monkeypatch.setattr(MQTT, "_async_start_misc_periodic", lambda _self: None)
    await mqtt_mock_entry()
    try:
        registry = er.async_get(hass)
        roles = (
            ("sensor", "0", "Deviation_Heating", "LWT", "0", {"unit_of_meas": "°C"}),
            ("number", "8", "Write_Budget", "Bridge", "95", {"cmd_t": "fixture/write", "min": 0, "max": 255}),
        )
        for domain, category, key, device, value, options in roles:
            uid = f"P1P2MQTT_fixture_S{category}_{key}_{category}"
            topic = f"P1P2/P/P1P2MQTT/fixture/S/{category}/{key}"
            config = {
                "name": key, "uniq_id": uid, "stat_t": topic,
                "dev": {"ids": [f"fixture_{device}"], "name": f"fixture_{device}",
                        "mf": "Home-CliCK", "mdl": "P1P2MQTT_bridge"},
                **options,
            }
            async_fire_mqtt_message(hass, f"homeassistant/{domain}/fixture/{uid}/config", json.dumps(config))
            await hass.async_block_till_done()
            eid = registry.async_get_entity_id(domain, "mqtt", uid)
            assert eid is not None
            async_fire_mqtt_message(hass, topic, value)
            await hass.async_block_till_done()
            original = hass.states.get(eid).last_reported
            buffer = hass.data[DATA_MQTT].debug_info_entities[eid]["subscriptions"][topic]["messages"]
            first = buffer[-1]
            freezer.tick(5)
            async_fire_mqtt_message(hass, topic, value)
            await hass.async_block_till_done()
            assert buffer[-1] is not first and buffer[-1].retain is False
            assert buffer[-1].payload == value
            assert hass.states.get(eid).last_reported == original
    finally:
        (entry,) = hass.config_entries.async_entries("mqtt")
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
