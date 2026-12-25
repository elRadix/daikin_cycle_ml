"""A lower room target at night for Room start/stop (#1642). Pure rules, no Home Assistant.

DCM uses the night target from the first minute of the night. The rooms of
another system should wait: with their valves closed the heat of a run that
still goes on has nowhere to go. The night therefore has two steps, "waiting"
until heating is off, and then "night" until the morning."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .native_trim_preferences import InputSpec

HOURS = InputSpec("night_hours", "text", "off")
SETPOINT = InputSpec("night_setpoint", "number", 20, grid=(15, 26, 0.5), unit="°C")
FIELDS = (HOURS, SETPOINT)
CLOCK = r"([01][0-9]|2[0-3]):([0-5][0-9])"
DAY, WAITING, NIGHT = "day", "waiting", "night"


def hours(value: Any) -> tuple[int, int] | None:
    match = re.fullmatch(CLOCK + "-" + CLOCK, value) if isinstance(value, str) else None
    if not match:
        return None
    sh, sm, eh, em = map(int, match.groups())
    start, end = sh * 60 + sm, eh * 60 + em
    return (start, end) if start != end else None


def since(room: Mapping[str, Any], minute: int | None) -> int | None:
    """Minutes since this night began, None by day or without a night."""
    window = hours(room.get(HOURS.name))
    if window is None or minute is None:
        return None
    start, end = window
    passed = (minute - start) % 1440
    return passed if passed < (end - start) % 1440 else None


def lowered(room: Mapping[str, Any], target: float, minute: int | None) -> float:
    """The target of this minute. The night never raises it."""
    return target if since(room, minute) is None else min(target, float(room[SETPOINT.name]))


def valid(values: Mapping[str, Any]) -> bool:
    """Both settings, as the form and the stored profile hold them."""
    night, clock = values.get(SETPOINT.name, SETPOINT.default), values.get(HOURS.name, HOURS.default)
    assert SETPOINT.grid is not None
    low, high, step = SETPOINT.grid
    return (type(night) in (int, float) and low <= night <= high and (night / step).is_integer()
            and (clock == HOURS.default or hours(clock) is not None))
