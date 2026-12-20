"""Issue #1440: Home Assistant MQTT discovery, with no broker or equipment writes."""
from __future__ import annotations

import json

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.daikin_cycle_ml import const as k
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.engine.espaltherma_v2.slug import make_json_key
from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS
from homeassistant.helpers import entity_registry as er
from tests.test_1138_numeric_mqtt_receipts import mqtt_discovery  # noqa: F401
from tests.test_v2_flap_recovery_e2e import _full_attrs
from tests.test_v2_ha_lifecycle_e2e import _patch_platforms, _teardown

TOPIC = "espaltherma/ATTR"
DISCOVERY = "homeassistant/device/espaltherma/config"


@pytest.mark.parametrize("kind", ["complete", "missing", "retained", "separate", "foreign", "expired", "stop_partial", "stop_retained", "stop_power", "stop_buh"])
async def test_individual_shared_frame(hass, mqtt_discovery, freezer, kind):  # noqa: F811
    freezer.move_to("2026-12-20T14:30:00+00:00")
    entry = MockConfigEntry(domain=k.DOMAIN, data={
        "model": "erga08eav3", k.CONF_SOURCE_TYPE: k.SOURCE_TYPE_INDIVIDUAL,
    })
    entry.add_to_hass(hass)
    coord = DaikinCycleMLCoordinator(hass, entry)
    coord.power_sensor = "sensor.test_heat_pump_meter"
    coord._heat_loss = {"published": True, "ua_w_k": 160}
    coord._stooklijn_cache = {"state": "hold"}  # Existing learned advice.
    coord._stooklijn_cache_ts = 10**12
    frame = {
        **_full_attrs(), k.ATTR_INV_FREQUENCY_RPS: 24,
        k.ATTR_INDOOR_AMBIENT_R1T: 21, k.ATTR_FLOW_SENSOR: 16.8,
        k.V2_STATS_HEAT_KEY: 3.6, k.V2_STATS_KEY: 0.6,
    }
    config = {
        "dev": {"ids": "espaltherma-mqtt-discovery", "name": "ESPAltherma",
                "mf": "Daikin", "mdl": "ERGA08EAV3", "sw_version": "ESPAltherma 2.0.0-beta.38"},
        "o": {"name": "espaltherma-mqtt-discovery", "sw": "2.0.0-beta.38",
              "url": "https://github.com/raomin/ESPAltherma/"},
        "cmps": {}, "stat_t": TOPIC, "qos": 2,
    }
    for role, value in frame.items():
        slug = make_json_key(role)
        uid = f"espaltherma_{slug}"
        field = "value_json['" + role + "']"
        conversion = f" if {field} is not none else None" if role in (k.V2_STATS_HEAT_KEY, k.V2_STATS_KEY) else ""
        template = "{{" + field + conversion + "}}"
        component = {
            "p": "sensor", "name": slug, "uniq_id": uid,
            "def_ent_id": f"sensor.{uid}", "val_tpl": template,
        }
        if isinstance(value, bool):
            frame[role] = "ON" if value else "OFF"
        if kind == "separate" and role == k.ATTR_INLET_WATER_R4T:
            component["stat_t"] = f"{TOPIC}/{slug}"
        config["cmps"][slug] = component
    if kind == "foreign":
        cfg = config.copy()
        key = make_json_key(k.ATTR_INLET_WATER_R4T)
        cfg["dev"] = {**config["dev"], "ids": "other-mqtt-discovery", "name": "Other"}
        cfg["cmps"] = {key: config["cmps"].pop(key)}
        async_fire_mqtt_message(hass, "homeassistant/device/other/config", json.dumps(cfg))
    async_fire_mqtt_message(hass, DISCOVERY, json.dumps(config))
    await hass.async_block_till_done()
    values = {spec["key"]: spec["value_fn"] for spec in SENSOR_DEFS}
    registry = er.async_get(hass)
    flow = registry.async_get_entity_id("sensor", "mqtt", f"espaltherma_{make_json_key(k.ATTR_FLOW_SENSOR)}")
    assert flow is not None
    _patch_platforms(hass)

    async def publish(payload, *, retained=False, meter_w=600):
        async_fire_mqtt_message(hass, TOPIC, json.dumps(payload), retain=retained)
        await hass.async_block_till_done()
        hass.states.async_set(coord.power_sensor, str(meter_w), {"unit_of_measurement": "W"})
        coord.data = await coord._async_update_data()

    try:
        if kind == "separate":
            async_fire_mqtt_message(hass, f"{TOPIC}/{make_json_key(k.ATTR_INLET_WATER_R4T)}", json.dumps(frame))
            await hass.async_block_till_done()
        await publish(frame, retained=kind == "retained")
        stamp = hass.states.get(flow).last_reported
        if kind == "retained":
            assert coord.data.report_hold
            assert values["thermal_power_live"](coord.data, coord) is None
            return
        assert not coord.data.report_hold
        for step in range(1, 7):
            freezer.tick(30)
            payload = {**frame, k.ATTR_INV_FREQUENCY_RPS: 24 + step}
            if kind == "missing":
                del payload[k.ATTR_INLET_WATER_R4T]
            await publish(payload)
            assert hass.states.get(flow).last_reported == stamp
        if kind in {"complete", "expired"} or kind.startswith("stop_"):
            assert not coord.data.report_hold
            assert values["thermal_power_live"](coord.data, coord) == pytest.approx(3.6)
            assert values["building_heat_balance"](coord.data, coord) is not None
            assert values["heating_curve_advice"](coord.data, coord) == "hold"
            assert coord.data.source_entity_ids and "sensor.althermasensors" not in coord.data.source_entity_ids
            previous = dict(coord.energy_snapshot["heating"])
            freezer.tick(121 if kind == "expired" else 30)
            coord.data = await coord._async_update_data()
            assert coord.data.report_hold == ("reports_out_of_window" if kind == "expired" else "repeated_report")
            assert coord.energy_snapshot["heating"] == previous
            if kind != "expired":
                assert values["heating_curve_advice"](coord.data, coord) == "hold"
                # Simulate divergence between wall and monotonic clocks.
                wall, mono = coord._esp_frame_clock
                coord._esp_frame_clock = (wall + 3600, mono)
                coord.data = await coord._async_update_data()
                assert coord.data.report_hold == "reports_out_of_window"
                freezer.tick(30)
                stopped = {
                    **frame, k.ATTR_INV_FREQUENCY_RPS: 0, k.ATTR_FLOW_SENSOR: 0,
                    k.V2_STATS_HEAT_KEY: 0, k.ATTR_COP: 0,
                }
                if kind.startswith("stop_"):
                    del stopped[k.ATTR_INLET_WATER_R4T]
                if kind == "stop_buh":
                    stopped[k.ATTR_BUH_STEP1] = "ON"
                await publish(stopped, retained=kind == "stop_retained", meter_w=1000 if kind == "stop_power" else 0)
                assert coord.energy_snapshot["heating"] == previous
                if kind in {"complete", "stop_partial"}:
                    assert not coord.data.report_hold
                    assert coord.data.state != "running"
                else:
                    assert coord.data.report_hold == "reports_out_of_window"
                    assert coord.data.state == "running"
        else:
            assert coord.data.report_hold == "reports_out_of_window"
            assert values["thermal_power_live"](coord.data, coord) is None
    finally:
        await _teardown(hass, entry)


