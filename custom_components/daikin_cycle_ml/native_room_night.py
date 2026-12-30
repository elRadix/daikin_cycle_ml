"""Which step of the night Room start/stop is in, for the card and the rooms of another system (#1642)."""
from __future__ import annotations

import json
import time
from datetime import timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .engine import room_day, room_night
from .native_profiles import ROOM
from .native_provider import Blocked
from .native_quiet import local_minute
from .native_routes import observe, room_learned, room_setpoint

KEY = "room_night"          # in the control state: the night in which heating has been off
COLD_KEY = "room_night_cold"  # scoped cold latch, persisted across coordinator reloads
READY_KEY = "room_night_ready"  # the night whose warm-up began, and how early (#1923)
DAY_KEY = "room_day_c"  # the followed target of the last day: a thermostat with its own night lowers it (#1923)


def cold_scope(values: dict[str, Any], now: float) -> str | None:
    passed = room_night.since(values, local_minute(now))
    if passed is None or not values.get("only_above_turnover"):
        return None
    began = (dt_util.as_local(dt_util.utc_from_timestamp(now)) - timedelta(minutes=passed)).date().isoformat()
    return json.dumps([began, values[room_night.HOURS.name], float(values[room_night.SETPOINT.name]),
                       float(values["turnover_fallback"])], separators=(",", ":"))


def cold_latched(tracker: Any, values: dict[str, Any], outdoor: float | None, now: float) -> bool:
    scope = cold_scope(values, now)
    return scope is not None and room_night.cold(values, outdoor, was=tracker.state.get(COLD_KEY) == scope)


def ready_scope(values: dict[str, Any], passed: int, now: float) -> str:
    began = (dt_util.as_local(dt_util.utc_from_timestamp(now)) - timedelta(minutes=passed)).date().isoformat()
    return f"{began} {values[room_night.HOURS.name]} {float(values[room_night.SETPOINT.name])}|"


def day_target(tracker: Any, values: dict[str, Any], target: float | None, now: float) -> float | None:
    """The target to be warm at. At night a followed thermostat may show its own night target."""
    kept = tracker.state.get(DAY_KEY)
    if (target is None or not kept or not values.get("follow_room_setpoint") or values.get(room_night.READY.name) is not True
            or room_night.since(values, local_minute(now)) is None):
        return target
    return max(target, float(kept))


def night_lead(tracker: Any, values: dict[str, Any], target: float | None, room_c: Any, now: float) -> int | None:
    """Minutes the night ends earlier. A warm-up that began keeps its time: the room gets warmer, so less would seem needed."""
    if values.get(room_night.READY.name) is not True:
        return 0
    minute = local_minute(now)
    passed, saved = room_night.since(values, minute), tracker.state.get(READY_KEY) or ""
    if passed is not None and saved.startswith(ready_scope(values, passed, now)) and (kept := saved.rsplit("|", 1)[1]).isdecimal():
        return min(int(kept), room_night.LONG_MIN)
    return room_night.lead(values, day_target(tracker, values, target, now), room_c, minute, room_learned(tracker.coordinator))


def frame_lead(tracker: Any, values: dict[str, Any], frame: Any, now: float) -> int:
    target = frame.target_c if values.get("follow_room_setpoint") else float(values["setpoint"])
    return night_lead(tracker, values, target, frame.room_c, now) or 0


def heating_off(runtime: Any, now: float) -> bool:
    """Read from the heat pump, whoever switched it off. Without proof the rooms keep waiting."""
    route = runtime.live.routes.get(ROOM)
    try:
        return route is not None and observe(runtime.hass, route, now)[0] == ("off",)
    except Blocked:
        return False


def measured(coordinator: Any) -> tuple[float | None, float | None]:
    """Heat loss (kW/K) once DCM publishes it, and the COP of the heating hours it stored."""
    model = getattr(coordinator, "_heat_loss", None) or {}
    hours = [h for h in (getattr(coordinator, "observation_history", None) or {}).get("hours", ()) if h["el"] > 0 and h["cop"]]
    used = sum(h["el"] for h in hours)
    ua = model.get("ua_w_k") if model.get("published") else None
    return ua / 1000 if ua else None, sum(h["el"] * h["cop"] for h in hours) / used if used else None


