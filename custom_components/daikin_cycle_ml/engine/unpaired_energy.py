"""Prospective independent electricity observations omitted by paired accounting."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from typing import Any
from zoneinfo import ZoneInfo

MODES = ("heating", "dhw", "cooling")
MAX_GAP = 45.0


def payload_for_day(value: Any, day: str, zone: str) -> dict[str, Any] | None:
    try:
        local = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(zone))
        if local.date().isoformat() != day:
            return None
        start, end = local.timestamp(), (local + timedelta(days=1)).timestamp()
        if not isinstance(value, dict) or value.get("version") != 1 or value.get("day") != day or value.get("start") != start or value.get("end") != end:
            return None
        # The date and exact UTC boundaries, not the spelling of an IANA
        # zone, identify a civil day. Verify the persisted zone independently
        # and preserve it in the returned payload for atomic CAS. Equivalent
        # aliases can read the original checkpoint without relabeling it.
        recorded_zone = value.get("zone")
        if not isinstance(recorded_zone, str):
            return None
        recorded = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(recorded_zone))
        if (recorded.timestamp(), (recorded + timedelta(days=1)).timestamp()) != (start, end):
            return None
        through = value["through"]
        modes = value["modes"]
        if not isinstance(through, (int, float)) or isinstance(through, bool) or not start <= through < end or not isinstance(modes, dict):
            return None
        count = 0.0
        for mode, fields in modes.items():
            if mode not in MODES or not isinstance(fields, dict):
                return None
            el, seconds = fields["el"], fields["duration_s"]
            if any(not isinstance(n, (int, float)) or isinstance(n, bool) or not isfinite(n) for n in (el, seconds)) or el < 0 or seconds <= 0:
                return None
            count += seconds
        return value if count <= through - start else None
    except (ValueError, KeyError, TypeError, OverflowError):
        return None


@dataclass(frozen=True)
class Read:
    entity: str
    receipt: float
    watts: float


def trusted(state: Any, entity: str, now: float) -> Read | None:
    if state is None or getattr(state, "entity_id", None) != entity:
        return None
    unit = state.attributes.get("unit_of_measurement")
    if unit not in ("W", "kW") or state.attributes.get("device_class") not in (None, "power"):
        return None
    try:
        watts = float(state.state) * (1000 if unit == "kW" else 1)
        receipt = state.last_reported.timestamp()
    except (AttributeError, ValueError, TypeError, OverflowError):
        return None
    return Read(entity, receipt, watts) if isfinite(watts) and watts >= 0 and 0 <= now - receipt <= MAX_GAP else None


@dataclass(frozen=True)
class Endpoint:
    now: float
    read: Read
    source: str
    mode: str
    run: float


class Ledger:
    def __init__(self, day: str, zone: str, start: float, end: float,
                 existing: dict[str, Any] | None) -> None:
        self.day, self.zone, self.start, self.end = day, zone, start, end
        self.committed = existing
        self.payload: dict[str, Any] = existing or {
            "version": 1, "day": day, "zone": zone, "start": start, "end": end,
            "through": start, "modes": {},
        }
        self.previous: Endpoint | None = None
        self.highest = float(self.payload["through"])

    def observe(self, point: Endpoint | None, rejected: bool) -> None:
        previous = self.previous
        if point is None or point.mode not in MODES:
            self.previous = None
            return
        if point.now <= self.highest:
            self.previous = None
            return
        self.highest = point.now
        self.previous = point
        if previous is None or not rejected:
            return
        a, b = previous, point
        if (a.source, a.mode, a.run, a.read.entity) != (b.source, b.mode, b.run, b.read.entity):
            return
        if not self.start <= a.now < b.now < self.end or not 0 < b.now - a.now <= MAX_GAP:
            return
        if self.payload["through"] > a.now or not a.read.receipt < b.read.receipt or not a.now < b.read.receipt <= b.now:
            return
        seconds = b.now - a.now
        modes = dict(self.payload["modes"])
        old = modes.get(b.mode, {"el": 0.0, "duration_s": 0.0})
        modes[b.mode] = {"el": old["el"] + b.read.watts * seconds / 3600000,
                         "duration_s": old["duration_s"] + seconds}
        self.payload = {**self.payload, "through": b.now, "modes": modes}
