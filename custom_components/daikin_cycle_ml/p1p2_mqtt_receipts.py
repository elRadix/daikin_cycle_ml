"""Optional, exact canonical MQTT receipt evidence for P1/P2 phase reporting."""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from math import isfinite
from typing import Any, cast

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

_KEYS = {
    "compressor_on": "Compressor",
    "gasboiler_active": "Gasboiler_Active",
    "defrost": "Defrost_Active",
    "op_heating": "Climate_Heating",
    "op_cooling": "Climate_Cooling",
}


def _binding(
    registry: er.EntityRegistry, infos: Mapping[str, Any], eid: str, role: str,
) -> tuple[tuple[str, str, str, str], str] | None:
    row, raw = registry.async_get(eid), infos.get(eid)
    if (row is None or row.platform != "mqtt" or row.disabled_by is not None
            or not row.device_id or not row.config_entry_id or not isinstance(raw, Mapping)):
        return None
    discovery = raw.get("discovery_data")
    payload = discovery.get("discovery_payload") if isinstance(discovery, Mapping) else None
    if not isinstance(payload, Mapping):
        return None
    topic = payload.get("state_topic")
    if (not isinstance(topic, str) or len(topic) > 512 or "+" in topic or "#" in topic
            or "value_template" in payload or "off_delay" in payload):
        return None
    parts, key = topic.split("/"), _KEYS[role]
    if (len(parts) != 7 or parts[:2] != ["P1P2", "P"] or parts[4:] != ["S", "1", key]
            or not all(parts[2:4])):
        return None
    unit, bridge = parts[2:4]
    uid = f"{unit}_{bridge}_S1_{key}_1"
    device = payload.get("device")
    on, off = payload.get("payload_on"), payload.get("payload_off")
    if (row.unique_id != uid or payload.get("unique_id") != uid or not isinstance(device, Mapping)
            or device.get("manufacturer") != "Home-CliCK" or device.get("model") != "P1P2MQTT_bridge"
            or type(on) is not int or on != 1 or type(off) is not int or off != 0):
        return None
    return (row.config_entry_id, row.device_id, unit, bridge), topic


def _receipt(
    info: Mapping[str, Any], topic: str, state: str, mono_now: float, started: float, ttl: float,
) -> float | None:
    subscriptions = info.get("subscriptions")
    group = subscriptions.get(topic) if isinstance(subscriptions, Mapping) else None
    messages = group.get("messages") if isinstance(group, Mapping) else None
    if not isinstance(messages, deque) or not messages:
        return None
    msg = messages[-1]
    if (getattr(msg, "topic", None) != topic or getattr(msg, "subscribed_topic", None) != topic
            or getattr(msg, "retain", None) is not False
            or getattr(msg, "payload", None) != ("1" if state == "ON" else "0")):
        return None
    stamp = getattr(msg, "timestamp", None)
    if type(stamp) not in (int, float):
        return None
    timestamp = cast(float, stamp)
    if not isfinite(timestamp) or timestamp < started:
        return None
    age = mono_now - timestamp
    return age if 0 <= age <= ttl else None


def exact_binary_reports(
    hass: HomeAssistant, mapping: Mapping[str, str], values: Mapping[str, Any], *,
    now: float, mono_now: float, started: float, ttl: float,
) -> dict[str, float]:
    """Supplement HA reports only for currently selected known binary routes.

    The MQTT integration owns its bounded receipt buffer. Unsupported HA
    versions, discovery formats, or ambiguous roles fail closed. No payload or
    topic is persisted, exposed in diagnostics, or used to change a role value.
    """
    if not mapping.get("compressor_on") or "mqtt" not in getattr(hass.config, "components", ()):
        return {}
    try:
        from homeassistant.components.mqtt.models import DATA_MQTT
    except ImportError:
        return {}

    infos = getattr(hass.data.get(DATA_MQTT), "debug_info_entities", None)
    if not isinstance(infos, Mapping):
        return {}
    registry = er.async_get(hass)
    anchor = _binding(registry, infos, mapping["compressor_on"], "compressor_on")
    if anchor is None:
        return {}
    config = hass.config_entries.async_get_entry(anchor[0][0])
    if config is None or config.domain != "mqtt":
        return {}
    if eid := mapping.get("compressor_hz"):
        row = registry.async_get(eid)
        if (row is None or row.platform != "mqtt" or row.disabled_by is not None
                or (row.config_entry_id, row.device_id) != anchor[0][:2]):
            return {}
    reports = {}
    for role in _KEYS:
        eid = mapping.get(role)
        if not eid:
            continue
        bound = _binding(registry, infos, eid, role)
        if bound is None or bound[0] != anchor[0]:
            return {}
        state = values.get(role)
        if state in ("ON", "OFF"):
            age = _receipt(infos[eid], bound[1], state, mono_now, started, ttl)
            if age is not None:
                reports[role] = now - age
    return reports