def update(runtime: Any, rows: dict[str, Any], modes: dict[str, str], auto: dict[str, Any]) -> dict[str, Any] | None:
    """None without a night target. ``night`` stays until the morning, also when heating starts again.

    Below the turnover limit the night does not count: ``cold`` (#1906)."""
    tracker, row, now = runtime.tracker, rows[ROOM], time.time()
    values = row["values"]
    found: dict[str, Any] | None = None
    latch = ""
    by_day = room_day.at(values, local_minute(now)) if row["effective"] != "off" else None
    acts = modes.get(ROOM) in ("act", "ask")
    # Keep advisory comparison inputs separate from the shared control target.
    tracker.coordinator.room_day_target = by_day if acts else None
    several = row["effective"] != "off" and bool(room_day.rows(values.get(room_day.TARGETS.name)))
    tracker.coordinator.room_targets = dict(values) if several else None
    tracker.coordinator.room_night_lead = 0
    if row["effective"] == "off":
        tracker.coordinator.room_rules = None
    if row["effective"] != "off" and room_night.hours(values.get(room_night.HOURS.name)):
        target = room_setpoint(auto) if values["follow_room_setpoint"] else float(values["setpoint"])
        lead = night_lead(tracker, values, target, auto.get("room_c"), now)
        tracker.coordinator.room_night_lead = earlier = lead or 0
        whole, passed = (room_night.since(values, local_minute(now), early) for early in (0, earlier))
        if whole is not None and passed is None and not (tracker.state.get(READY_KEY) or "").startswith(
                scope := ready_scope(values, whole, now)):
            tracker.note(READY_KEY, f"{scope}{earlier}")
        if (whole is None and values.get(room_night.READY.name) is True and values["follow_room_setpoint"]
                and target is not None and tracker.state.get(DAY_KEY) != target):
            tracker.note(DAY_KEY, target)
        phase = room_night.DAY
        if passed is not None and cold_latched(tracker, values, auto.get("outdoor_c"), now):
            phase = room_night.COLD
            latch = cold_scope(values, now) or ""
            if tracker.state.get(KEY):
                tracker.note(KEY, "")            # milder again: the rooms first wait for the run that goes on
        elif passed is not None:
            began = (dt_util.as_local(dt_util.utc_from_timestamp(now)) - timedelta(minutes=passed)).date().isoformat()
            if tracker.state.get(KEY) != began and heating_off(runtime, now):
                tracker.note(KEY, began)
            phase = room_night.NIGHT if tracker.state.get(KEY) == began else room_night.WAITING
        start, end = values[room_night.HOURS.name].split("-")
        found = {"phase": phase, "night_c": float(values[room_night.SETPOINT.name]), "from": start,
                 "until": room_night.clock(end, earlier), "acts": acts}
        if values.get(room_night.READY.name) is True:
            found.update(ready=end, lead_min=lead)
        ua, cop = measured(tracker.coordinator)
        # With several targets a day the card compares the whole day (#1912), so one figure and not two.
        found["advice"] = None if phase == room_night.COLD or several else room_night.advice(
            values, day_target(tracker, values, target, now), room_learned(tracker.coordinator), ua_kw_k=ua, cop=cop, earlier=earlier)
    if tracker.state.get(COLD_KEY, "") != latch:
        tracker.note(COLD_KEY, latch)
    tracker.coordinator.room_night = found
    return found


def lowers(coordinator: Any) -> float | None:
    """The night target while Room start/stop steers to it."""
    found = getattr(coordinator, "room_night", None) or {}
    return found["night_c"] if found.get("acts") and found["phase"] in (room_night.WAITING, room_night.NIGHT) else None


def lowered_auto(auto: dict[str, Any], coordinator: Any) -> dict[str, Any]:
    """Messages about a change name the target that DCM used."""
    night, target, by_day = lowers(coordinator), auto.get("room_setpoint_c"), getattr(coordinator, "room_day_target", None)
    if by_day is not None:
        auto, target = {**auto, "room_setpoint_c": by_day}, by_day
    return auto if night is None else {**auto, "room_setpoint_c": night if target is None else min(night, target)}
