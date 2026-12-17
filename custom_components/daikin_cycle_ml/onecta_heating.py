"""Entry-local, read-only Onecta heating schedule for #653 and #646."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_ROOM_SETPOINT_ENTITY
from .engine.heating_schedule import Schedule, parse

PLATFORM = "daikin_onecta"
READ = "get_schedule_data"
MAX_AGE = 20 * 60


@dataclass(frozen=True)
class Zone:
    climate: str
    selector: str
    identity: tuple[str, ...]
    selection: str


@dataclass(frozen=True)
class Snapshot:
    zone: Zone
    fetched: float
    schedule: Schedule | None


def zone(hass: HomeAssistant, coordinator: Any) -> Zone | None:
    """The two entities must belong to the same registered management point."""
    climate = (getattr(coordinator, "options", None) or {}).get(CONF_ROOM_SETPOINT_ENTITY)
    if not isinstance(climate, str) or not climate.startswith("climate."):
        return None
    registry = er.async_get(hass)
    room = registry.async_get(climate)
    if (room is None or room.platform != PLATFORM or room.translation_key != "room_temperature"
            or room.disabled_by is not None or not room.device_id or not room.config_entry_id
            or not room.unique_id.endswith("_roomTemperature")):
        return None
    uid = room.unique_id.removesuffix("_roomTemperature") + "_schedule"
    selector = registry.async_get_entity_id("select", PLATFORM, uid)
    if not selector:
        return None
    row = registry.async_get(selector)
    if (row is None or row.translation_key != "schedule" or row.disabled_by is not None
            or row.config_entry_id != room.config_entry_id or row.device_id != room.device_id):
        return None
    state = hass.states.get(climate)
    choice = hass.states.get(selector)
    if state is not None and {"fan_only", "dry"}.intersection(state.attributes.get("hvac_modes") or ()):
        return None
    selected = choice.state if choice and state and state.state == "heat" else "unknown"
    return Zone(climate, selector, (room.id, row.id, room.config_entry_id, room.device_id, uid), selected)


async def async_read(hass: HomeAssistant, coordinator: Any, now: float) -> Snapshot | None:
    """Read the Onecta integration's schedule data at plan refresh, never write."""
    selected = zone(hass, coordinator)
    previous = getattr(coordinator, "_heating_schedule", None)
    if selected is None and isinstance(previous, Snapshot):
        return Snapshot(previous.zone, now, None)
    if selected is None or selected.selection == "off":
        return None
    schedule = None
    if selected.selection not in ("unknown", "unavailable") and hass.services.has_service(PLATFORM, READ):
        try:
            async with asyncio.timeout(5):
                raw = await hass.services.async_call(
                    PLATFORM, READ, {"entity_id": selected.climate}, blocking=True, return_response=True)
            if zone(hass, coordinator) == selected:
                schedule = parse(raw, selected.climate, selected.selection, now, dt_util.get_default_time_zone())
        except (HomeAssistantError, ValueError, TimeoutError):
            pass
    return Snapshot(selected, now, schedule)


def live(coordinator: Any, now: float) -> Schedule | None:
    """A missing integration is different from a stale or changed active schedule."""
    snapshot = getattr(coordinator, "_heating_schedule", None)
    if not isinstance(snapshot, Snapshot):
        options = getattr(coordinator, "options", None) or {}
        if isinstance(options, dict) and options.get(CONF_ROOM_SETPOINT_ENTITY):
            selected = zone(coordinator.hass, coordinator)
            if selected is not None and selected.selection != "off":
                return Schedule((), 0)
        return None
    if (0 <= now - snapshot.fetched <= MAX_AGE and snapshot.schedule is not None
            and zone(coordinator.hass, coordinator) == snapshot.zone):
        return snapshot.schedule
    return Schedule((), 0)


def protect(schedule: Schedule, solar: dict[str, Any], shift: dict[str, Any]) -> None:
    """Veto only. Keep the existing priority, dwell and release decisions."""
    for signal, key, kind in ((solar, "boost", "solar_boost"), (shift, "window", None)):
        window = signal.get(key)
        if window and not schedule.permits(kind or window["kind"], window["start"], window["end"]):
            # Never mask an existing immediate-release reason (solar or defrost).
            signal["want"] = False if kind else None
            if signal["reason"] not in ("solar", "defrost"):
                signal["reason"] = "heating_schedule"
            signal[key] = None
