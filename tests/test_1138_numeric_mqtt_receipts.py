"""Hybrid phase receipts through Home Assistant MQTT discovery."""
from __future__ import annotations

import json
import time

import pytest
from homeassistant.components.mqtt.client import MQTT
from homeassistant.components.mqtt.models import DATA_MQTT
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message

from custom_components.daikin_cycle_ml.engine.p1p2 import resolve
from tests.test_995_measured_hybrid_activity import _coordinator


@pytest.fixture
async def mqtt_discovery(hass, mqtt_mock_entry, mock_hass_config, monkeypatch):
    """Use discovery/receipt processing without the mocked connection's keepalive loop."""
    monkeypatch.setattr(MQTT, "_async_start_misc_periodic", lambda _self: None)
    yield await mqtt_mock_entry()
    (entry,) = hass.config_entries.async_entries("mqtt")
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize("retained", [False, True])
async def test_numeric_only_compressor_repeated_receipts(hass, mqtt_discovery, retained):
    """The supported frequency-only route keeps verified same-bridge activity."""
    routes = {
        "compressor_hz": ("sensor", "M", "Compressor_RPM", "20"),
        "gasboiler_active": ("binary_sensor", "S", "Gasboiler_Active", "0"),
        "defrost": ("binary_sensor", "S", "Defrost_Active", "0"),
        "op_heating": ("binary_sensor", "S", "Climate_Heating", "1"),
    }
    registry = er.async_get(hass)
    topics, mapping = {}, {}
    for role, (domain, category, key, _) in routes.items():
        uid = f"Demo_A_{category}1_{key}_1"
        topic = topics[role] = f"P1P2/P/Demo/A/{category}/1/{key}"
        documented_device = {
            "ids": ["Demo_A_Mode"], "name": "Demo Mode",
            "mf": "Home-CliCK", "mdl": "P1P2MQTT_bridge",
        }
        options = {"unit_of_meas": "Hz", "stat_cla": "measurement"} if domain == "sensor" else {
            "pl_on": 1, "pl_off": 0,
        }
        async_fire_mqtt_message(hass, f"homeassistant/{domain}/A/{uid}/config", json.dumps({
            "name": key, "uniq_id": uid, "stat_t": topic, "dev": documented_device,
            **options,
        }))
        await hass.async_block_till_done()
        mapping[role] = registry.async_get_entity_id(domain, "mqtt", uid)
        assert mapping[role] is not None

    coordinator = _coordinator(hass)
    coordinator._hybrid_mqtt_started = time.monotonic()
    report_times = {}
    now = (int(time.time() // 86400) + 1) * 86400 + 120
    for step in (0, 30, 60):
        for role, (_, _, _, payload) in routes.items():
            async_fire_mqtt_message(hass, topics[role], payload, retain=retained)
        await hass.async_block_till_done()

        if not report_times:
            report_times = {
                role: hass.states.get(eid).last_reported for role, eid in mapping.items()
            }
        else:
            assert report_times == {
                role: hass.states.get(eid).last_reported for role, eid in mapping.items()
            }
        for role, eid in mapping.items():
            debug = hass.data[DATA_MQTT].debug_info_entities[eid]
            assert debug["subscriptions"][topics[role]]["messages"][-1].retain is retained

        def state(eid):
            return hass.states.get(eid).state

        sample = resolve(mapping, state)
        assert sample.values["compressor_hz"] == 20
        assert sample.values["gasboiler_active"] == "OFF"
        assert sample.values["defrost"] == "OFF"
        await coordinator._tick_hybrid_activity(sample, mapping, now + step)

    evidence = coordinator._source_resolution["hybrid_phase_evidence"]
    totals = coordinator._hybrid_activity.summary()
    if retained:
        assert evidence["phase"] == "unknown_s"
        assert not evidence["compressor_verified"]
        assert totals["compressor_s"] is None
        assert totals["compressor_starts"] is None
    else:
        assert evidence["phase"] == "heat_pump_only_s", evidence
        assert evidence["roles"]["compressor_hz"]["source"] == "exact_mqtt_receipt"
        assert totals["compressor_s"] == 60
        assert totals["phases"]["heat_pump_only_s"] == 60
        assert totals["compressor_starts"] == 0
