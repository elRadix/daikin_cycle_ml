"""Prospective blueprint preview coverage. Never an Act or Ask gate input."""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import date, datetime, timedelta, tzinfo
from typing import Any, TypeGuard

from . import backtest, readiness

STATE_KEY = "blueprint_trial_v1"
SLOT_S = 1800
MIN_SLOTS = 12  # Distinct half-hour observations, not all-day coverage.
MAX_AGE_DAYS = 35
LIVE_AGE_S = 3600


def fingerprint(context: Mapping[str, Any]) -> str:
    """Compare exact preview configurations without logging private bindings."""
    body = json.dumps(context, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(body.encode()).hexdigest()


def usable(live: Mapping[str, Any], blueprint: str) -> bool:
    def temperature(key: str, low: float, high: float) -> bool:
        value = live.get(key)
        return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high

    if not (temperature("room_c", 5, 40) and temperature("outdoor_c", -50, 60)
            and temperature("room_setpoint_c", 10, 35)):
        return False
    return blueprint != "damped_lwt_comfort_trim" or temperature("lw_setpoint_c", 10, 80)


def _day(raw: Any) -> date | None:
    try:
        return date.fromisoformat(raw) if isinstance(raw, str) else None
    except ValueError:
        return None


def _number(raw: Any) -> TypeGuard[int | float]:
    return type(raw) in (int, float)


def normalize(data: Any) -> dict[str, Any]:
    """Read only bounded, validated v1 candidate records."""
    out: dict[str, Any] = {}
    if not isinstance(data, Mapping):
        return out
    for name in backtest.SAVING_ROLES:
        row = data.get(name)
        if not isinstance(row, Mapping):
            continue
        key, start, seen, days = (row.get(k) for k in ("key", "start", "seen", "days"))
        if (not isinstance(key, str) or len(key) != 64 or not isinstance(days, Mapping)
                or not _number(start) or not _number(seen)
                or not math.isfinite(seen) or not 0 < start <= seen):
            continue
        clean: dict[str, list[int]] = {}
        for day in sorted(k for k in days if _day(k) is not None)[-MAX_AGE_DAYS:]:
            slots = days[day]
            if isinstance(slots, list):
                clean[day] = sorted({slot for slot in slots
                                     if type(slot) is int and int(start // SLOT_S) <= slot <= int(seen // SLOT_S)})[-50:]
        out[name] = {"key": key, "start": start, "seen": seen, "days": clean}
    return out


def _floor(today: date) -> date:
    return today - timedelta(days=MAX_AGE_DAYS - 1)


def observe(state: dict[str, Any], blueprint: str, key: str, now: float, zone: tzinfo,
            old_key: str | None = None) -> bool:
    """Observe one slot, not the clock elapsed between observations."""
    day = datetime.fromtimestamp(now, zone).date()
    book = state.setdefault(STATE_KEY, {})
    row = book.get(blueprint)
    if row and now < row["seen"]:  # Never backdate after a clock rollback.
        return False
    if row and row["key"] == old_key:
        row["key"] = key
    if row is None or row["key"] != key or now - row["seen"] > MAX_AGE_DAYS * 86400:
        row = book[blueprint] = {"key": key, "start": now, "seen": now, "days": {}}
    days = row["days"]
    day_key, slot = day.isoformat(), int(now // SLOT_S)
    slots = days.setdefault(day_key, [])
    if slot in slots:
        return False
    slots.append(slot)
    cutoff = _floor(day).isoformat()
    for old in [d for d in days if d < cutoff]:
        del days[old]
    row["seen"] = now
    return True


def summary(state: Mapping[str, Any], checks: Mapping[str, Any], now: float, zone: tzinfo) -> dict[str, Any]:
    """No modeled replay, telemetry count or installed instance grants permission."""
    today = datetime.fromtimestamp(now, zone).date()
    book = state.get(STATE_KEY) or {}
    candidates = {}
    for name in sorted(readiness.GATED):
        row = book.get(name)
        days, fresh = 0, False
        if row and 0 <= now - row["seen"] <= MAX_AGE_DAYS * 86400:
            # The ongoing local date is not a completed eligible day.
            days = sum(_floor(today).isoformat() <= d < today.isoformat() and len(slots) >= MIN_SLOTS
                       for d, slots in row["days"].items())
            fresh = now - row["seen"] <= LIVE_AGE_S
        modeled = name in backtest.SAVING_ROLES and (checks.get(name) or {}).get("backtest") is True
        candidates[name] = {
            "status": ("waiting" if not fresh else "preview_ready" if modeled and days >= readiness.MIN_ADVISE_DAYS
                       else "collecting"),
            "eligible_days": days,
            # Live scored outcomes need an actual equivalent decision and cannot
            # be counterfactually inferred from calendar coverage or open-loop replay.
            "scored_days": 0,
            "reusable": False,
            "reason": ("no_exact_engine" if name not in backtest.SAVING_ROLES
                       else "preview_only" if fresh else "waiting_for_data"),
            "historical_backtest": modeled,
        }
    return {"need_days": readiness.MIN_ADVISE_DAYS, "min_samples_per_day": MIN_SLOTS, "candidates": candidates}
