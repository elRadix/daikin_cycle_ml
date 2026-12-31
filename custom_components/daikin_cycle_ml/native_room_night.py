"""Which step of the night Room start/stop is in, for the card and the rooms of another system (#1642)."""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime
from typing import Any

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_ROOM_SETPOINT_C, CONF_ROOM_SETPOINT_ENTITY, MODE_DHW
from .engine import room_day, room_night
from .native_decisions import finite
from .native_profiles import ROOM
from .native_provider import Blocked
from .native_quiet import local_minute
from .native_routes import observe, room_learned, room_setpoint

KEY = "room_night"          # in the control state: the night in which heating has been off
COLD_KEY = "room_night_cold"  # scoped cold latch and since when, 0 once it holds until the morning (#1977)
READY_KEY = "room_night_ready"  # the night whose warm-up began, and how early (#1923)
DAY_KEY = "room_day_c"  # the followed target of the last day: a thermostat with its own night lowers it (#1923)
DAY_SCOPE_KEY = "room_day_scope"  # binding of the remembered thermostat target
WARM_KEY = "room_warm"  # the last warm-up: due and goal while it runs, then how late it was; shift for the next nights
NEAR_K, GAP_S, LATEST_S = 0.1, 600, 7200
COLD_S = 120  # one wrong outdoor value must not cost the whole night


def _night_date(window: room_night.CivilNight) -> str:
    return datetime.fromtimestamp(window.start, dt_util.get_default_time_zone()).date().isoformat()


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def target_scope(tracker: Any, values: dict[str, Any]) -> str | None:
    """Identify the followed target; a fixed target does not have a night of its own."""
    if not values.get("follow_room_setpoint"):
        return None
    c = tracker.coordinator
    opts = getattr(c, "options", None) or {}
    entity = opts.get(CONF_ROOM_SETPOINT_ENTITY)
    hass = getattr(c, "hass", None) or getattr(tracker, "hass", None)
    if entity:
        reg = er.async_get(hass).async_get(entity) if hass is not None else None
        return _digest(["entity", entity, reg.id if reg is not None else None])
    if opts.get(CONF_ROOM_SETPOINT_C) is not None:
        return None
    # The controller can have a schedule as well. Bind to the installed
    # source/entry rather than retaining a number across source replacement.
    entry = getattr(c, "entry", None)
    data = getattr(entry, "data", None) or {}
    source = getattr(c, "source_entity", None) or data.get("source_sensor")
    reg = er.async_get(hass).async_get(source) if hass is not None and source else None
    return _digest(["controller", getattr(entry, "entry_id", None), data.get("source_type"), source,
                    reg.id if reg is not None else None, data.get("p1p2_prefix")])


def _civil(values: dict[str, Any], now: float, *, adjacent: str = "") -> room_night.CivilNight | None:
    return room_night.civil_night(values, now, dt_util.get_default_time_zone(), adjacent=adjacent)


def cold_scope(values: dict[str, Any], now: float) -> str | None:
    window = _civil(values, now)
    if window is None or not values.get("only_above_turnover"):
        return None
    return json.dumps([_night_date(window), values[room_night.HOURS.name], float(values[room_night.SETPOINT.name]),
                       float(values["turnover_fallback"])], separators=(",", ":"))


def cold_since(tracker: Any, scope: str | None) -> int | None:
    """Since when this night is too cold: 0 when that holds until the morning, None when it is not."""
    kept, _, since = (tracker.state.get(COLD_KEY) or "").rpartition("|")
    return int(since) if scope is not None and kept == scope and since.isdecimal() else None


def cold_latched(tracker: Any, values: dict[str, Any], outdoor: float | None, now: float) -> bool:
    """A cold night stays cold: the outdoor sensor drops at each start of the unit and recovers after it (#1977)."""
    scope = cold_scope(values, now)
    since = cold_since(tracker, scope)
    return scope is not None and (since == 0 or room_night.cold(values, outdoor, was=since is not None))


def ready_scope(values: dict[str, Any], window: room_night.CivilNight) -> str:
    """The same physical night, not simply the same repeated wall hour."""
    return _digest([window.start, window.end, values[room_night.HOURS.name]]) + "|"


def _source_lead_scope(tracker: Any, values: dict[str, Any], window: room_night.CivilNight) -> str:
    # An explicit target change must not reuse a lead calculated for another
    # target. Release of the external signal itself remains monotonic.
    scope = target_scope(tracker, values) or _digest(["fixed", values.get("setpoint"),
        (getattr(tracker.coordinator, "options", None) or {}).get(CONF_ROOM_SETPOINT_C)])
    inputs = _digest([scope, values[room_night.SETPOINT.name], values.get(room_day.TARGETS.name)])
    return ready_scope(values, window) + inputs + "|"


