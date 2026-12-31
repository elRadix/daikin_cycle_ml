"""Empty-tank fallback for an existing native Move profile. No writer or extra run."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.util import dt as dt_util

from .const import ATTR_BUH_STEP1, ATTR_BUH_STEP2, ATTR_DEFROST_OPERATION, MODE_COOLING, MODE_DHW, tolerant_on
from .engine import dhw_comfort as dc
from .engine.dhw_boost import MOVE_LEAD_S
from .engine.dhw_schedule import LEGIONELLA_DAYS, WEEKDAYS, WINDOW


def clear(schedule: dict[str, Any], now: float, end: float) -> bool:
    """Positive, recent heat evidence and a known timer through the entire interval."""
    info = schedule.get("legionella") or {}
    fields = info.get("scheduled") or {}
    last = dc._num(info.get("last_hot_ts"))
    return (last is not None and last <= now < end <= last + LEGIONELLA_DAYS * 86400
            and (info.get("status") == "off" or dc._num(fields.get("interval")) in range(8))
            and dc.hygiene_clear(schedule, now, end, dt_util.get_default_time_zone()))


def cold(water: dict[str, Any], now: float) -> bool:
    if (water.get("status") != "low" or water.get("reason") != "reserve_low"
            or (water.get("next") or {}).get("reason") != "reserve" or water.get("heating") is not False
            or dc._num(water.get("reserve_kwh")) != 0):
        return False
    upper = water.get("second_probe_display") or {}
    if water.get("tank_layout_r8t_upper") is not True or not upper:
        return False
    samples = [(water.get("tank_c"), water.get("tank_sample_ts")), (water.get("tank_c"), water.get("as_of"))]
    samples.append((upper.get("temp_c"), upper.get("reported_ts")))
    for value, stamp in samples:
        temp, ts = dc._num(value), dc._num(stamp)
        if temp is None or ts is None or not 0 <= temp < dc.MIN_USE_C or not 0 <= now - ts <= 120:
            return False
    return True


def available(hass: Any, coordinator: Any, now: float, end: float) -> bool:
    """Check the live installer settings as well as the schedule used for planning."""
    from .dhw_target import hygiene_schedule

    snap = getattr(coordinator, "data", None)
    for key in ("last_success_ts", "last_sample_ts"):
        stamp = dc._num(getattr(snap, key, None))
        if stamp is None or not 0 <= now - stamp <= 120:
            return False
    attrs = getattr(snap, "attrs", None) or {}
    return (getattr(snap, "mode", None) not in (MODE_COOLING, MODE_DHW)
            and not getattr(snap, "boiler_active", False)
            and not any(tolerant_on(attrs.get(key)) for key in (ATTR_DEFROST_OPERATION, ATTR_BUH_STEP1, ATTR_BUH_STEP2, "BSH"))
            and clear(coordinator.dhw_schedule, now, end)
            and clear(hygiene_schedule(hass, coordinator, now), now, end))


def earlier(coordinator: Any, now: float, ahead: float) -> dict[str, Any] | None:
    """Choose only a checked, fitting earlier slot of the very next run on this civil day."""
    usage = getattr(coordinator, "dhw_usage", None) or {}
    water = usage.get("comfort_plan") or {}
    schedule = coordinator.dhw_schedule
    move = schedule.get("move_plan") or {}
    compare = move.get("compare") or {}
    planned = water.get("scheduled_reheat") or {}
    original = dc._num(compare.get("usual_ts"))
    zone = dt_util.get_default_time_zone()
    if (move.get("reason") != "no_gain" or compare.get("by") or move.get("boost") or not cold(water, now)
            or (usage.get("extra_boost") or {}).get("state") != "idle"
            or (usage.get("extra_boost") or {}).get("act_blocked") == "storage_unavailable"
            or ((usage.get("week_plan") or {}).get("request") or {}).get("state") == "wait"
            or schedule.get("source") != "schedule" or compare.get("ts") != schedule.get("ts")
            or planned.get("as_of") != schedule.get("ts") or original is None
            or original != planned.get("start_ts") or original != (move.get("next_reheat") or {}).get("ts")
            or original != dc._schedule(now, zone, schedule)):
        return None
    today = datetime.fromtimestamp(now, zone)
    weekday = WEEKDAYS[today.weekday()]
    if compare.get("weekday") != weekday or datetime.fromtimestamp(original, zone).date() != today.date():
        return None
    for row in compare.get("starts") or ():
        start = dc._num(row.get("ts"))
        if (row.get("why", "unknown") is not None or start is None or not MOVE_LEAD_S <= start - now <= ahead
                or not start < original <= start + ahead):
            continue
        slot = datetime.fromtimestamp(start, zone)
        if WINDOW[0] <= slot.hour * 3600 <= WINDOW[1] and slot.minute == slot.second == 0 and slot.timestamp().is_integer():
            if not available(coordinator.hass, coordinator, now, original + 3600):
                return None
            return {"weekday": weekday, "start_ts": start, "reheat_ts": original, "kind": "reserve"}
    return None
