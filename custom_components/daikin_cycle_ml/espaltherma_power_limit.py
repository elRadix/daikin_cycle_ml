"""Read-only ESPAltherma power-limit capability from the selected MQTT device."""
from __future__ import annotations

import math
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .engine.timer_health import latest_source_report

SOURCE_MAX_AGE_S = 300
UNAVAILABLE = {"unavailable", "unknown"}


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def power_limit_observation(
    hass: HomeAssistant, sources: tuple[str, ...], now: float,
) -> dict[str, Any]:
    """Use firmware readiness (live MQTT discovery), never an outdoor model guess."""
    registry = er.async_get(hass)
    device_sources: dict[str, list[str]] = {}
    for entity_id in sources:
        entry = registry.async_get(entity_id)
        if entry is not None and entry.platform == "mqtt" and entry.device_id and entry.disabled_by is None:
            device_sources.setdefault(entry.device_id, []).append(entity_id)
    if len(device_sources) != 1:
        return {}
    device, entities = next(iter(device_sources.items()))
    live = tuple(entity for entity in entities if (state := hass.states.get(entity)) is not None
                 and state.state not in UNAVAILABLE)
    reported = latest_source_report(hass.states, live)
    if not reported or not 0 <= now - reported <= SOURCE_MAX_AGE_S:
        return {}
    matches = [
        entity for entity in er.async_entries_for_device(registry, device)
        if entity.domain == "number" and entity.platform == "mqtt" and entity.disabled_by is None
        and entity.unique_id.endswith("_power_limit")
    ]
    if len(matches) != 1:
        return {}
    state = hass.states.get(matches[0].entity_id)
    if state is None or _number(state.state) is None:
        return {}
    attrs = state.attributes
    unit = attrs.get("kind")
    lower = _number(attrs.get("min"))
    upper = _number(attrs.get("max"))
    if (unit not in ("kW", "A") or unit != attrs.get("unit_of_measurement")
            or lower is None or upper is None or not 0 < lower <= upper):
        return {}
    return {"entity": state.entity_id, "unit": unit, "min": lower, "max": upper,
            "blocked": attrs.get("blocked") is True, "valid_until": reported + SOURCE_MAX_AGE_S}
