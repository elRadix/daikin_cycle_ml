"""Observation days per control function. Evidence only: nothing here can allow a write (#1537).

The days belong to the heat pump. Another target, mode, limit or controller
keeps them, and so does a pause. Only a different installation starts again.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from math import isfinite
from typing import Any

from .backtest_runner import readiness
from .engine.readiness import act_allowed
from .native_journal import Journal, digest, encode
from .native_profiles import CURVE, GUARD, MILD, PRICE, ROOM, SCHEDULE, TRIM, installation
from .native_provider import Blocked, require

KEY = "native.main.trim.observation.1"
PREFIX = "native.observation."
DAY = 86400
# Scans run far more often than this. Fewer writes spare the SD card.
EVERY = 300
_PROPOSED = {"consider_start": 1, "consider_stop": -1, "turnover_risk": 1, "quiet_window": 1, "review_boost": 1,
             "review_schedule_move": 1, "review_solar": 1, "review_price_window": 1}


def key_for(name: str, day: dict[str, Any]) -> str:
    """Fixed-rate efficiency is scored apart from dynamic prices."""
    if name == TRIM:
        return KEY
    return PREFIX + name + (".efficiency" if name == PRICE and day.get("price_kind") == "fixed" else "")


def settings(values: dict[str, Any]) -> str:
    """Identify what a pending prediction was made for."""
    return digest(encode(sorted((k, v) for k, v in values.items() if k != "backend_order")))


def source(runtime: Any, cycle: Any) -> str:
    return digest(encode(installation(runtime.hass, runtime.entry, cycle)))


def observe(journal: Journal, scope: str, now: float, stamp: float, error: float,
            band: float, valid: bool, key: str = KEY, progress: dict[str, Any] | None = None,
            using: str = "", every: float = 0) -> tuple[int, bool]:
    """Score only a subsequent independent room sample, never the prediction itself."""
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=rw", uri=True, timeout=1)) as db, db:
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


def trim_sample(tracker: Any, auto: dict[str, Any], values: dict[str, Any]) -> tuple[float, bool]:
    """The room deviation, and whether heating was settled enough to judge it."""
    room: Any = auto.get("room_c")
    valid = (type(room) in (float, int) and 5 <= room <= 40 and auto.get("safe_to_adjust") is True
             and auto.get("heating") is True and auto.get("defrost") is False
             and auto.get("curve_learning") is False and not tracker.state.get("held")
             and not any(time.time()-c["ts"] <= 1800 for c in tracker.state["changes"]))
    return (values["target_temp"]-room if valid else 0), valid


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
    decisions = (status.get("native_advice") or {}).get("decisions") or {}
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
            if name == PRICE and day.get("price_kind") == "fixed":
                error = 0  # Its own check compares two heat plans first.
        check = checks[MILD if name == SCHEDULE else name]
        progress: dict[str, Any] = {"backtest": bool(check["backtest"]), "ready": bool(check["complete"])}
        try:
            days, scored = await runtime.hass.async_add_executor_job(
                observe, runtime.journal, scope, time.time(), stamp, error, band, valid, key_for(name, day), progress,
                settings(values), EVERY)
        except Blocked:
            continue  # A damaged record stays untouched. The function itself reports it.
        gate = act_allowed(check, bool(check["backtest"]), days, scored)
        if name == TRIM:
            progress.update(trim_details(coordinator, check))
            # Display only. Without a connection nothing can be allowed.
            status["native_trim"] = dict(gate, allowed=False, gated=True, progress=progress)
        else:
            status["function_progress"][name] = dict(advise_days=gate["advise_days"], need_days=gate["need_days"],
                                                     progress=progress)