@pytest.mark.parametrize(("variant", "expected"), [
    ("valid", 100.0), ("no_mqtt", None), ("import_missing", None), ("no_debug", None),
    ("no_registry", None), ("no_discovery", None), ("custom_template", None),
    ("wrong_role", None), ("bad_namespace", None), ("wrong_device", None),
    ("no_receipt", 0.0), ("bad_json", 0.0), ("non_object", 0.0),
    ("missing_key", 0.0), ("wrong_value", 0.0), ("before_start", 0.0),
    ("oversized", 0.0), ("bad_timestamp", 0.0), ("bool_timestamp", 0.0),
])
def test_shared_frame_evidence_rejects_unproven_input(monkeypatch, variant, expected):
    """Cover boundary data errors separately from the real HA MQTT replay."""
    import builtins
    from collections import deque
    from types import SimpleNamespace
    from unittest.mock import Mock

    from custom_components.daikin_cycle_ml.esp_mqtt_frame import individual_frame_report
    from homeassistant.components.mqtt.models import DATA_MQTT
    from homeassistant.helpers import device_registry as dr

    role = k.ATTR_FLOW_SENSOR
    slug = make_json_key(role)
    namespace = "bad-id" if variant == "bad_namespace" else "espaltherma"
    eid = f"sensor.{namespace}_{slug}"
    uid = eid.split(".")[1]
    row = SimpleNamespace(platform="mqtt", disabled_by=None, device_id="device", config_entry_id="config", unique_id=uid)
    config = {
        "state_topic": TOPIC, "unique_id": uid, "value_template": "{{value_json['" + role + "']}}",
        "origin": {"support_url": "https://github.com/raomin/ESPAltherma/"},
    }
    if variant == "custom_template":
        config["value_template"] = "{{ 16.8 }}"
    if variant == "wrong_role":
        config["value_template"] = "{{value_json['Operation Mode']}}"
    payload = {
        "bad_json": "{", "non_object": "[]", "missing_key": "{}", "wrong_value": json.dumps({role: 12.0}),
        "oversized": " " * 65537,
    }.get(variant, json.dumps({role: 16.8}))
    messages = deque([SimpleNamespace(
        retain=False, topic=TOPIC, subscribed_topic=TOPIC, payload=payload,
        timestamp={"before_start": 9.0, "bad_timestamp": "10", "bool_timestamp": True}.get(variant, 10.0),
    )] if variant != "no_receipt" else [])
    info = {
        "discovery_data": None if variant == "no_discovery" else {"discovery_payload": config},
        "subscriptions": {TOPIC: {"messages": messages}},
    }
    hass = SimpleNamespace(
        config=SimpleNamespace(components=set() if variant == "no_mqtt" else {"mqtt"}),
        config_entries=Mock(),
        data={DATA_MQTT: SimpleNamespace(debug_info_entities=None if variant == "no_debug" else {eid: info})},
    )
    hass.config_entries.async_get_entry.return_value = SimpleNamespace(domain="mqtt")
    monkeypatch.setattr(er, "async_get", lambda _hass: SimpleNamespace(
        async_get=lambda _eid: None if variant == "no_registry" else row,
    ))
    monkeypatch.setattr(dr, "async_get", lambda _hass: SimpleNamespace(
        async_get=lambda _device: SimpleNamespace(
            identifiers={("mqtt", "other")} if variant == "wrong_device" else {("mqtt", f"{namespace}-mqtt-discovery")},
        ),
    ))
    if variant == "import_missing":
        real_import = builtins.__import__

        def import_without_mqtt_models(name, *args, **kwargs):
            if name == "homeassistant.components.mqtt.models":
                raise ImportError
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", import_without_mqtt_models)
    assert individual_frame_report(hass, {role: eid}, {role: 16.8}, clock=(100.0, 10.0), now=110.0, ttl=120) == expected
