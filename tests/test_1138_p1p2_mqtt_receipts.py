"""Exact same-role MQTT receipts may corroborate (not replace) observed bridge values."""
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.engine.p1p2 import Resolved
from custom_components.daikin_cycle_ml.p1p2_mqtt_receipts import _KEYS, exact_phase_reports
from homeassistant.components.mqtt.models import DATA_MQTT, ReceiveMessage
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_995_measured_hybrid_activity import _coordinator

NOW = 1797617000.0
MONO = 1500.0



def _device(hass, token):
    cfg = MockConfigEntry(domain="mqtt")
    cfg.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=cfg.entry_id, identifiers={("mqtt", token)},
        manufacturer="Home-CliCK", model="P1P2MQTT_bridge",
    )
    return cfg, device


@pytest.fixture
def canonical(hass):
    config, device = _device(hass, "demo-source")
    registry = er.async_get(hass)
    mapping, infos = {}, {}
    for role, key in _KEYS.items():
        uid = f"Demo_A_S1_{key}_1"
        eid = registry.async_get_or_create(
            "binary_sensor", "mqtt", uid, config_entry=config,
            device_id=device.id, suggested_object_id=role,
        ).entity_id
        topic = f"P1P2/P/Demo/A/S/1/{key}"
        on = role in ("compressor_on", "op_heating")
        raw = {
            "unique_id": uid, "state_topic": topic, "payload_on": 1, "payload_off": 0,
            "device": {"manufacturer": "Home-CliCK", "model": "P1P2MQTT_bridge"},
        }
        msg = ReceiveMessage(topic, "1" if on else "0", 0, False, topic, MONO - 5)
        infos[eid] = {"discovery_data": {"discovery_payload": raw},
                      "subscriptions": {topic: {"messages": deque((msg,), maxlen=10)}}}
        mapping[role] = eid
    hass.config.components.add("mqtt")
    hass.data[DATA_MQTT] = SimpleNamespace(debug_info_entities=infos)
    return mapping, infos, config, device


def _reports(hass, mapping, values=None):
    if values is None:
        values = {role: "ON" if role in ("compressor_on", "op_heating") else "OFF" for role in mapping}
    return exact_phase_reports(hass, mapping, values, now=NOW, mono_now=MONO, started=1000, ttl=90)


@pytest.mark.parametrize("kind", ["duplicate", "missing", "foreign", "retained", "wrong_topic",
                                  "wrong_subscription", "prestart", "stale", "future", "malformed",
                                  "newest_conflict", "nan", "wrong_timestamp_type", "wrong_queue", "bad_group"])
async def test_selected_receipts(hass, canonical, kind):
    mapping, infos, _, _ = canonical
    role, eid = "gasboiler_active", mapping["gasboiler_active"]
    info = infos[eid]
    topic, group = next(iter(info["subscriptions"].items()))
    if kind == "foreign":
        _, other = _device(hass, "foreign-source")
        er.async_get(hass).async_update_entity(eid, device_id=other.id)
    elif kind == "missing":
        group["messages"].clear()
    elif kind == "wrong_queue":
        group["messages"] = list(group["messages"])
    elif kind == "bad_group":
        info["subscriptions"][topic] = None
    elif kind != "duplicate":
        group["messages"].append(ReceiveMessage(
            topic+"x" if kind == "wrong_topic" else topic,
            "0.0" if kind == "malformed" else "1" if kind == "newest_conflict" else "0",
            0, kind == "retained", topic+"x" if kind == "wrong_subscription" else topic,
            {"prestart":999.0, "stale":1390.0, "future":1501.0, "nan":float("nan"),
             "wrong_timestamp_type":"1496"}.get(kind, 1496),
        ))
    out = _reports(hass, mapping)
    if kind == "duplicate":
        assert out[role] == NOW - 5
    else:
        assert role not in out
        if kind != "foreign":
            assert out["compressor_on"] == NOW - 5


@pytest.mark.parametrize("kind", ["unbound", "unknown_discovery", "wildcard", "custom_prefix",
                                  "alternate_param", "template", "delay", "wrong_identity",
                                  "wrong_manufacturer", "wrong_model", "wrong_off", "wrong_on",
                                  "short_topic", "wrong_device_object", "empty_unit"])
