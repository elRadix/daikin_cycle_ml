"""Setup step for the P1/P2 MQTT bridge (#512): one entity picker per role,
filled in from the detection, with the live value and the expected unit.

The unit shown is fixed per role (engine/p1p2.py), never the entity's own
``unit_of_measurement``: the bridge leaves it empty on most entities.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.helpers import selector

from .const import CONF_P1P2_MAP, CONF_P1P2_PREFIX, CONF_SOURCE_TYPE, SOURCE_TYPE_P1P2
from .engine import p1p2

# Roles shown in the setup, in this order. The rest are detected and used
# when present (meters, refrigerant, room) but not asked for.
FORM_ROLES: tuple[str, ...] = (
    "op_heating", "op_cooling", "threeway_valve", "defrost", "compressor_hz",
    "compressor_on", "leaving_r2t", "leaving_r1t", "inlet_r4t", "outdoor", "flow", "pump",
    "buh1", "buh2", "lw_setpoint", "dhw_tank", "heat_power", "hp_power",
    "buh_power", "gasboiler_active",
)
# Without these the heat pump's runs cannot be followed. The leaving water
# is R2T or, on a unit without backup heater (R2T not fitted), R1T.
CRITICAL_ROLES: tuple[str, ...] = (
    "op_heating", "defrost", "compressor_hz", "leaving_r2t", "inlet_r4t", "outdoor", "flow",
)
LEAVING_ROLES: tuple[str, ...] = ("leaving_r2t", "leaving_r1t")


def schema(current: Mapping[str, str]) -> vol.Schema:
    fields: dict[Any, Any] = {}
    for key in FORM_ROLES:
        role = p1p2.ROLE_BY_KEY[key]
        sel = selector.EntitySelector(selector.EntitySelectorConfig(domain=role.domain))
        default = current.get(key)
        marker = vol.Optional(key, description={"suggested_value": default}) if default else vol.Optional(key)
        fields[marker] = sel
    return vol.Schema(fields)


def preview(hass: HomeAssistant, mapping: Mapping[str, str]) -> str:
    """One line per mapped role: entity, value read, expected unit."""
    res = p1p2.resolve(mapping, lambda eid: getattr(hass.states.get(eid), "state", None))
    lines = []
    for key in FORM_ROLES:
        eid = mapping.get(key)
        if not eid:
            continue
        role = p1p2.ROLE_BY_KEY[key]
        if key in res.values:
            mark, val = "✓", f"{res.values[key]} {role.unit}".strip()
        else:
            mark, val = "⚠", res.rejected.get(key, "no value")
        lines.append(f"{mark} `{eid}`: {val}")
    return "\n".join(lines) or "—"


def validate(hass: HomeAssistant, user_input: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """The map to save and the errors per field."""
    mapping = {k: str(v) for k, v in user_input.items() if k in p1p2.ROLE_BY_KEY and v}
    errors: dict[str, str] = {}
    for key in CRITICAL_ROLES:
        if key in LEAVING_ROLES and any(mapping.get(k) for k in LEAVING_ROLES):
            continue
        if key in p1p2.COMPRESSOR_ROLES and any(mapping.get(k) for k in p1p2.COMPRESSOR_ROLES):
            continue  # #615: frequency or on/off
        if not mapping.get(key):
            errors[key] = "p1p2_role_required"
    for key, eid in mapping.items():
        if hass.states.get(eid) is None:
            errors[key] = "entity_not_found"
    if "r1t" in mapping.get("outdoor", "") and "outside" not in mapping.get("outdoor", ""):
        errors["outdoor"] = "p1p2_r1t_is_water"
    return mapping, errors


def detect(hass: HomeAssistant, prefix: str | None = None) -> p1p2.Detection:
    return p1p2.detect(hass.states.async_entity_ids(), prefix)


def selected_bridge(hass: HomeAssistant, mapping: Mapping[str, str]) -> p1p2.Detection:
    """Discover optional roles only on the bridge the submitted map selects."""
    prefix = p1p2.detect(mapping.values()).prefix
    return detect(hass, prefix) if prefix is not None else p1p2.Detection()


def is_p1p2(data: Mapping[str, Any]) -> bool:
    return data.get(CONF_SOURCE_TYPE) == SOURCE_TYPE_P1P2


def source_label(data: Mapping[str, Any]) -> str:
    """What the setup and Configure show as the source."""
    if is_p1p2(data):
        prefix = data.get(CONF_P1P2_PREFIX)
        return f"P1/P2 bridge ({prefix})" if prefix else "P1/P2 bridge"
    return str(data.get("source_sensor") or "?")


def room_entity(data: Mapping[str, Any]) -> str | None:
    """The bridge's room temperature, offered as the indoor sensor."""
    if not is_p1p2(data):
        return None
    return (data.get(CONF_P1P2_MAP) or {}).get("room_temp") or None


def outside_entity(hass: HomeAssistant, data: Mapping[str, Any]) -> str | None:
    """The bridge's own outdoor sensor (``..._sensors_temperature_outside``),
    offered for the building values when it is not the outdoor unit's sensor
    already used for the runs."""
    if not is_p1p2(data):
        return None
    mapping = data.get(CONF_P1P2_MAP) or {}
    prefix = data.get(CONF_P1P2_PREFIX) or ""
    eid = f"sensor.{prefix}sensors_temperature_outside"
    if eid == mapping.get("outdoor") or hass.states.get(eid) is None:
        return None
    return eid
