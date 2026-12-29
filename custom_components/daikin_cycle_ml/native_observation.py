"""Observation days per control function. Evidence only: nothing here can allow a write (#1537).

The days belong to the heat pump. Another target, mode, limit or controller
keeps them, and so does a pause. Only a different installation starts again.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from dataclasses import replace
from math import isfinite
from typing import Any

from .backtest_runner import readiness
from .engine import room_day, room_night
from .engine.native_heat_plan import Frame
from .engine.native_trim_advice import room_target
from .engine.price_shift import tariff_basis
from .engine.readiness import MIN_ADVISE_DAYS, act_allowed
from .native_journal import Journal, digest, encode
from .native_profiles import CURVE, GUARD, HOT, MILD, PRICE, ROOM, SCHEDULE, SUN, TRIM, installation
from .native_provider import Blocked, require
from .native_quiet import local_minute
from .native_routes import room_setpoint

KEY = "native.main.trim.observation.1"
PREFIX = "native.observation."
DAY = 86400
# Fixed rules on measured values need less proof than a prediction of the house or the weather.
NEED_DAYS = {ROOM: 3, MILD: 3, SCHEDULE: 3, HOT: 7, SUN: 7}
# Heating hours with a room and outdoor temperature that make a stored day count.
MIN_HOURS = 6
# Scans run far more often than this. Fewer writes spare the SD card.
EVERY = 300
_PROPOSED = {"consider_start": 1, "consider_stop": -1, "turnover_risk": 1, "quiet_window": 1, "review_boost": 1,
             "review_schedule_move": 1, "review_solar": 1, "review_price_window": 1}


def key_for(name: str, day: dict[str, Any]) -> str:
    """Fixed-rate efficiency is scored apart from dynamic prices."""
    if name == TRIM:
        return KEY
    return PREFIX + name + (".efficiency" if name == PRICE and tariff_basis(day) == "fixed" else "")


def settings(values: dict[str, Any]) -> str:
    """Identify what a pending prediction was made for."""
    return digest(encode(sorted((k, v) for k, v in values.items() if k != "backend_order")))


def source(runtime: Any, cycle: Any) -> str:
    return digest(encode(installation(runtime.hass, runtime.entry, cycle)))


def observe(journal: Journal, scope: str, now: float, stamp: float, error: float,
            band: float, valid: bool, key: str = KEY, progress: dict[str, Any] | None = None,
            using: str = "", every: float = 0) -> tuple[int, bool]:
    """Score only a subsequent independent room sample, never the prediction itself."""
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=rw", uri=True, timeout=5)) as db, db:
        db.execute("PRAGMA synchronous = NORMAL")  # #1557: learned data; no disk flush under the write lock
        def observation() -> tuple[dict[str, Any], bool]:
            row = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
            data: dict[str, Any] = {}
            if row:
                checksum, raw = json.loads(row[0])
                require(checksum == digest(raw), "history_invalid")
                data = json.loads(raw)
            if data and "seen" not in data:
                # Before #1537 the scope changed with every setting. This database has one heat pump.
                data = dict(scope=scope, since=data["since"], last=data["last"], scored=data["scored"],
                            seen=max(0, data["last"]-data["since"]), reset=None)
            if data.get("scope") != scope:
                data = dict(scope=scope, since=now, last=0, seen=0, scored=False, reset="scope" if data else None)
            if data["last"] > now or data.get("using") != using:
                # A prediction made with other settings or another clock cannot be scored.
                data.pop("pending", None)
            data["using"] = using
            data["last"] = data["last"] if data["last"] <= now else 0
            accepted = valid and type(stamp) in (float, int) and 0 <= now-stamp <= 120 and (
                stamp > data["last"] + every)
            return data, accepted

        data, accepted = observation()
        if accepted:
            # A different sample may have committed while acquiring the lock.
            db.execute("BEGIN IMMEDIATE")
            data, accepted = observation()
        if accepted:
            pending = data.get("pending")
            if pending and stamp-pending[0] >= 1800:
                if stamp-pending[0] <= 3600 and error*pending[1] > 0 and abs(error) > band:
                    data["scored"] = True
                del data["pending"]
            if abs(error) > band:
                data.setdefault("pending", [stamp, error])
            # A longer pause adds nothing. It does not take the earlier days away.
            if data["last"] and stamp-data["last"] <= DAY:
                data["seen"] += stamp-data["last"]
            data["since"] = min(data["since"], stamp)
            data["last"] = stamp
            raw = encode(data)
            db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                       (key, encode([digest(raw), raw]), now))
        days = int(data["seen"]//DAY)
        if progress is not None:
            # Consecutive scans of one recent observation do not mean learning paused.
            collecting = valid and now - data["last"] <= 120 + every
            progress.update(since=data["since"] if data["last"] else None, last=data["last"] or None,
                            reset=data["reset"], scored=data["scored"], collecting=collecting)
        return days, data["scored"]


def resting(auto: dict[str, Any]) -> bool:
    """No heating run, and nothing that asks the house for something else than comfort."""
    return (auto.get("heating") is False and auto.get("mode") != "cooling"
            and (auto.get("heating_schedule") or {}).get("block", "comfort") == "comfort")


def at_rest(frame: Frame, auto: dict[str, Any], held: bool = False) -> Frame:
    """The same readings, without asking for a heating run (#1766).

    Only for evidence and permission. A write keeps its own checks and waits for a settled run."""
    if frame.protections_clear or held or not resting(auto):
        return frame
    return replace(frame, protections_clear=True, running=False, elapsed_minutes=DAY / 60)


def _direction(name: str, hour: dict[str, Any], values: dict[str, Any], setpoint: Any) -> int:
    """What the function would have proposed in that hour with the settings of today."""
    room, outdoor = hour["room"], hour["t_out"]
    if name == TRIM:
        wanted = setpoint if values.get("follow_room_setpoint") else values["target_temp"]
        if wanted is None:
            return 0
        error = wanted - room
        return 0 if abs(error) <= values["deadband"] else 1 if error > 0 else -1
    if name == ROOM:
        minute = local_minute(hour["ts"])
        target = room_day.at(values, minute) or (setpoint if values.get("follow_room_setpoint") else values["setpoint"])
        if target is not None:
            target = room_night.lowered(values, target, minute)
        mild = not values["only_above_turnover"] or outdoor > values["turnover_fallback"]
        return -1 if target is not None and mild and room > target + values["hysteresis"] else 0
    if name == MILD:
        return int(outdoor > values["turnover_fallback"] and room > values["target_temp"] + values["hysteresis"])
    return 0


def warm(name: str, auto: dict[str, Any], values: dict[str, Any]) -> int:
    """A stop the function would propose for this house, also when heating is already off."""
    hour = dict(room=auto["room_c"], t_out=auto["outdoor_c"], ts=time.time())
    return _direction(name, hour, values, room_setpoint(auto))


def past(coordinator: Any, name: str, values: dict[str, Any], setpoint: Any = None) -> tuple[int, bool]:
    """Days and score from the measurements DCM already stored, at most 30 days old.

    A proposal counts when the next hour still showed the same deviation."""
    history = getattr(coordinator, "observation_history", None) or {}
    hours = [h for h in history.get("hours", ())
             if h["room"] is not None and h["t_out"] is not None and h["run"] > 0]
    per_day: dict[str, int] = {}
    for hour in hours:
        per_day[hour["day"]] = per_day.get(hour["day"], 0) + 1
    days = {day for day, count in per_day.items() if count >= MIN_HOURS}
    if name in (HOT, SUN):
        days = set(history.get("water_days", ())) | (days if name == SUN else set())
    if name == SUN and ((getattr(coordinator, "solar_plan", None) or {}).get("learning") or {}).get("advice_right"):
        return len(days), True      # the measured solar surplus of an advised window
    if name == HOT:     # the runs themselves: predicted and measured COP
        check = (getattr(coordinator, "dhw_schedule", None) or {}).get("cop_check") or {}
        return len(days), check.get("ok") is True
    scored = any(second["ts"] - first["ts"] == 3600 and (way := _direction(name, first, values, setpoint))
                 and way == _direction(name, second, values, setpoint) for first, second in zip(hours, hours[1:]))
    return len(days), scored


def gate(coordinator: Any, name: str, check: dict[str, Any], values: dict[str, Any], days: int, scored: bool,
         progress: dict[str, Any], *, eligible: bool = True, setpoint: Any = None) -> dict[str, Any]:
    """The longer of live and stored observations. They may cover the same days, so they are never added up."""
    before, proven = past(coordinator, name, values, setpoint)
    progress.update(past=before, scored=scored or proven)
    return act_allowed(check, bool(check["backtest"]), max(days, before), (scored or proven) and eligible,
                       NEED_DAYS.get(name, MIN_ADVISE_DAYS))


def trim_sample(tracker: Any, auto: dict[str, Any], values: dict[str, Any]) -> tuple[float, bool]:
    """The room deviation, and whether it can be judged: not in the first minutes of a heating run."""
    room: Any = auto.get("room_c")
    valid = (type(room) in (float, int) and 5 <= room <= 40
             and (resting(auto) or (auto.get("safe_to_adjust") is True and auto.get("heating") is True))
             and auto.get("defrost") is False
             and auto.get("curve_learning") is False and not tracker.state.get("held")
             and not any(time.time()-c["ts"] <= 1800 for c in tracker.state["changes"]))
    target = room_target(values, auto)
    if target is None or not valid:
        return 0, False
    return target - room, True


def trim_details(coordinator: Any, check: dict[str, Any]) -> dict[str, Any]:
    from .engine.heat_loss import MIN_DAYS
    from .engine.readiness import MIN_HISTORY_DAYS

    model = getattr(coordinator, "_heat_loss", None) or {}
    history = getattr(coordinator, "backtest", None) or {}
    return dict(history=history.get("history_days"), history_need=MIN_HISTORY_DAYS,
                heating=model.get("valid_days"), heating_need=MIN_DAYS, model=bool(model.get("published")),
                backtest=bool(check.get("backtest")))


def _usable(auto: dict[str, Any]) -> bool:
    values: tuple[Any, ...] = (auto.get("room_c"), auto.get("outdoor_c"))
    return (all(type(v) in (int, float) and isfinite(v) for v in values)
            and auto.get("defrost") is False and auto.get("curve_learning") is False)


async def record(runtime: Any, cycle: Any, rows: dict[str, Any], status: dict[str, Any]) -> None:
    """Count days for every function, also when it is off or has no connection yet."""
    coordinator = runtime.tracker.coordinator
    auto, stamp = cycle.attributes["automation"], coordinator.data.last_sample_ts
    day = getattr(coordinator, "day_plan", None) or {}
    decisions = {**((status.get("native_advice") or {}).get("decisions") or {}), **runtime.rest_proposals}
    checks = readiness(runtime.hass, coordinator, cycle.attributes["controls"])
    scope = source(runtime, cycle)
    for name, row in rows.items():
        if name in (GUARD, CURVE) or (name == TRIM and "native_trim" in status):
            continue
        reviewed = status["function_progress"].get(name)
        if reviewed and reviewed["progress"].get("last"):
            continue  # Counted this scan from the paired device.
        values = row["values"]
        if name == TRIM:
            error, valid = trim_sample(runtime.tracker, auto, values)
            band = values["deadband"]
        else:
            valid, band = _usable(auto), 0
            decision = str(decisions.get(name))
            error = _PROPOSED.get(decision, 1 if decision.startswith("deferred_for_") and name != ROOM else 0)
            if name == PRICE and tariff_basis(day) == "fixed":
                error = 0  # Its own check compares two heat plans first.
            if not error and valid and resting(auto):
                error = warm(name, auto, values)
        check = checks[MILD if name == SCHEDULE else name]
        progress: dict[str, Any] = {"backtest": bool(check["backtest"]), "ready": bool(check["complete"])}
        try:
            days, scored = await runtime.hass.async_add_executor_job(
                observe, runtime.journal, scope, time.time(), stamp, error, band, valid, key_for(name, day), progress,
                settings(values), EVERY)
        except Blocked:
            continue  # A damaged record stays untouched. The function itself reports it.
        result = gate(coordinator, name, check, values, days, scored, progress, setpoint=room_setpoint(auto))
        if name == TRIM:
            progress.update(trim_details(coordinator, check))
            # Display only. Without a connection nothing can be allowed.
            status["native_trim"] = dict(result, allowed=False, gated=True, progress=progress)
        else:
            status["function_progress"][name] = dict(advise_days=result["advise_days"], need_days=result["need_days"],
                                                     progress=progress)
