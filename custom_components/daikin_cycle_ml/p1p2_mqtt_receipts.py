"""Optional, exact canonical MQTT receipt evidence for P1/P2 phase reporting."""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from math import isfinite
from typing import Any, cast

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .native_trim_discovery import device_belongs_to

_KEYS = {
    "compressor_on": "Compressor",
    "gasboiler_active": "Gasboiler_Active",
    "defrost": "Defrost_Active",
    "op_heating": "Climate_Heating",
    "op_cooling": "Climate_Cooling",
}


_FREQUENCY = "compressor_hz"
_PARAM15 = "Defrost_Active_param15"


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
    numeric = role == _FREQUENCY
    category, key = (("M", "Compressor_RPM") if numeric else
                     ("T", _PARAM15) if role == _PARAM15 else ("S", _KEYS[role]))
    domain = "sensor" if numeric else "binary_sensor"
    parts = topic.split("/")
    if (row.domain != domain or len(parts) != 7 or parts[:2] != ["P1P2", "P"]
            or parts[4:] != [category, "1", key]
            or not all(parts[2:4])):
        return None
    unit, bridge = parts[2:4]
    uid = f"{unit}_{bridge}_{category}1_{key}_1"
    device = payload.get("device")
    on, off = payload.get("payload_on"), payload.get("payload_off")
    if (row.unique_id != uid or payload.get("unique_id") != uid or not isinstance(device, Mapping)
            or device.get("manufacturer") != "Home-CliCK" or device.get("model") != "P1P2MQTT_bridge"):
        return None
    if numeric:
        if payload.get("unit_of_measurement") != "Hz":
            return None
    elif type(on) is not int or on != 1 or type(off) is not int or off != 0:
        return None
    return (row.config_entry_id, row.device_id, unit, bridge), topic


def _subdevice_stem(
    hass: HomeAssistant, infos: Mapping[str, Any], eid: str, config: str, device_id: str, suffix: str,
) -> str | None:
    """Check firmware-generated discovery identity against the actual HA device."""
    identifiers = infos[eid]["discovery_data"]["discovery_payload"]["device"].get("identifiers")
    if not isinstance(identifiers, list) or len(identifiers) != 1:
        return None
    token = identifiers[0]
    if not isinstance(token, str) or not token.endswith(suffix) or len(token) <= len(suffix):
        return None
    device = dr.async_get(hass).async_get(device_id)
    if (device is None or not device_belongs_to(device, config)
            or ("mqtt", token) not in device.identifiers):
        return None
    return token.removesuffix(suffix)


def verified_param15_entity(hass: HomeAssistant, wide_eid: str) -> str | None:
    """Resolve the separate Param15 phase using exact canonical MQTT discovery.

    Firmware assigns the Mode and 15_param roles to distinct HA subdevices.
    The entity object ID may be renamed or have the suffix stripped by HA.
    Accept only the same registered MQTT entry, unit, bridge and source 1,
    plus actual matching discovery subdevice identifiers. Failure is unknown.
    """
    if "mqtt" not in getattr(getattr(hass, "config", None), "components", ()):
        return None
    try:
        from homeassistant.components.mqtt.models import DATA_MQTT
    except ImportError:
        return None
    infos = getattr(hass.data.get(DATA_MQTT), "debug_info_entities", None)
    if not isinstance(infos, Mapping):
        return None
    registry = er.async_get(hass)
    anchor = _binding(registry, infos, wide_eid, "defrost")
    if anchor is None:
        return None
    config_id, wide_device, unit, bridge = anchor[0]
    config = hass.config_entries.async_get_entry(config_id)
    if config is None or config.domain != "mqtt":
        return None
    phase_id = registry.async_get_entity_id("binary_sensor", "mqtt", f"{unit}_{bridge}_T1_{_PARAM15}_1")
    if not phase_id:
        return None
    bound = _binding(registry, infos, phase_id, _PARAM15)
    if bound is None:
        return None
    phase_config, phase_device, phase_unit, phase_bridge = bound[0]
    if ((phase_config, phase_unit, phase_bridge) != (config_id, unit, bridge)
            or phase_device == wide_device):
        return None
    wide_stem = _subdevice_stem(hass, infos, wide_eid, config_id, wide_device, "_Mode")
    phase_stem = _subdevice_stem(hass, infos, phase_id, config_id, phase_device, "_15_param")
    return phase_id if wide_stem is not None and wide_stem == phase_stem else None


