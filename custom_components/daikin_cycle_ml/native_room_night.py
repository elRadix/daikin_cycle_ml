"""Which step of the night Room start/stop is in, for the card and the rooms of another system (#1642)."""
from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .engine import room_night
from .native_profiles import ROOM
from .native_provider import Blocked
from .native_quiet import local_minute
from .native_routes import observe

KEY = "room_night"          # in the control state: the night in which heating has been off


def heating_off(runtime: Any, now: float) -> bool:
    """Read from the heat pump, whoever switched it off. Without proof the rooms keep waiting."""
    route = runtime.live.routes.get(ROOM)
    try:
        return route is not None and observe(runtime.hass, route, now)[0] == ("off",)
    except Blocked:
        return False


def update(runtime: Any, rows: dict[str, Any], modes: dict[str, str]) -> dict[str, Any] | None:
    """None without a night target. ``night`` stays until the morning, also when heating starts again."""
    tracker, row, now = runtime.tracker, rows[ROOM], time.time()
    values = row["values"]
    found: dict[str, Any] | None = None
    if row["effective"] != "off" and room_night.hours(values.get(room_night.HOURS.name)):
        passed = room_night.since(values, local_minute(now))
        phase = room_night.DAY
        if passed is not None:
            began = (dt_util.as_local(dt_util.utc_from_timestamp(now)) - timedelta(minutes=passed)).date().isoformat()
            if tracker.state.get(KEY) != began and heating_off(runtime, now):
                tracker.note(KEY, began)
            phase = room_night.NIGHT if tracker.state.get(KEY) == began else room_night.WAITING
        start, end = values[room_night.HOURS.name].split("-")
        found = {"phase": phase, "night_c": float(values[room_night.SETPOINT.name]), "from": start, "until": end,
                 "acts": modes.get(ROOM) in ("act", "ask")}
    tracker.coordinator.room_night = found
    return found


def lowers(coordinator: Any) -> float | None:
    """The night target while Room start/stop steers to it."""
    found = getattr(coordinator, "room_night", None) or {}
    return found["night_c"] if found.get("acts") and found["phase"] != room_night.DAY else None


def lowered_auto(auto: dict[str, Any], coordinator: Any) -> dict[str, Any]:
    """Messages about a change name the target that DCM used."""
    night, target = lowers(coordinator), auto.get("room_setpoint_c")
    return auto if night is None else {**auto, "room_setpoint_c": night if target is None else min(night, target)}