def released(tracker: Any, values: dict[str, Any], window: room_night.CivilNight) -> bool:
    saved = tracker.state.get(READY_KEY) or ""
    if saved.startswith(ready_scope(values, window)) and saved.rsplit("|", 1)[1].isdecimal():
        return True
    # A previous-version receipt has no source binding. It must not lend
    # its lead to the new source, but never close the rooms again this night.
    legacy = f"{_night_date(window)} {values[room_night.HOURS.name]} {float(values[room_night.SETPOINT.name])}|"
    return saved.startswith(legacy) and saved.rsplit("|", 1)[1].isdecimal()


def day_target(tracker: Any, values: dict[str, Any], target: float | None, now: float) -> float | None:
    """Remember only a daytime target from the same currently followed source."""
    kept = tracker.state.get(DAY_KEY)
    scope = target_scope(tracker, values)
    if (target is None or not kept or scope is None or tracker.state.get(DAY_SCOPE_KEY) != scope
            or values.get(room_night.READY.name) is not True or _civil(values, now) is None):
        return target
    return max(target, float(kept))


def night_lead(tracker: Any, values: dict[str, Any], target: float | None, room_c: Any, now: float) -> int | None:
    """Physical minutes before the ready instant; retain a begun same-source warm-up."""
    if values.get(room_night.READY.name) is not True:
        return 0
    window = _civil(values, now)
    saved = tracker.state.get(READY_KEY) or ""
    if (window is not None and saved.startswith(_source_lead_scope(tracker, values, window))
            and (kept := saved.rsplit("|", 1)[1]).isdecimal()):
        return min(int(kept), room_night.LONG_MIN, max(0, window.minutes - 1))
    upcoming = window or _civil(values, now, adjacent="next")
    return room_night.lead(values, day_target(tracker, values, target, now), room_c, local_minute(now),
                           room_learned(tracker.coordinator), active=window is not None,
                           duration_min=upcoming.minutes if upcoming else None, shift=warm_shift(tracker))


def warm_shift(tracker: Any) -> int:
    return int((tracker.state.get(WARM_KEY) or {}).get("shift", 0))


def begin_warm_up(tracker: Any, goal: float, room_c: Any, due: float) -> None:
    if finite(room_c) and room_c < goal - NEAR_K:
        tracker.note(WARM_KEY, {"goal": goal, "due": due, "shift": warm_shift(tracker)})


def follow_warm_up(tracker: Any, auto: dict[str, Any], now: float) -> None:
    """When was it really warm? Only a warm-up that DCM saw from start to end, without hot water in between, moves the next start."""
    row, room_c = tracker.state.get(WARM_KEY) or {}, auto.get("room_c")
    seen = getattr(tracker.coordinator, "room_warm_seen", 0.0)
    if finite(room_c):
        tracker.coordinator.room_warm_seen = now
    if "goal" not in row:
        return
    shift = warm_shift(tracker)
    if not 0 <= now - seen <= GAP_S:                      # a restart, a clock change or no room temperature
        tracker.note(WARM_KEY, {"shift": shift})
    elif finite(room_c):
        ran = bool(row.get("ran") or auto.get("heating"))
        water = bool(row.get("water") or (auto.get("running") and auto.get("mode") == MODE_DHW))
        found = {**row, "ran": ran, "water": water}
        if room_c >= row["goal"] - NEAR_K or now >= row["due"] + LATEST_S:
            late = round((min(now, row["due"] + LATEST_S) - row["due"]) / 60)
            found = {"due": row["due"], "late": late, "shift": room_night.shifted(shift, late) if ran and not water else shift}
        if found != row:
            tracker.note(WARM_KEY, found)


def last_warm(tracker: Any, now: float) -> dict[str, Any] | None:
    """The last morning, for the card. ``warm`` is None when it was still too cold two hours later."""
    row = tracker.state.get(WARM_KEY) or {}
    if "late" not in row or "due" not in row or now - row["due"] > 86400:
        return None
    due, warm = (dt_util.as_local(dt_util.utc_from_timestamp(row["due"] + late * 60)).strftime("%H:%M") for late in (0, row["late"]))
    return {"goal": due, "warm": warm if row["late"] * 60 < LATEST_S else None}


