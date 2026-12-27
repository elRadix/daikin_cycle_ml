"""Independent live room/target evidence for the display-only demand estimate."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    CONF_REF_INDOOR_C,
    CONF_ROOM_SETPOINT_C,
    CONF_ROOM_SETPOINT_ENTITY,
    CONF_ROOM_SOURCE,
)
from .engine.steady_heat import number
from .engine.timer_health import latest_source_report
from .heat_arrival_tracker import SOURCE_MAX_AGE_S
from .temperature_sensor import temperature_to_celsius


@dataclass(frozen=True)
class RoomEvidence:
    room_c: float
    target_c: float
    binding: tuple[Any, ...]


def _entry_id(hass: HomeAssistant, entity: str) -> str | None:
    record = er.async_get(hass).async_get(entity)
    return record.id if record is not None else None


def temperature_snapshot(hass: HomeAssistant, entity: str, *, target: bool = False) -> tuple[str, float | None, float | None]:
    """Parse the selected HA value and its own report, without establishing freshness.

    Used by the display health check. Never a source of live control evidence.
    """
    state = hass.states.get(entity)
    stamp = latest_source_report(hass.states, (entity,)) or None
    if state is None or state.state in ("unknown", "unavailable"):
        return "missing", None, stamp
    if state.attributes.get("restored") is True:
        return "invalid", None, stamp
    if target and state.domain == "climate":
        # Climate state API uses HA's configured presentation unit when omitted.
        unit = state.attributes.get("temperature_unit", hass.config.units.temperature_unit)
        raw: Any = state.attributes.get("temperature")
    else:
        unit, raw = state.attributes.get("unit_of_measurement"), state.state
    if not isinstance(unit, str) or unit not in TemperatureConverter.VALID_UNITS:
        return "invalid", None, stamp
    value = temperature_to_celsius(raw, unit)
    if value is None or not 5 <= value <= 35:
        return "invalid", None, stamp
    return "valid", value, stamp


def observation(hass: HomeAssistant, entity: str, now: float, *, target: bool = False) -> tuple[str, float | None, float | None]:
    """One strict observation; stale values are not returned to live estimates."""
    status, value, stamp = temperature_snapshot(hass, entity, target=target)
    if status != "valid":
        return status, value, stamp
    if stamp is None or not 0 <= now - stamp <= SOURCE_MAX_AGE_S:
        return "stale", None, stamp
    return "fresh", value, stamp


def _reading(hass: HomeAssistant, entity: str, now: float, *, target: bool = False) -> float | None:
    return observation(hass, entity, now, target=target)[1]


def read(hass: HomeAssistant, coordinator: Any, now: float) -> RoomEvidence | None:
    """Do not substitute a fallback target for an unavailable configured one."""
    options = getattr(coordinator, "options", None) or {}
    room = getattr(coordinator, "indoor_temp_entity", None)
    source = options.get(CONF_ROOM_SOURCE) or "auto"
    target_entity = options.get(CONF_ROOM_SETPOINT_ENTITY)
    if (source not in ("auto", "sensor") or not isinstance(room, str) or not room
            or options.get("indoor_temp_sensor", room) != room):
        return None
    actual = _reading(hass, room, now)
    if actual is None:
        return None
    target_binding: tuple[str, str | float | None]
    if target_entity:
        if not isinstance(target_entity, str):
            return None
        target = _reading(hass, target_entity, now, target=True)
        target_binding = (target_entity, _entry_id(hass, target_entity))
    else:
        key = CONF_ROOM_SETPOINT_C if options.get(CONF_ROOM_SETPOINT_C) is not None else CONF_REF_INDOOR_C
        target = number(options.get(key))
        target_binding = (key, target)
    if target is None or not 5 <= target <= 35:
        return None
    return RoomEvidence(actual, target, (source, room, _entry_id(hass, room), *target_binding))
