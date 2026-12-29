"""Read-only companion temperature, bound to the selected primary tank entity."""
from __future__ import annotations

import math
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .engine.timer_health import latest_source_report

SECOND_ATTRIBUTE = "2nd Domestic hot water temperature"
SECOND_SUFFIX = "_2nd_domestic_hot_water_temperature"
PRIMARY_SUFFIX = "_dhw_tank_temp_r5t"
UNAVAILABLE = {"unavailable", "unknown"}
V2_MODEL_ATTRIBUTE = "Unit model"
V2_MODEL_SUFFIX = "_unit_model"
# Daikin 4P634880-1C, ETVH/X12S18+23E, indoor piping diagram (p. 32).
# This verifies physical positions, not the ESPAltherma second-field mapping.
DOCUMENTED_LAYOUT_MODEL = "ETVX12S23EJ6V"


def reported_v2_model(hass: HomeAssistant, primary: str) -> str:
    """Read the indoor code from the selected bridge's v2 diagnostic."""
    st = hass.states.get(primary)
    if st is None or st.state in UNAVAILABLE or st.attributes.get("restored") is True:
        return ""
    if V2_MODEL_ATTRIBUTE in st.attributes:
        model = st.attributes[V2_MODEL_ATTRIBUTE]
    elif st.entity_id.endswith(PRIMARY_SUFFIX):
        sibling = st.entity_id.removesuffix(PRIMARY_SUFFIX) + V2_MODEL_SUFFIX
        registry = er.async_get(hass)
        entry = registry.async_get(st.entity_id)
        peer = registry.async_get(sibling)
        # When either has a device, neither names nor a global lookup can
        # substitute for matching device and integration provenance.
        device = entry.device_id if entry is not None else None
        peer_device = peer.device_id if peer is not None else None
        if device != peer_device:
            return ""
        if peer is not None and (peer.disabled_by is not None or (
            entry is not None and (entry.platform != peer.platform or entry.config_entry_id != peer.config_entry_id)
        )):
            return ""
        source = hass.states.get(sibling)
        model = source.state if source is not None and source.attributes.get("restored") is not True else None
    else:
        return ""
    return model.strip().upper() if isinstance(model, str) else ""



def documented_layout(hass: HomeAssistant, primary: str) -> bool:
    """Recognize the exact indoor model with a documented probe layout."""
    return reported_v2_model(hass, primary) == DOCUMENTED_LAYOUT_MODEL


def _reading(hass: HomeAssistant, state: State, value: Any, unit: str) -> dict[str, float | None]:
    if state.attributes.get("restored") is True:
        return {"temp_c": None, "reported_ts": None}
    temp: float | None = None
    if state.state not in UNAVAILABLE and not isinstance(value, bool):
        try:
            candidate = float(value)
        except (ValueError, TypeError):
            candidate = math.nan
        if unit == "°F":
            candidate = (candidate - 32) / 1.8
        if unit in ("°C", "°F") and 0 <= candidate <= 90:
            temp = candidate
    return {"temp_c": temp, "reported_ts": latest_source_report(hass.states, (state.entity_id,)) or None}


def companion_entity(hass: HomeAssistant, primary: str) -> str | None:
    """The entity of the second probe: registered on the same device, or the exact sibling of the selected source.

    An entity name fallback is used only when both entities lack a registered
    device. A known device mismatch is never overridden by the name.
    """
    registry = er.async_get(hass)
    entry = registry.async_get(primary)
    if entry is not None and entry.device_id:
        matches = [peer.entity_id for peer in er.async_entries_for_device(registry, entry.device_id)
                   if peer.platform == entry.platform and peer.config_entry_id == entry.config_entry_id and peer.entity_id.startswith("sensor.")
                   and peer.entity_id.endswith(SECOND_SUFFIX) and peer.disabled_by is None]
        return matches[0] if len(matches) == 1 else None
    if not primary.endswith(PRIMARY_SUFFIX):
        return None
    sibling = primary.removesuffix(PRIMARY_SUFFIX) + SECOND_SUFFIX
    peer = registry.async_get(sibling)
    return None if peer is not None and (peer.device_id or peer.disabled_by is not None
                    or (entry is not None and (entry.platform != peer.platform
                                                or entry.config_entry_id != peer.config_entry_id))) else sibling


def companion(hass: HomeAssistant, primary: str | None) -> dict[str, float | None] | None:
    """The second probe, from the same payload or its own entity."""
    st = hass.states.get(primary) if primary else None
    if st is None:
        return None
    if SECOND_ATTRIBUTE in st.attributes:
        return _reading(hass, st, st.attributes[SECOND_ATTRIBUTE], "°C")
    entity = companion_entity(hass, st.entity_id)
    second = hass.states.get(entity) if entity else None
    return None if second is None else _reading(hass, second, second.state, str(second.attributes.get("unit_of_measurement")))


def companion_display(hass: HomeAssistant, primary: str) -> dict[str, float | None] | None:
    """Preserve known dual-probe topology when the companion has not reported."""
    reading = companion(hass, primary)
    if reading is not None:
        return reading
    entity = companion_entity(hass, primary)
    if documented_layout(hass, primary) or (entity is not None and er.async_get(hass).async_get(entity) is not None):
        return {"temp_c": None, "reported_ts": None}
    return None