def active_at(tracker: Any, values: dict[str, Any], now: float, lead: int) -> bool:
    """Use one real-time window for native control, comparisons and the external signal."""
    window = _civil(values, now)
    return bool(window is not None and (values.get(room_night.READY.name) is not True
                or (not released(tracker, values, window) and now < window.release(lead))))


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
    scope_cold = cold_scope(values, now)
    since = cold_since(tracker, scope_cold)
    latch = f"{scope_cold}|0" if since == 0 else ""       # also while the function is off for a moment
    by_day = room_day.at(values, local_minute(now)) if row["effective"] != "off" else None
    acts = modes.get(ROOM) in ("act", "ask")
    scheduled = row["effective"] != "off" and bool(room_night.hours(values.get(room_night.HOURS.name)))
    # A morning is eligible only while DCM continues steering it. Preserve
    # earlier learning, but permanently abandon a measurement after losing
    # authority, even when Act resumes before the room reaches its target.
    if ("goal" in (tracker.state.get(WARM_KEY) or {}) and
            (not acts or not scheduled or values.get(room_night.READY.name) is not True)):
        tracker.note(WARM_KEY, {"shift": warm_shift(tracker)})
    # Keep advisory comparison inputs separate from the shared control target.
    tracker.coordinator.room_day_target = by_day if acts else None
    several = row["effective"] != "off" and bool(room_day.rows(values.get(room_day.TARGETS.name)))
    tracker.coordinator.room_targets = dict(values) if several else None
    tracker.coordinator.room_night_lead = 0
    if row["effective"] == "off":
        tracker.coordinator.room_rules = None
    if scheduled:
        target = room_setpoint(auto) if values["follow_room_setpoint"] else float(values["setpoint"])
        scope = target_scope(tracker, values)
        # A source observed to change must not revive another source's
        # daytime value later, even if the previous source is reselected.
        if tracker.state.get(DAY_KEY) is not None and tracker.state.get(DAY_SCOPE_KEY) != scope:
            tracker.note(DAY_KEY, None)
            tracker.note(DAY_SCOPE_KEY, None)
        lead = night_lead(tracker, values, target, auto.get("room_c"), now)
        tracker.coordinator.room_night_lead = earlier = lead or 0
        window = _civil(values, now)
        active = active_at(tracker, values, now, earlier)
        if window is not None and not active:
            lead_scope = _source_lead_scope(tracker, values, window)
            if not (tracker.state.get(READY_KEY) or "").startswith(lead_scope):
                was_released = released(tracker, values, window)
                # Preserve the physical release, but attach the current
                # source's freshly evaluated lead, never the older receipt.
                tracker.note(READY_KEY, f"{lead_scope}{earlier}")
                goal = room_night.goal(values, day_target(tracker, values, target, now))
                if was_released:
                    # Rebinding the lead must not start another measurement
                    # partway through this already released morning.
                    if "goal" in (tracker.state.get(WARM_KEY) or {}):
                        tracker.note(WARM_KEY, {"shift": warm_shift(tracker)})
                elif acts and earlier and goal is not None and not cold_latched(tracker, values, auto.get("outdoor_c"), now):
                    begin_warm_up(tracker, goal, auto.get("room_c"), window.end)
        elif window is None and values.get(room_night.READY.name) is True:
            # At the normal deadline (including a zero-minute lead), a
            # previously signalled night is over even if the clock rolls back.
            previous = _civil(values, now, adjacent="previous")
            if previous is not None and tracker.state.get(KEY) == _night_date(previous) and not released(tracker, values, previous):
                tracker.note(READY_KEY, f"{_source_lead_scope(tracker, values, previous)}0")
        if (window is None and values.get(room_night.READY.name) is True and scope is not None
                and target is not None and (tracker.state.get(DAY_KEY) != target or tracker.state.get(DAY_SCOPE_KEY) != scope)):
            tracker.note(DAY_KEY, target)
            tracker.note(DAY_SCOPE_KEY, scope)
        follow_warm_up(tracker, auto, now)
        phase = room_night.DAY
        if active and cold_latched(tracker, values, auto.get("outdoor_c"), now):
            phase = room_night.COLD
            outdoor = auto.get("outdoor_c")
            sure = since is not None and now - since >= COLD_S and finite(outdoor)
            latch = f"{scope_cold}|{0 if since == 0 or sure else int(now) if since is None else since}"
            if tracker.state.get(KEY):
                tracker.note(KEY, "")
            # only a wrong value: the rooms first wait for the run that goes on
        elif active and window is not None:
            began = _night_date(window)
            if tracker.state.get(KEY) != began and heating_off(runtime, now):
                tracker.note(KEY, began)
            phase = room_night.NIGHT if tracker.state.get(KEY) == began else room_night.WAITING
        start, end = values[room_night.HOURS.name].split("-")
        upcoming = window or _civil(values, now, adjacent="next")
        until = (datetime.fromtimestamp(upcoming.release(earlier), dt_util.get_default_time_zone()).strftime("%H:%M")
                 if upcoming is not None else room_night.clock(end, earlier))
        found = {"phase": phase, "night_c": float(values[room_night.SETPOINT.name]), "from": start,
                 "until": until, "acts": acts}
        if values.get(room_night.READY.name) is True:
            found.update(ready=end, lead_min=lead, last=last_warm(tracker, now))
        ua, cop = measured(tracker.coordinator)
        # With several targets a day the card compares the whole day (#1912), so one figure and not two.
        found["advice"] = None if phase == room_night.COLD or several else room_night.advice(
            values, day_target(tracker, values, target, now), room_learned(tracker.coordinator),
            ua_kw_k=ua, cop=cop, earlier=earlier, civil=upcoming, zone=dt_util.get_default_time_zone())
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
