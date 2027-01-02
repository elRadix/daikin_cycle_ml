"""A tank temperature through ESPAltherma, on top of the unit's own curve (#1581).

ESPAltherma writes the hot-water curve of the unit. Its number shows one point
of that curve, not a fixed tank temperature: writing the old number back would
leave a flat curve. So DCM lets ESPAltherma hold a target in the working memory
and gives the curve back with ESPAltherma's own restore button. The unit's own
setpoint reading on the service port confirms both.
"""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .engine.dhw_comfort import hygiene_clear
from .native_decisions import finite
from .native_liveness import current
from .native_provider import Blocked, require

OWN = -1.0          # the unit follows its own curve
UNSURE = 0.0        # a command is under way, or the unit does not follow it
NEAR_K = 1.0        # the firmware works in whole degrees, the reading has decimals
_READING = "_dhw_setpoint"


def reading(hass: HomeAssistant, target: str) -> list[str]:
    """The unit's own hot-water setpoint, read by the same ESPAltherma."""
    registry = er.async_get(hass)
    row = registry.async_get(target)
    if not row or not row.device_id or row.domain != "number":
        return []
    return [r.entity_id for r in er.async_entries_for_device(registry, row.device_id)
            if r.domain == "sensor" and r.platform == row.platform and r.config_entry_id == row.config_entry_id
            and r.unique_id.endswith(_READING)]


def holds(hass: HomeAssistant, route: Any) -> bool:
    """Is this the route that holds a target over the curve?"""
    return bool(route.backend == "espaltherma_v2" and route.role == "target" and len(route.targets) == 1
                and route.sensors == tuple(reading(hass, route.targets[0])))


def _values(state: State | None) -> dict[str, Any]:
    attrs = state.attributes if state else {}
    require(state and all(finite(attrs.get(key)) for key in ("held", "effective", "ceiling", "curve_low", "curve_orig_hi", "curve_orig_lo"))
            and type(attrs.get("restoring")) is bool, "ram_target_unverified")
    return dict(attrs)


def reason(state: State | None) -> str:
    """Why a new target cannot be held. A held target can always go back."""
    try:
        attrs = _values(state)
        assert state
        if attrs["held"] >= 0:
            return ""
        require(attrs.get("ram_only") is True, "ram_target_unverified")
        require(not attrs["restoring"], "waiting_readback")
        # ESPAltherma restores the curve it recorded before its first write, not a later one of the user.
        kept = attrs["curve_orig_hi"], attrs["curve_orig_lo"]
        require(kept[0] < 0 or kept == (float(state.state), attrs["curve_low"]), "tank_curve_changed")
    except Blocked as error:
        return str(error)
    except ValueError:
        return "ram_target_unverified"
    return ""


def own_c(state: State | None) -> float:
    """What the thermostat of the unit aims for now."""
    return float(_values(state)["effective"])


def ceiling_c(state: State | None) -> float:
    """What the heat pump reaches by itself at this outdoor temperature."""
    return float(_values(state)["ceiling"])


def observe(hass: HomeAssistant, target: str, sensor: str, now: float) -> tuple[tuple[float], float]:
    """The held target once the unit follows it, OWN once it has its curve back, or UNSURE."""
    state = hass.states.get(target)
    require(state and state.state not in ("unknown", "unavailable"), "target_offline")
    state, _ = current(hass, target, now)
    attrs = _values(state)
    unit, seen = current(hass, sensor, now)
    require(unit.attributes.get("unit_of_measurement") == "°C", "feedback_disagrees")
    held, aims, effective = float(attrs["held"]), float(unit.state), float(attrs["effective"])
    if held < 0:
        # Leaving the working-memory mode saves the held target in the unit: its curve is not back yet.
        kept = attrs.get("ram_only") is not True and attrs["curve_orig_hi"] >= 0
        # On its own curve the thermostat can aim for a lower reheat setpoint; the reading then shows the curve (#2035).
        follows_curve = False
        try:
            curve = float(state.state), float(attrs["curve_low"])
            # Unknown (-1) or invalid curve points cannot prove a return.
            follows_curve = (all(0 <= point <= 90 for point in curve)
                             and min(curve) - NEAR_K <= aims <= max(curve) + NEAR_K)
        except ValueError:
            pass  # The independent effective-setpoint check below is unchanged.
        back = not attrs["restoring"] and not kept and (abs(aims - effective) <= NEAR_K or follows_curve)
        return (OWN if back else UNSURE,), seen
    follows = min(held, float(attrs["ceiling"]))
    return (held if abs(effective - follows) <= NEAR_K and abs(aims - follows) <= NEAR_K else UNSURE,), seen


def hygiene(coordinator: Any, state: State | None, now: float) -> bool:
    """A new target stays away from the disinfection. The unit's own curve may always come back."""
    if _values(state)["held"] >= 0:
        return True
    from .dhw_target import hygiene_schedule  # noqa: PLC0415
    hass = getattr(coordinator, "hass", None)
    return hass is not None and hygiene_clear(hygiene_schedule(hass, coordinator, now), now, now + 3600, dt_util.get_default_time_zone())


def restore_call(hass: HomeAssistant, target: str) -> dict[str, Any]:
    """The button appears once ESPAltherma holds a target, so it is looked up when it is needed."""
    registry = er.async_get(hass)
    row = registry.async_get(target)
    button = registry.async_get_entity_id("button", row.platform, row.unique_id + "_restore") if row else None
    restore = registry.async_get(button) if button else None
    state = hass.states.get(button) if button else None
    require(row and row.device_id and row.config_entry_id and restore and not restore.disabled_by
            and (restore.device_id, restore.config_entry_id) == (row.device_id, row.config_entry_id)
            and state and state.state != "unavailable", "restore_unavailable")
    return {"entity_id": button}
