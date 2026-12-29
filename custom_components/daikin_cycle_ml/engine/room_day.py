"""Several room targets a day for Room start/stop (#1912). Pure rules, no Home Assistant.

``06:00=19,17:00=22,22:00=18``: each target counts from its time until the next one, the last one through the night."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .native_trim_preferences import InputSpec

TARGETS = InputSpec("day_targets", "text", "off")
MOST = 4
LOW, HIGH = 15.0, 26.0
ROW = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])=([0-9]{2}(?:\.5)?)")


def rows(value: Any) -> list[tuple[int, float]]:
    """Minute of the day and target, in the order of the clock. Empty when off or not readable."""
    found = []
    for part in value.split(",") if isinstance(value, str) else ():
        match = ROW.fullmatch(part)
        if not match or not LOW <= float(match[3]) <= HIGH:
            return []
        found.append((int(match[1]) * 60 + int(match[2]), float(match[3])))
    minutes = [minute for minute, _ in found]
    return found if len(found) <= MOST and minutes == sorted(set(minutes)) else []


def valid(values: Mapping[str, Any]) -> bool:
    chosen = values.get(TARGETS.name, TARGETS.default)
    return chosen == TARGETS.default or bool(rows(chosen))


def at(room: Mapping[str, Any], minute: int | None) -> float | None:
    """The target of this minute, None without several targets."""
    found = rows(room.get(TARGETS.name))
    if not found or minute is None:
        return None
    return next((target for start, target in reversed(found) if start <= minute), found[-1][1])
