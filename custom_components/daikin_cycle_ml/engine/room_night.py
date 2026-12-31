"""A lower room target at night for Room start/stop (#1642). Pure rules, no Home Assistant.

DCM uses the night target from the first minute of the night. The rooms of
another system should wait: with their valves closed the heat of a run that
still goes on has nowhere to go. The night therefore has two steps, "waiting"
until heating is off, and then "night" until the morning."""
from __future__ import annotations

import re
import statistics
from collections.abc import Mapping, Sequence
from datetime import date, datetime, time, timedelta, tzinfo
from math import isfinite
from typing import Any, NamedTuple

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


class CivilNight(NamedTuple):
    start: float
    end: float

    @property
    def minutes(self) -> int:
        return int((self.end - self.start) // 60)

    def release(self, lead: int) -> float:
        return max(self.start, self.end - lead * 60)


def _civil_instant(day: date, minute: int, zone: tzinfo) -> float | None:
    """First occurrence of a repeated minute; first valid minute after a gap."""
    wall = datetime.combine(day, time()) + timedelta(minutes=minute)
    # A missing entire civil day (e.g. a date-line change) does not
    # create a night boundary on a different day.
    for offset in range(1440):
        wanted = wall + timedelta(minutes=offset)
        stamp = wanted.replace(tzinfo=zone, fold=0).timestamp()
        if datetime.fromtimestamp(stamp, zone).replace(tzinfo=None) == wanted:
            return stamp
    return None


def civil_night(room: Mapping[str, Any], now: float, zone: tzinfo, *,
                adjacent: str = "") -> CivilNight | None:
    """Find this physical night; optionally the closest next/previous one."""
    window = hours(room.get(HOURS.name))
    if window is None:
        return None
    local_day = datetime.fromtimestamp(now, zone).date()
    start, end = window
    candidates = []
    for offset in (-1, 0, 1):
        day = local_day + timedelta(days=offset)
        first = _civil_instant(day, start, zone)
        last = _civil_instant(day + timedelta(days=int(end <= start)), end, zone)
        if first is None or last is None or last <= first:
            continue
        slot = CivilNight(first, last)
        if first <= now < last:
            return slot
        if (adjacent == "next" and first > now) or (adjacent == "previous" and last <= now):
            candidates.append(slot)
    if not candidates:
        return None
    return min(candidates) if adjacent == "next" else max(candidates)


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

    The same 0.5 K as where DCM ends a stop. ``was``: back to the night only above the limit itself.
    The caller keeps a night that was really cold until the morning (#1977)."""
    if not room.get("only_above_turnover"):
        return False
    if outdoor is None or type(outdoor) not in (int, float) or not isfinite(outdoor):
        return was  # lack of evidence cannot release a proven cold latch
    return bool(outdoor <= room["turnover_fallback"] - (0 if was else .5))


def lowered(room: Mapping[str, Any], target: float, minute: int | None, outdoor: float | None = None, *, was: bool = False,
            lead: int = 0, active: bool | None = None) -> float:
    """The target of this minute: the one of this part of the day (#1912). The night never raises it."""
    by_day = room_day.at(room, minute)
    target = target if by_day is None else by_day
    at_night = since(room, minute, lead) is not None if active is None else active
    return target if not at_night or cold(room, outdoor, was=was) else min(target, float(room[SETPOINT.name]))


def valid(values: Mapping[str, Any]) -> bool:
    """Both settings, as the form and the stored profile hold them."""
    night, clock = values.get(SETPOINT.name, SETPOINT.default), values.get(HOURS.name, HOURS.default)
    assert SETPOINT.grid is not None
    low, high, step = SETPOINT.grid
    return (type(night) in (int, float) and low <= night <= high and (night / step).is_integer()
            and (clock == HOURS.default or hours(clock) is not None))


MIN_SPANS, MIN_CHANGE = 3, 3        # pauses or runs, and tenths of a degree in each
LONG_MIN = 360                      # a longer warm-up is no useful answer
LATE_MIN, EARLY_MIN, SHIFT_MIN = 5, 20, 90   # what a morning may miss, and how far mornings can move the start


def _speed(rows: Sequence[Span], *, whole: bool) -> float | None:
    """K per hour, the middle of what the home showed. ``whole`` counts the full span, also when the change slowed down."""
    found = [len(spans) / 10 / ((lasted if whole else spans[-1]) / 60) for lasted, spans in rows if len(spans) >= MIN_CHANGE]
    return statistics.median(found) if len(found) >= MIN_SPANS else None


def goal(room: Mapping[str, Any], target: float | None) -> float | None:
    """The target at the end of the night."""
    window = hours(room.get(HOURS.name))
    by_day = None if window is None else room_day.at(room, window[1])
    return target if by_day is None else by_day


def shifted(shift: int, late: int) -> int:
    """What this morning changes for the next night: warm too late counts at once, too early slowly."""
    step = min(late, 30) if late > LATE_MIN else -10 if late < -EARLY_MIN else 0
    return max(-SHIFT_MIN, min(SHIFT_MIN, shift + step))


def lead(room: Mapping[str, Any], target: float | None, room_c: Any, minute: int | None, learned: Learned, *,
         active: bool | None = None, duration_min: int | None = None, shift: int = 0) -> int | None:
    """How many minutes before the end of the night heating must start, None while the home has not shown it (#1923).

    At night from the temperature of now, by day from the night target. ``shift`` comes from earlier mornings: it
    makes a warm-up at most twice as long, or half as long."""
    window, warming, wanted = hours(room.get(HOURS.name)), _speed(learned.runs, whole=False), goal(room, target)
    if window is None or wanted is None or not warming:
        return None
    at_night = since(room, minute) is not None if active is None else active
    known = at_night and type(room_c) in (int, float) and isfinite(room_c)
    at = room_c if known else min(wanted, float(room[SETPOINT.name]))
    duration = (window[1] - window[0]) % 1440 if duration_min is None else duration_min
    needed = max(0, round((wanted - at) / warming * 60))
    return max(0, min(needed + max(-(needed // 2), min(shift, needed)), LONG_MIN, duration - 1))


def advice(room: Mapping[str, Any], target: float | None, learned: Learned, *, ua_kw_k: float | None, cop: float | None,
           earlier: int = 0, civil: CivilNight | None = None, zone: tzinfo | None = None) -> dict[str, Any] | None:
    """What this night brings in this home. A proposal: nothing here changes a setting.

    ``warm_min``: how long the room needs in the morning, None while unknown and 0
    when it stays warm enough. ``saved_kwh``: electricity of a night in which
    heating can stop. The heat that a cooler house does not lose is the saving;
    the heat that comes from the walls first is paid back in the morning."""
    window, night = hours(room.get(HOURS.name)), float(room.get(SETPOINT.name, SETPOINT.default))
    cooling, warming = _speed(learned.pauses, whole=True), _speed(learned.runs, whole=False)
    if window is None or target is None or night >= target or cooling is None:
        return None
    duration = (window[1] - window[0]) % 1440 if civil is None else civil.minutes
    length, margin = max(0, duration - earlier) / 60, float(room["hysteresis"])
    drop = min(cooling * length, target - night)                         # around the night target
    lowest = min(cooling * length, target - night + margin)              # the coldest it may get
    warm = 0.0 if lowest < margin else lowest / warming if warming else None
    ready = None
    if warm is not None and warm * 60 > LONG_MIN:
        warm = None
    if warm:
        if civil is not None and zone is not None:
            local_ready = datetime.fromtimestamp(civil.release(earlier) + round(warm * 60) * 60, zone)
            ready = local_ready.hour * 60 + local_ready.minute
        else:
            ready = (window[1] - earlier + round(warm * 60)) % 1440
    saved = None
    if ua_kw_k and cop and cop > 1:
        falling = drop / cooling
        kelvin_hours = drop * falling / 2 + drop * (length - falling) + drop * (warm or 0) / 2
        saved = round(ua_kw_k * kelvin_hours / cop, 1)
    return {"day_c": round(target, 1), "warm_min": None if warm is None else round(warm * 60),
            "ready": None if ready is None else f"{ready // 60:02d}:{ready % 60:02d}", "saved_kwh": saved}
