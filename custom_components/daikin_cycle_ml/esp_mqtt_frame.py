"""Fresh packet evidence for the individual views of an ESPAltherma MQTT frame."""
from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .engine.attribute_reader import _normalize
from .engine.espaltherma_v2.resolver import _slug_variants
from .engine.espaltherma_v2.slug import make_json_key

_ORIGIN = "https://github.com/raomin/ESPAltherma/"
_DEVICE_SUFFIX = "-mqtt-discovery"
_PROJECTION = re.compile(r"\{\{\s*value_json\['([^']+)'\](?: if value_json\['\1'\] is not none else None)?\s*}}")
_MAX_FRAME = 65536


def _binding(
    registry: er.EntityRegistry, infos: Mapping[str, Any], eid: str, role: str,
) -> tuple[str, str, str, str, str] | None:
    row, info = registry.async_get(eid), infos.get(eid)
    if (row is None or row.platform != "mqtt" or row.disabled_by is not None
            or not row.device_id or not row.config_entry_id or not isinstance(info, Mapping)):
        return None
    discovery = info.get("discovery_data")
    config = discovery.get("discovery_payload") if isinstance(discovery, Mapping) else None
    if not isinstance(config, Mapping):
        return None
    topic, template, origin = config.get("state_topic"), config.get("value_template"), config.get("origin")
    if (not isinstance(topic, str) or not topic.endswith("/ATTR") or len(topic) > 512
            or "+" in topic or "#" in topic or not isinstance(template, str)
            or not isinstance(origin, Mapping) or origin.get("support_url") != _ORIGIN
            or config.get("unique_id") != row.unique_id):
        return None
    match = _PROJECTION.fullmatch(template)
    if match is None:
        return None
    label = match[1]
    slug = make_json_key(label)
    suffix = f"_{slug}"
    if slug not in _slug_variants(role) or not row.unique_id.endswith(suffix):
        return None
    namespace = row.unique_id[:-len(suffix)]
    if not re.fullmatch(r"[a-z0-9_]+", namespace):
        return None
    return row.config_entry_id, row.device_id, namespace, topic, label


def _receipt(info: Mapping[str, Any], topic: str) -> Any:
    subscriptions = info.get("subscriptions")
    group = subscriptions.get(topic) if isinstance(subscriptions, Mapping) else None
    messages = group.get("messages") if isinstance(group, Mapping) else None
    return messages[-1] if isinstance(messages, deque) and messages else None


def individual_frame_report(
    hass: HomeAssistant, entities: Mapping[str, str], attrs: Mapping[str, Any], *,
    clock: tuple[float, float], now: float, ttl: float,
) -> float | None:
    """Return a proven receipt time, 0 for a held frame or None for other routes.

    The MQTT integration owns the bounded receipt buffer. This path does not
    subscribe or import values into DCM: it only validates the current selected
    HA values against a single live packet shared by their discovery bindings.
    """
    if not entities or "mqtt" not in hass.config.components:
        return None
    try:
        from homeassistant.components.mqtt.models import DATA_MQTT
    except ImportError:
        return None

    infos = getattr(hass.data.get(DATA_MQTT), "debug_info_entities", None)
    if not isinstance(infos, Mapping):
        return None
    registry = er.async_get(hass)
    binding: tuple[str, str, str, str] | None = None
    slots: dict[str, tuple[str, str]] = {}
    for role, eid in entities.items():
        route = _binding(registry, infos, eid, role)
        if route is None or (binding is not None and route[:4] != binding):
            return None
        entry_id, device_id, namespace, topic, label = route
        binding = entry_id, device_id, namespace, topic
        slots[role] = eid, label
    assert binding is not None
    entry_id, device_id, namespace, topic = binding
    entry = hass.config_entries.async_get_entry(entry_id)
    device = dr.async_get(hass).async_get(device_id)
    if (entry is None or entry.domain != "mqtt" or device is None
            or ("mqtt", namespace + _DEVICE_SUFFIX) not in device.identifiers):
        return None

    receipts = [_receipt(infos[eid], topic) for eid, _ in slots.values()]
    msg = receipts[0]
    # HA shares one ReceiveMessage instance per incoming packet and subscription.
    if (msg is None or any(other is not msg for other in receipts)
            or msg.retain is not False or msg.topic != topic or msg.subscribed_topic != topic
            or not isinstance(msg.payload, str) or len(msg.payload) > _MAX_FRAME):
        return 0.0
    start_wall, start_mono = clock
    timestamp = msg.timestamp
    if not isinstance(timestamp, (int, float)) or isinstance(timestamp, bool):
        return 0.0
    received = float(timestamp)
    reported = start_wall + (received - start_mono)
    if received < start_mono or not 0 <= now - reported <= ttl:
        return 0.0
    try:
        packet = json.loads(msg.payload)
    except (ValueError, RecursionError):
        return 0.0
    if not isinstance(packet, dict):
        return 0.0
    for role, (_, label) in slots.items():
        measured = _normalize(packet.get(label), role)
        current = attrs.get(role)
        if measured is None or type(measured) is not type(current) or measured != current:
            return 0.0
    return reported
