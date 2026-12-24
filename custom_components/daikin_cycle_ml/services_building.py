"""Building services (#495): set_home_profile and recompute_building.

``set_home_profile`` writes the home profile into the entry's options, the
same place Configure → Home profile writes it; a change reloads the
integration, as saving Configure does (#571). Fields left out keep their value;
``null`` clears one. ``recompute_building`` fills days that still miss
building values from the history kept, and refits the heat loss now.
"""
from __future__ import annotations

from functools import partial
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from .access import admin_if_user
from .config_flow import NEEDS_MANUAL_RELOAD
from .const import (
    BUILD_PERIODS,
    CONF_BUILD_PERIOD,
    CONF_CALC_HEAT_LOSS_W,
    CONF_DESIGN_TEMP_C,
    CONF_FLOOR_AREA_M2,
    CONF_HEATING_SYSTEM,
    CONF_HOME_TYPE,
    CONF_OUTDOOR_SENSOR,
    CONF_WEATHER_ENTITY,
    CONF_REF_INDOOR_C,
    CONF_ROOM_SOURCE,
    CONF_SCREED_CM,
    CONF_FLOOR_HEATING_AREA_M2,
    DOMAIN,
    HEATING_SYSTEMS,
    HOME_PROFILE_KEYS,
    HOME_TYPES,
    ROOM_SOURCES,
)

SERVICE_SET_HOME_PROFILE = "set_home_profile"
SERVICE_RECOMPUTE_BUILDING = "recompute_building"
BUILDING_SERVICES = (SERVICE_SET_HOME_PROFILE, SERVICE_RECOMPUTE_BUILDING)


def _range(lo: float, hi: float) -> Any:
    return vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=lo, max=hi)))


SCHEMA_SET_HOME_PROFILE = vol.Schema({
    vol.Optional("entry_id"): str,
    vol.Optional(CONF_FLOOR_AREA_M2): _range(0, 2000),
    vol.Optional(CONF_HOME_TYPE): vol.Any(None, vol.In(HOME_TYPES)),
    vol.Optional(CONF_BUILD_PERIOD): vol.Any(None, vol.In(BUILD_PERIODS)),
    vol.Optional(CONF_HEATING_SYSTEM): vol.Any(None, vol.In(HEATING_SYSTEMS)),
    vol.Optional(CONF_SCREED_CM): _range(0, 20),
    vol.Optional(CONF_FLOOR_HEATING_AREA_M2): _range(0, 2000),     # #655
    vol.Optional(CONF_DESIGN_TEMP_C): _range(-25, 5),
    vol.Optional(CONF_REF_INDOOR_C): _range(15, 24),
    vol.Optional(CONF_CALC_HEAT_LOSS_W): _range(0, 40000),
    vol.Optional(CONF_OUTDOOR_SENSOR): vol.Any(None, vol.Match(r"^sensor\.[a-z0-9_]+\Z")),
    vol.Optional(CONF_ROOM_SOURCE): vol.Any(None, vol.In(ROOM_SOURCES)),
    vol.Optional(CONF_WEATHER_ENTITY): vol.Any(None, vol.Match(r"^weather\.[a-z0-9_]+\Z")),  # #547
})

SCHEMA_RECOMPUTE_BUILDING = vol.Schema({vol.Optional("entry_id"): str})


def _coordinator(hass: HomeAssistant, call: ServiceCall) -> Any:
    from .services import _resolve_optional_coordinator  # pylint: disable=import-outside-toplevel
    return _resolve_optional_coordinator(hass, call.data.get("entry_id"))


def merge_profile(options: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """The options with the profile changes: ``None`` removes a field."""
    out = dict(options)
    for key in HOME_PROFILE_KEYS:
        if key not in changes:
            continue
        if changes[key] is None:
            out.pop(key, None)
        else:
            out[key] = changes[key]
    return out


async def _handle_set_home_profile(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    coord = _coordinator(hass, call)
    entry = coord.entry
    new = merge_profile(dict(entry.options or {}), dict(call.data))
    if new != dict(entry.options or {}):
        hass.config_entries.async_update_entry(entry, options=new)
        # #571: only the Configure flow reloads by itself (the options
        # listener is registered on old HA only): without a reload the
        # coordinator keeps its old options and the card its old profile.
        if not NEEDS_MANUAL_RELOAD:  # pragma: no branch - True only before OptionsFlowWithReload
            hass.config_entries.async_schedule_reload(entry.entry_id)
    return {"profile": {k: new.get(k) for k in HOME_PROFILE_KEYS}}


async def _handle_recompute_building(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    coord = _coordinator(hass, call)
    if getattr(coord, "db", None) is None:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="database_unavailable")
    stats: dict[str, Any] | None = await coord.async_recompute_building()
    if stats is None:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="building_recompute_failed")
    return stats


def async_register_building_services(hass: HomeAssistant) -> None:
    for name, handler, schema in (
        (SERVICE_SET_HOME_PROFILE, _handle_set_home_profile, SCHEMA_SET_HOME_PROFILE),
        (SERVICE_RECOMPUTE_BUILDING, _handle_recompute_building, SCHEMA_RECOMPUTE_BUILDING),
    ):
        hass.services.async_register(DOMAIN, name, partial(admin_if_user, hass, handler), schema=schema,
                                     supports_response=SupportsResponse.OPTIONAL)