async def test_uncanonical_bindings_fail_closed(hass, canonical, kind):
    mapping, infos, _, _ = canonical
    eid = mapping["defrost"]
    root = infos[eid]["discovery_data"]
    raw = root["discovery_payload"]
    if kind == "unbound":
        er.async_get(hass).async_remove(eid)
    elif kind == "unknown_discovery":
        root.clear()
    elif kind in ("wildcard", "custom_prefix", "alternate_param", "short_topic", "empty_unit"):
        raw["state_topic"] = {
            "wildcard": "P1P2/P/Demo/A/S/1/+",
            "custom_prefix": "test/P/Demo/A/S/1/Defrost_Active",
            "alternate_param": "P1P2/P/Demo/A/T/1/Defrost_Active_param15",
            "short_topic": "P1P2/P/A/S/1/Defrost_Active",
            "empty_unit": "P1P2/P//A/S/1/Defrost_Active",
        }[kind]
    elif kind in ("wrong_manufacturer", "wrong_model"):
        raw["device"][kind.removeprefix("wrong_")] = "unverified"
    else:
        name, value = {"template": ("value_template", "{{ value }}"), "delay": ("off_delay", 10),
                       "wrong_identity": ("unique_id", "foreign"), "wrong_off": ("payload_off", "0"),
                       "wrong_on": ("payload_on", True), "wrong_device_object": ("device", None)}[kind]
        raw[name] = value
    assert _reports(hass, mapping) == {}


async def test_optional_private_shape_and_numeric_fallback_abstain(hass, canonical):
    mapping, _, config, device = canonical
    numeric = er.async_get(hass).async_get_or_create(
        "sensor", "mqtt", "speed", config_entry=config, device_id=device.id,
    ).entity_id
    _, other = _device(hass, "other")
    foreign = er.async_get(hass).async_get_or_create(
        "sensor", "mqtt", "foreign_speed", config_entry=config, device_id=other.id,
    ).entity_id
    assert "compressor_hz" not in _reports(hass, {**mapping, "compressor_hz": numeric})
    assert _reports(hass, {**mapping, "compressor_hz": foreign}) == {}
    assert _reports(hass, {k:v for k,v in mapping.items() if k != "compressor_on"}) == {}
    assert _reports(hass, {"compressor_on":mapping["compressor_on"]}, {"compressor_on":"UNKNOWN"}) == {}
    with patch.object(hass.config_entries, "async_get_entry", return_value=None):
        assert _reports(hass, mapping) == {}
    infos = hass.data[DATA_MQTT].debug_info_entities
    infos.pop(mapping["compressor_on"])
    assert _reports(hass, mapping) == {}
    hass.data.pop(DATA_MQTT)
    assert _reports(hass, mapping) == {}
    hass.config.components.remove("mqtt")
    assert _reports(hass, mapping) == {}


async def test_repeat_boiler_and_defrost_receipts_extend_phase_without_new_start(hass, canonical):
    mapping, infos, _, _ = canonical
    c = _coordinator(hass)
    c._hybrid_mqtt_started = 1000.0
    values = {r: ("ON" if r in ("compressor_on", "op_heating") else "OFF") for r in mapping}
    for t in range(0, 181, 30):
        for role, eid in mapping.items():
            stamp = NOW - 120 if role in ("gasboiler_active", "defrost") else NOW + t
            hass.states.async_set(eid, values[role].lower(), timestamp=stamp)
            topic, group = next(iter(infos[eid]["subscriptions"].items()))
            group["messages"].append(ReceiveMessage(
                topic, "1" if values[role] == "ON" else "0", 0, False, topic, MONO+t-5,
            ))
        with patch("custom_components.daikin_cycle_ml.coordinator.time.monotonic", return_value=MONO+t):
            await c._tick_hybrid_activity(Resolved(values=values), mapping, NOW+t)
    summary = c._hybrid_activity.summary()
    assert summary["compressor_s"] == 180 and summary["compressor_starts"] == 0
    assert summary["phases"]["heat_pump_only_s"] == 180
    evidence = c._source_resolution["hybrid_phase_evidence"]["roles"]
    for role in ("gasboiler_active", "defrost"):
        assert evidence[role] == {"status":"fresh", "last_reported_ts":NOW+175,
                                  "age_s":5.0, "source":"exact_mqtt_receipt"}
    assert "source" not in evidence["compressor_on"]
    assert "P1P2/" not in str(evidence) and "Demo_A" not in str(evidence)


async def test_private_mqtt_import_moving_abstains(hass, canonical):
    import builtins

    mapping, _, _, _ = canonical
    original = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name == "homeassistant.components.mqtt.models":
            raise ImportError("unsupported MQTT backend")
        return original(name, *args, **kwargs)

    with patch.object(builtins, "__import__", guarded):
        assert _reports(hass, mapping) == {}


