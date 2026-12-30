"""Read-only Onecta room schedules. Never infer a schedule from the first zone."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@dataclass(frozen=True)
class Schedule:
    """Events in epoch order. A doubtful clock change blocks adjustments."""

    events: tuple[tuple[float, float | None], ...]
    peak: float

    def block(self, now: float) -> dict[str, Any]:
        current = None
        for start, target in self.events:
            if start > now:
                if current is None:
                    break
                return {"block": "eco" if current < self.peak else "comfort",
                        "target_c": current, "until": start}
            current = target
        return {"block": "unknown"}

    def permits(self, kind: str, start: float, end: float) -> bool:
        block = self.block(start)
        # Keep a complete window within one scheduled level. Never clip a
        # modelled move and keep its former savings or paired coast.
        return bool(block["block"] == ("eco" if kind == "coast" else "comfort")
                    and start < end <= block["until"])


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def parse(response: Any, entity: str, selected: str, now: float, tz: dt.tzinfo) -> Schedule | None:
    """Use only the selected RT definition, never a tank, cooling or LWT schedule."""
    body = _mapping(_mapping(response).get(entity))
    heating = _mapping(_mapping(body.get("schedules")).get("heating"))
    matches = []
    for key, raw in heating.items():
        name = _mapping(_mapping(raw).get("name")).get("value")
        label = key if name in (None, "", "undefined") else name
        if label == selected:
            matches.append((key, raw))
    if len(matches) != 1 or not re.fullmatch(r"scheduleHeatingRT[0-9]+", str(matches[0][0])):
        return None
    actions = _mapping(_mapping(matches[0][1]).get("actions"))
    if not actions.keys() <= set(DAYS):
        return None
    weekly: list[tuple[int, dt.time, float]] = []
    for day, entries in actions.items():
        if not isinstance(entries, Mapping) or len(entries) > 144:
            return None
        for time, action in entries.items():
            if (not isinstance(time, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d:00", time)
                    or _mapping(action).keys() != {"roomTemperature"}):
                return None
            value = action["roomTemperature"]
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not 5 <= value <= 35:
                return None
            weekly.append((DAYS.index(day), dt.time.fromisoformat(time), float(value)))
    if not weekly:
        return None
    today = dt.datetime.fromtimestamp(now, tz).date()
    monday = today - dt.timedelta(days=today.weekday())
    events: dict[float, float | None] = {}
    for week in (-1, 0, 1, 2):
        for day_index, at, target in weekly:
            local = dt.datetime.combine(monday + dt.timedelta(days=day_index, weeks=week), at, tz)
            first, second = local.timestamp(), local.replace(fold=1).timestamp()
            # A skipped or repeated local action has no unique execution time.
            # Abstain from the earlier possible instant to the next clear action.
            if first != second:
                events[min(first, second)] = None
            else:
                events.setdefault(first, target)
    return Schedule(tuple(sorted(events.items())), max(row[2] for row in weekly))
