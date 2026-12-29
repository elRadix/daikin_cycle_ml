"""A user-selected local schedule for the existing verified quiet selector."""
from __future__ import annotations

from math import isfinite
from typing import Any

from homeassistant.util import dt as dt_util

from .engine.native_heat_plan import Frame
from .engine.native_trim_preferences import InputSpec
from .engine.room_night import hours as hours

QUIET = InputSpec("quiet_hours", "text", "off")


def local_minute(stamp: float) -> int:
    local = dt_util.as_local(dt_util.utc_from_timestamp(stamp))
    return local.hour * 60 + local.minute


def inside(window: tuple[int, int], stamp: float) -> bool:
    """Evaluate absolute instants on the HA clock, including repeated local hours."""
    start, end = window
    return (local_minute(stamp) - start) % 1440 < (end - start) % 1440


def quiet_hold(prefs: dict[str, Any], frame: Frame, now: float) -> bool:
    window = hours(prefs["quiet_hours"])
    return bool(window and inside(window, now) and frame.running
                and all(isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)
                        for value in (frame.room_c, frame.outdoor_c))
                and frame.room_c > prefs["target_temp"] and frame.outdoor_c > prefs["turnover_fallback"])


def quiet_start(prefs: dict[str, Any], frame: Frame, now: float) -> bool:
    """The schedule replaces turnover demand only. Keep the same comfort and dwell gates."""
    window = hours(prefs["quiet_hours"])
    if (not window or not quiet_hold(prefs, frame, now) or prefs["house_settings"] or prefs["forecast_hold"]
            or prefs["method"] not in ("auto", "quiet_mode")
            or frame.elapsed_minutes < prefs["min_hold_minutes"]
            or frame.room_c <= prefs["target_temp"] + prefs["hysteresis"]):
        return False
    # Check every real minute of the minimum hold, including a DST jump.
    return all(inside(window, now + 60 * i) for i in range(1, int(prefs["min_hold_minutes"]) + 1))
