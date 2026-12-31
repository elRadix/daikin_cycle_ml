"""A temporary ESPAltherma DHW hold, independently read from its paired unit.

The number is a weather-curve point, not the original fixed target.
An unknown or untrusted state never permits an automatic return.
"""
from __future__ import annotations

from datetime import datetime, timedelta, tzinfo
import math
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import emhass_loop, native_tank_curve
from .engine import dhw_comfort, dhw_schedule
from .engine.dhw_tank import DEFROSTING, HEATER, HEATING, observed
from .dhw_target_set import _number
from .native_liveness import current
from .native_provider import Blocked


def snapshot(usage: Any, entity: str, now: float) -> dict[str, Any] | None:
    """Exact control/feedback identity, held target and the pre-hold curve."""
    hass = usage.hass
    registry = er.async_get(hass)
    tank = usage.tank_entity()
    probe = registry.async_get(tank) if tank else None
    if not probe or probe.disabled_by:
        return None
    row = registry.async_get(entity)
    sensors = native_tank_curve.reading(hass, entity)
    if row is None or row.disabled_by or len(sensors) != 1:
        return None
    sensor = registry.async_get(sensors[0])
    if sensor is None or sensor.disabled_by:
        return None
    try:
        state, _ = current(hass, entity, now)
        (held,), _ = native_tank_curve.observe(hass, entity, sensor.entity_id, now)
    except (Blocked, ValueError):
        return None
    feedback = hass.states.get(sensor.entity_id)
    if (feedback is None or native_tank_curve.reason(state)
            or any(not 0 <= now - item.last_reported.timestamp() <= dhw_comfort.FRESH_S for item in (state, feedback))):
        return None
    attrs = state.attributes
    if attrs.get("ram_only") is not True or attrs.get("restoring") is not False or held == native_tank_curve.UNSURE:
        return None
    curve = [_number(state.state), _number(attrs.get("curve_low"))] if held == native_tank_curve.OWN else [
        _number(attrs.get("curve_orig_hi")), _number(attrs.get("curve_orig_lo"))]
    if any(v is None or not 0 <= v <= 90 for v in curve):
        return None
    return {"entity": entity, "sensor": sensor.entity_id, "scope": [row.id, row.device_id, row.config_entry_id,
        row.unique_id, sensor.id, sensor.unique_id, tank, probe.id, probe.unique_id], "curve": curve,
        "held": None if held == native_tank_curve.OWN else held}


def allowed(found: dict[str, Any], value: float) -> bool:
    """Check current installer limits and the control step immediately before dispatch."""
    low, high, step = (_number(found.get(key)) for key in ("min", "max", "step"))
    if low is None or high is None or step is None or step <= 0 or not low <= value <= high:
        return False
    steps = (value - low) / step
    return math.isfinite(steps) and abs(steps - round(steps)) <= 1e-6


