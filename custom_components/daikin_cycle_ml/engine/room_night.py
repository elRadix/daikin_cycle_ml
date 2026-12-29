"""A lower room target at night for Room start/stop (#1642). Pure rules, no Home Assistant.

DCM uses the night target from the first minute of the night. The rooms of
another system should wait: with their valves closed the heat of a run that
still goes on has nowhere to go. The night therefore has two steps, "waiting"
until heating is off, and then "night" until the morning."""
from __future__ import annotations

import re
import statistics
from collections.abc import Mapping, Sequence
from math import isfinite
from typing import Any

from . import room_day
from .native_trim_preferences import InputSpec
from .room_pause import Learned, Span

HOURS = InputSpec("night_hours", "text", "off")
SETPOINT = InputSpec("night_setpoint", "number", 20, grid=(15, 26, 0.5), unit="°C")
FIELDS = (HOURS, SETPOINT)
READY = InputSpec("night_ready", "boolean", False)       # the end of the night is when the room must be warm (#1923)
CLOCK = r"([01][0-9]|2[0-3]):([0-5][0-9])"
DAY, WAITING, NIGHT, COLD = "day", "waiting", "night", "cold"


def hours(value: Any) -> tuple[int, int] | None:
    match = re.fullmatch(CLOCK + "-" + CLOCK, value) if isinstance(value, str) else None
    if not match:
        return None
    sh, sm, eh, em = map(int, match.groups())
    start, end = sh * 60 + sm, eh * 60 + em
    return (start, end) if start != end else None


def since(room: Mapping[str, Any], minute: int | None, lead: int = 0) -> int | None:
    """Minutes since this night began, None by day or without a night. ``lead``: it ends that much earlier (#1923)."""
    window = hours(room.get(HOURS.name))
    if window is None or minute is None:
        return None
    start, end = window
    passed = (minute - start) % 1440
    return passed if passed < (end - start) % 1440 - lead else None


def clock(end: str, earlier: int) -> str:
    """The time on the clock that many minutes before ``end``."""
    at = (int(end[:2]) * 60 + int(end[3:]) - earlier) % 1440
    return f"{at // 60:02d}:{at % 60:02d}"


def cold(room: Mapping[str, Any], outdoor: float | None, *, was: bool = False) -> bool:
    """Below the turnover limit heating runs on, so a lower target saves nothing (#1906).

    The same 0.5 K as where DCM ends a stop. ``was``: back to the night only above the limit itself."""
    if not room.get("only_above_turnover"):
        return False
    if outdoor is None or type(outdoor) not in (int, float) or not isfinite(outdoor):
        return was  # lack of evidence cannot release a proven cold latch
    return bool(outdoor <= room["turnover_fallback"] - (0 if was else .5))


def lowered(room: Mapping[str, Any], target: float, minute: int | None, outdoor: float | None = None, *, was: bool = False,
            lead: int = 0) -> float:
    """The target of this minute: the one of this part of the day (#1912). The night never raises it."""
    by_day = room_day.at(room, minute)
    target = target if by_day is None else by_day
    return target if since(room, minute, lead) is None or cold(room, outdoor, was=was) else min(target, float(room[SETPOINT.name]))


def valid(values: Mapping[str, Any]) -> bool:
    """Both settings, as the form and the stored profile hold them."""
    night, clock = values.get(SETPOINT.name, SETPOINT.default), values.get(HOURS.name, HOURS.default)
    assert SETPOINT.grid is not None
    low, high, step = SETPOINT.grid
    return (type(night) in (int, float) and low <= night <= high and (night / step).is_integer()
            and (clock == HOURS.default or hours(clock) is not None))


MIN_SPANS, MIN_CHANGE = 3, 3        # pauses or runs, and tenths of a degree in each
LONG_MIN = 360                      # a longer warm-up is no useful answer


def _speed(rows: Sequence[Span], *, whole: bool) -> float | None:
    """K per hour, the middle of what the home showed. ``whole`` counts the full span, also when the change slowed down."""
    found = [len(spans) / 10 / ((lasted if whole else spans[-1]) / 60) for lasted, spans in rows if len(spans) >= MIN_CHANGE]
    return statistics.median(found) if len(found) >= MIN_SPANS else None


def lead(room: Mapping[str, Any], target: float | None, room_c: Any, minute: int | None, learned: Learned) -> int | None:
    """How many minutes before the end of the night heating must start, None while the home has not shown it (#1923).

    At night from the temperature of now, by day from the night target."""
    window, warming = hours(room.get(HOURS.name)), _speed(learned.runs, whole=False)
    by_day = None if window is None else room_day.at(room, window[1])
    wanted = target if by_day is None else by_day
    if window is None or wanted is None or not warming:
        return None
    known = since(room, minute) is not None and type(room_c) in (int, float) and isfinite(room_c)
    at = room_c if known else min(wanted, float(room[SETPOINT.name]))
    return max(0, min(round((wanted - at) / warming * 60), LONG_MIN, (window[1] - window[0]) % 1440 - 1))


def advice(room: Mapping[str, Any], target: float | None, learned: Learned, *, ua_kw_k: float | None, cop: float | None,
           earlier: int = 0) -> dict[str, Any] | None:
    """What this night brings in this home. A proposal: nothing here changes a setting.

    ``warm_min``: how long the room needs in the morning, None while unknown and 0
    when it stays warm enough. ``saved_kwh``: electricity of a night in which
    heating can stop. The heat that a cooler house does not lose is the saving;
    the heat that comes from the walls first is paid back in the morning."""
    window, night = hours(room.get(HOURS.name)), float(room.get(SETPOINT.name, SETPOINT.default))
    cooling, warming = _speed(learned.pauses, whole=True), _speed(learned.runs, whole=False)
    if window is None or target is None or night >= target or cooling is None:
        return None
    length, margin = ((window[1] - window[0]) % 1440 - earlier) / 60, float(room["hysteresis"])
    drop = min(cooling * length, target - night)                         # around the night target
    lowest = min(cooling * length, target - night + margin)              # the coldest it may get
    warm = 0.0 if lowest < margin else lowest / warming if warming else None
    ready = None
    if warm is not None and warm * 60 > LONG_MIN:
        warm = None
    if warm:
        ready = (window[1] - earlier + round(warm * 60)) % 1440
    saved = None
    if ua_kw_k and cop and cop > 1:
        falling = drop / cooling
        kelvin_hours = drop * falling / 2 + drop * (length - falling) + drop * (warm or 0) / 2
        saved = round(ua_kw_k * kelvin_hours / cop, 1)
    return {"day_c": round(target, 1), "warm_min": None if warm is None else round(warm * 60),
            "ready": None if ready is None else f"{ready // 60:02d}:{ready % 60:02d}", "saved_kwh": saved}