def _receipt(
    info: Mapping[str, Any], topic: str, expected_payload: str, mono_now: float, started: float, ttl: float,
) -> float | None:
    subscriptions = info.get("subscriptions")
    group = subscriptions.get(topic) if isinstance(subscriptions, Mapping) else None
    messages = group.get("messages") if isinstance(group, Mapping) else None
    if not isinstance(messages, deque) or not messages:
        return None
    msg = messages[-1]
    if (getattr(msg, "topic", None) != topic or getattr(msg, "subscribed_topic", None) != topic
            or getattr(msg, "retain", None) is not False
            or getattr(msg, "payload", None) != expected_payload):
        return None
    stamp = getattr(msg, "timestamp", None)
    if type(stamp) not in (int, float):
        return None
    timestamp = cast(float, stamp)
    if not isfinite(timestamp) or timestamp < started:
        return None
    age = mono_now - timestamp
    return age if 0 <= age <= ttl else None


def exact_phase_reports(
    hass: HomeAssistant, mapping: Mapping[str, str], values: Mapping[str, Any], *,
    now: float, mono_now: float, started: float, ttl: float,
    receipt_status: dict[str, str] | None = None,
) -> dict[str, float]:
    """Supplement HA reports only for currently selected known phase routes.

    The MQTT integration owns its bounded receipt buffer. Unsupported HA
    versions, discovery formats, or ambiguous roles fail closed. No payload or
    topic is persisted, exposed in diagnostics, or used to change a role value.
    """
    status = receipt_status if receipt_status is not None else {}
    for role in (*_KEYS, _FREQUENCY):
        if mapping.get(role):
            status[role] = "receipt_route_unavailable"

    anchor_role = "compressor_on" if mapping.get("compressor_on") else _FREQUENCY
    if not mapping.get(anchor_role) or "mqtt" not in getattr(hass.config, "components", ()):
        return {}
    try:
        from homeassistant.components.mqtt.models import DATA_MQTT
    except ImportError:
        return {}

    infos = getattr(hass.data.get(DATA_MQTT), "debug_info_entities", None)
    if not isinstance(infos, Mapping):
        return {}
    registry = er.async_get(hass)
    anchor = _binding(registry, infos, mapping[anchor_role], anchor_role)
    if anchor is None:
        status[anchor_role] = "unsupported_binding"
        return {}
    config = hass.config_entries.async_get_entry(anchor[0][0])
    if config is None or config.domain != "mqtt":
        return {}
    if eid := mapping.get(_FREQUENCY):
        row = registry.async_get(eid)
        if row is None or row.platform != "mqtt" or row.disabled_by is not None:
            status[_FREQUENCY] = "unsupported_binding"
            return {}
        if (row.config_entry_id, row.device_id) != anchor[0][:2]:
            status[_FREQUENCY] = "different_bridge"
            return {}
    bindings: dict[str, str] = {}
    for role in _KEYS:
        eid = mapping.get(role)
        if not eid:
            continue
        bound = _binding(registry, infos, eid, role)
        if bound is None:
            status[role] = "unsupported_binding"
            return {}
        if bound[0] != anchor[0]:
            status[role] = "different_bridge"
            return {}
        bindings[role] = bound[1]

    reports = {}
    for role, topic in bindings.items():
        state = values.get(role)
        status[role] = "no_matching_live_receipt"
        if state in ("ON", "OFF"):
            age = _receipt(infos[mapping[role]], topic, "1" if state == "ON" else "0", mono_now, started, ttl)
            if age is not None:
                status[role] = "verified_matching_receipt"
                reports[role] = now - age
    if eid := mapping.get(_FREQUENCY):
        bound = _binding(registry, infos, eid, _FREQUENCY)
        hz = values.get(_FREQUENCY)
        # Upstream Compressor_RPM is plain integer Hz despite the key name.
        if bound is None:
            status[_FREQUENCY] = "unsupported_binding"
        elif bound[0] != anchor[0]:
            status[_FREQUENCY] = "different_bridge"
        else:
            status[_FREQUENCY] = "no_matching_live_receipt"
            if (type(hz) is int or type(hz) is float) and 0 <= hz <= 32767 and hz == int(hz):
                age = _receipt(infos[eid], bound[1], str(int(hz)), mono_now, started, ttl)
                if age is not None:
                    status[_FREQUENCY] = "verified_matching_receipt"
                    reports[_FREQUENCY] = now - age
    return reports