def same_installation(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """The same exact registry route and pre-hold curve; no name-only match."""
    return all(before.get(key) == after.get(key) for key in ("entity", "sensor", "scope", "curve"))


def same_hold(before: dict[str, Any], after: dict[str, Any], goal: float | None) -> bool:
    return same_installation(before, after) and after.get("held") == goal


def plan(usage: Any, run: float, now: float, zone: tzinfo) -> dict[str, Any] | None:
    """Return the exact plan, an empty dict for proven removal, or None for unknown."""
    schedule = getattr(usage.coordinator, "dhw_schedule", None) or {}
    stamp = _number(schedule.get("ts"))
    if stamp is None or not 0 <= now - stamp <= dhw_comfort.SCHEDULE_FRESH_S or not usage.schedule_current():
        return None
    active = schedule.get("current") or {}
    if schedule.get("error") or active.get("selection_unverified") or not active.get("id") or not active.get("mode"):
        return None
    if active.get("enabled") is False:
        return {}
    if active.get("enabled") is not True or not isinstance(active.get("days"), dict):
        return None
    local = datetime.fromtimestamp(run, zone)
    actions: list[tuple[float, Any]] = []
    for offset in range(7):  # next week's identical start is not an end signal
        day = local.date() + timedelta(days=offset)
        midnight = datetime.combine(day, datetime.min.time(), zone).timestamp()
        for row in (active.get("days") or {}).get(dhw_schedule.WEEKDAYS[day.weekday()], []):
            try:
                hour, minute = map(int, row["time"].split(":"))
                if not 0 <= hour < 24 or not 0 <= minute < 60:
                    return None
                stamp = dhw_schedule.civil_stamp(midnight, hour * 3600 + minute * 60, zone)
            except (KeyError, AttributeError, TypeError, ValueError):
                return None
            if stamp is None:
                return None
            if stamp >= run:
                actions.append((stamp, row.get("action")))
    matches = [action for stamp, action in actions if stamp == run]
    if not matches or matches in (["turn_off"], ["off"]):
        return {}
    if schedule.get("source") != "schedule" or len(matches) != 1 or matches[0] is None:
        return None
    end = min((at for at, _ in actions if at > run), default=None)
    if end is None:
        return None
    return {"id": active["id"], "mode": active["mode"], "action": matches[0], "end": end}


def activity(usage: Any, now: float) -> bool | None:
    """Only matched live tank and controller samples establish the activity state."""
    plan = (getattr(usage.coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
    stamps = [_number(plan.get(key)) for key in ("as_of", "tank_sample_ts")]
    cache = getattr(usage, "cache", None)
    if any(stamp is None or not 0 <= now - stamp <= dhw_comfort.FRESH_S for stamp in stamps) or not cache:
        return None
    last = cache[-1]
    if not 0 <= now - last[0] <= dhw_comfort.FRESH_S or not observed(last[2]) or last[2] & DEFROSTING:
        return None
    if plan.get("heating") is True and last[2] & HEATING:
        return True
    if plan.get("heating") is False and not last[2] & (HEATING | HEATER):
        return False
    return None


def safe_idle(usage: Any, now: float) -> bool:
    return activity(usage, now) is False


def other_owner(usage: Any, found: dict[str, Any], now: float) -> bool:
    """The ordinary scheduled target must defer to a competing authorized controller."""
    coordinator = usage.coordinator
    water = getattr(coordinator, "dhw_usage", None) or {}
    if found.get("reason") is not None or (water.get("extra_boost") or {}).get("state") in ("scheduled", "active"):
        return True
    entry = getattr(coordinator, "entry", None)
    revision = (getattr(entry, "options", None) or {}).get(emhass_loop.DHW)
    return bool(entry is not None and revision and emhass_loop.tank_window(coordinator, entry.entry_id, revision, now))

def reported_after(hass: HomeAssistant, observed: dict[str, Any], at: float) -> bool:
    """A fresh report of both the control and its independent feedback."""
    return all((state := hass.states.get(observed[key])) is not None and
               state.last_reported.timestamp() > at for key in ("entity", "sensor"))

def valid_original(raw: Any) -> bool:
    """Reject malformed persisted ownership before consulting any equipment."""
    if not isinstance(raw, dict):
        return False
    scope, curve, held = raw.get("scope"), raw.get("curve"), raw.get("held")
    return (isinstance(raw.get("entity"), str) and raw["entity"].startswith("number.")
            and isinstance(raw.get("sensor"), str) and raw["sensor"].startswith("sensor.")
            and isinstance(scope, list) and len(scope) == 9 and all(isinstance(v, str) and v for v in scope)
            and isinstance(curve, list) and len(curve) == 2 and all(
                type(v) in (float, int) and math.isfinite(v) and 0 <= v <= 90 for v in curve)
            and (held is None or type(held) in (float, int) and math.isfinite(held) and 0 <= held <= 90))


def valid_lease(raw: Any) -> bool:
    if not isinstance(raw, dict) or not valid_original(raw.get("original")):
        return False
    numbers = ("run", "at", "goal")
    end, heat_start = raw.get("end"), raw.get("heat_start")
    return (raw.get("phase") in ("held", "returning", "uncertain")
            and all(type(raw.get(key)) in (float, int) and math.isfinite(raw[key]) and raw[key] >= 0 for key in numbers)
            and 0 <= raw["goal"] <= 90 and type(raw.get("seen_heat")) is bool
            and all(type(raw.get(key)) is int and 0 <= raw[key] <= 2 for key in ("tries", "recoveries"))
            and end is not None and type(end) in (int, float) and math.isfinite(end) and end > raw["run"]
            and isinstance(raw.get("plan"), dict) and raw["plan"].get("end") == end
            and (heat_start is None or type(heat_start) in (int, float) and math.isfinite(heat_start) and heat_start >= 0))