@pytest.mark.parametrize(("kind", "hz", "expected"), [
    ("exact", 20.0, True), ("integer", 20, True), ("zero", 0.0, True), ("conflict", 19.0, False),
    ("fractional", 20.5, False), ("negative", -1.0, False), ("boolean", True, False),
    ("nan", float("nan"), False), ("infinite", float("inf"), False),
    ("converted", 20.0, False), ("unit", 20.0, False), ("template", 20.0, False),
    ("foreign", 20.0, False),
])
async def test_numeric_same_bridge_corroboration(hass, canonical, kind, hz, expected):
    mapping, infos, config, device = canonical
    uid = "Demo_A_M1_Compressor_RPM_1"
    if kind == "foreign":
        _, device = _device(hass, "foreign-frequency")
    eid = er.async_get(hass).async_get_or_create(
        "sensor", "mqtt", uid, config_entry=config, device_id=device.id,
    ).entity_id
    topic = "P1P2/P/Demo/A/M/1/Compressor_RPM"
    raw = {
        "unique_id": uid, "state_topic": topic,
        "unit_of_measurement": "rpm" if kind == "unit" else "Hz",
        "device": {"manufacturer": "Home-CliCK", "model": "P1P2MQTT_bridge"},
    }
    if kind == "template":
        raw["value_template"] = "{{ value }}"
    payload = {"zero": "0", "converted": "20.0"}.get(kind, "20")
    msg = ReceiveMessage(topic, payload, 0, False, topic, MONO - 5)
    infos[eid] = {"discovery_data": {"discovery_payload": raw},
                  "subscriptions": {topic: {"messages": deque((msg,), maxlen=10)}}}
    values = {"compressor_hz": hz, "gasboiler_active": "OFF"}
    del mapping["compressor_on"]
    reports = _reports(hass, {**mapping, "compressor_hz": eid}, values)
    assert ("compressor_hz" in reports) is expected
    assert ("gasboiler_active" in reports) is (kind not in ("foreign", "unit", "template"))


@pytest.mark.parametrize(("scenario", "expected"), [
    ("canonical_no_new_receipt", "no_matching_live_receipt"),
    ("unsupported_template", "unsupported_binding"),
    ("foreign_device", "different_bridge"),
    ("fresh_same_source_receipt", None),
])
async def test_stale_phase_role_reports_receipt_eligibility_without_changing_freshness(
    hass, canonical, scenario, expected,
):
    mapping, infos, _, _ = canonical
    role, eid = "gasboiler_active", mapping["gasboiler_active"]
    info = infos[eid]
    if scenario == "canonical_no_new_receipt":
        next(iter(info["subscriptions"].values()))["messages"].clear()
    elif scenario == "unsupported_template":
        info["discovery_data"]["discovery_payload"]["value_template"] = "{{ value }}"
    elif scenario == "foreign_device":
        _, device = _device(hass, "foreign-source")
        er.async_get(hass).async_update_entity(eid, device_id=device.id)
    c = _coordinator(hass)
    c._hybrid_mqtt_started = 1000.0
    values = {r: ("ON" if r in ("compressor_on", "op_heating") else "OFF") for r in mapping}
    for r, e in mapping.items():
        hass.states.async_set(e, values[r].lower(), timestamp=NOW - 120 if r == role else NOW)
    with patch("custom_components.daikin_cycle_ml.coordinator.time.monotonic", return_value=MONO):
        await c._tick_hybrid_activity(Resolved(values=values), mapping, NOW)
    evidence = c._source_resolution["hybrid_phase_evidence"]
    witness = evidence["roles"][role]
    assert "P1P2/" not in str(evidence) and "Demo_A" not in str(evidence)
    assert witness.get("receipt_status") == expected
    if expected is None:
        assert witness["status"] == "fresh" and witness["source"] == "exact_mqtt_receipt"
        assert evidence["phase"] == "heat_pump_only_s"
    else:
        assert witness["status"] == "stale" and "source" not in witness
        assert evidence["phase"] == "unknown_s"


@pytest.mark.parametrize("registered", [False, True])
async def test_numeric_receipt_diagnoses_foreign_bridge_name_even_on_same_registry_device(
    hass, canonical, registered,
):
    mapping, infos, config, device = canonical
    role, uid, topic = "compressor_hz", "Demo_B_M1_Compressor_RPM_1", "P1P2/P/Demo/B/M/1/Compressor_RPM"
    eid = er.async_get(hass).async_get_or_create(
        "sensor", "mqtt", uid, config_entry=config, device_id=device.id,
    ).entity_id if registered else "sensor.not_registered"
    infos[eid] = {"discovery_data": {"discovery_payload": {
        "unique_id": uid, "state_topic": topic, "unit_of_measurement": "Hz",
        "device": {"manufacturer": "Home-CliCK", "model": "P1P2MQTT_bridge"},
    }}}
    reasons = {}
    values = {r: ("ON" if r in ("compressor_on", "op_heating") else "OFF") for r in mapping}
    reports = exact_phase_reports(
        hass, {**mapping, role: eid}, {**values, role: 20},
        now=NOW, mono_now=MONO, started=1000, ttl=90, receipt_status=reasons,
    )
    assert role not in reports
    assert reasons[role] == ("different_bridge" if registered else "unsupported_binding")
    # Keep the older independent binary receipt decision unchanged.
    assert (reports.get("compressor_on") == NOW - 5) is registered
