"""Bounded local display evidence for the Planner health check (not control input)."""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant

from .const import (
    CONF_REF_INDOOR_C,
    CONF_ROOM_SETPOINT_C,
    CONF_ROOM_SETPOINT_ENTITY,
    CONF_ROOM_SOURCE,
    CONF_WEATHER_ENTITY,
)
from .engine.cooldown import MIN_NIGHTS
from .heat_arrival_tracker import SOURCE_MAX_AGE_S
from .plan_builder import EVERY
from .steady_room_evidence import observation


def _entity(value: Any) -> str | None:
    """Only configured entity identifiers, never arbitrary state attributes."""
    return value if isinstance(value, str) and "." in value and len(value) <= 255 else None


def _report(hass: HomeAssistant, entity: str | None, now: float) -> float | None:
    state = hass.states.get(entity) if entity else None
    if state is None:
        return None
    stamp = state.last_reported.timestamp()
    return stamp if 0 < stamp <= now else None


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _input(hass: HomeAssistant, entity: str | None, expected: Any, now: float, *,
           target: bool = False) -> dict[str, Any]:
    """Qualify a source observation independently of the legacy plan's scalar."""
    if entity is None:
        return {"entity": None, "status": "missing", "reported_ts": None, "expires_ts": None}
    status, actual, reported = observation(hass, entity, now, target=target)
    reason = "invalid_temperature" if status == "invalid" else None
    if status == "fresh":
        # The source can change between plan construction and publication.
        # A legacy Fahrenheit scalar also cannot be called a qualified Celsius input.
        status = "available" if _finite(expected) and actual == expected else "partial"
        if status == "partial":
            reason = "snapshot_mismatch"
    elif status == "invalid":
        status = "missing"
    stamp = reported if reported is not None and 0 < reported <= now else None
    # The reading stays the plan's input until the next plan replaces it.
    return {"entity": entity, "status": status, "reason": reason, "reported_ts": stamp,
            "expires_ts": stamp + EVERY.total_seconds() + SOURCE_MAX_AGE_S if status == "available" and stamp is not None else None}


def _target(hass: HomeAssistant, opts: Mapping[str, Any], expected: Any, now: float) -> dict[str, Any]:
    configured = opts.get(CONF_ROOM_SETPOINT_ENTITY)
    if configured:
        entity = _entity(configured)
        return {**_input(hass, entity, expected, now, target=True), "origin": "entity",
                "configured_entity": entity}
    key = CONF_ROOM_SETPOINT_C if opts.get(CONF_ROOM_SETPOINT_C) is not None else CONF_REF_INDOOR_C
    target = opts.get(key)
    status = "missing"
    if target is not None and _finite(target) and 5 <= target <= 35:
        status = "available" if _finite(expected) and target == expected else "partial"
    return {"entity": None, "origin": "profile" if key == CONF_REF_INDOOR_C else "entity",
            "status": status, "reason": "snapshot_mismatch" if status == "partial" else None,
            "reported_ts": None, "expires_ts": None, "configured_entity": None}


def snapshot(hass: HomeAssistant, coordinator: Any, *, house: Mapping[str, Any],
             weather: Mapping[str, Any], source: Mapping[str, Any] | None,
             now: float) -> dict[str, Any]:
    """Describe inputs used for this snapshot, not permissions or readiness to write.

    Never include raw historical windows, entity state attributes, config-entry
    IDs or model coefficients. No source receipt is invented from the plan time.
    """
    opts = getattr(coordinator, "options", None) or {}
    energy = getattr(coordinator, "energy_setup", None)
    lines = (energy or {}).get("lines") or {}
    solar = lines.get("solar") or {}
    ids = list(dict.fromkeys(str(e) for e in solar.get("forecast_entries") or []))
    pv_providers = sorted({entry.domain for eid in ids
                           if (entry := hass.config_entries.async_get_entry(eid)) is not None})
    weather_entity = _entity(weather.get("entity")) or _entity(opts.get(CONF_WEATHER_ENTITY))
    price_entity = _entity((source or {}).get("entity"))
    room_entity = _entity(getattr(coordinator, "indoor_temp_entity", None))
    room = _input(hass, room_entity, house.get("room_c"), now)
    if (opts.get(CONF_ROOM_SOURCE, "auto") not in ("auto", "sensor", None)
            or opts.get("indoor_temp_sensor", room_entity) != room_entity):
        room = {"entity": room_entity, "status": "unknown", "reported_ts": None, "expires_ts": None}
    target = _target(hass, opts, house.get("target_c"), now)
    fit = house.get("fit") or {}
    cooldown = house.get("cooldown") or {}
    nights = cooldown.get("nights")
    return {
        "weather": {"entity": weather_entity},
        "price": {"kind": (source or {}).get("kind"), "entity": price_entity,
                  "reported_ts": _report(hass, price_entity, now)},
        "pv": {"configured": bool(ids) if isinstance(energy, Mapping) and "lines" in energy else None,
               "providers": pv_providers[:8]},
        "room": room,
        "target": target,
        "learning": {
            "heat_loss_ready": (bool(fit.get("published") and _finite(fit.get("ua_w_k")) and fit["ua_w_k"] > 0)
                                if fit else None),
            "nights": nights if isinstance(nights, int) and not isinstance(nights, bool) and nights >= 0 else None,
            "required_nights": MIN_NIGHTS,
            "room_history": cooldown.get("room_sensor") if isinstance(cooldown.get("room_sensor"), bool) else None,
            "capacity_ready": (bool(cooldown.get("published") and _finite(cooldown.get("capacity_kwh_k"))
                                    and cooldown["capacity_kwh_k"] > 0) if cooldown else None),
        },
    }
