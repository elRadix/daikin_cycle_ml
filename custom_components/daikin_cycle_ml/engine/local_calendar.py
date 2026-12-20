"""Calendar dates for timestamped records, independent of the host clock zone."""
from __future__ import annotations

from datetime import date, datetime, time, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def report_zone(hass: Any) -> ZoneInfo | None:
    name = getattr(getattr(hass, "config", None), "time_zone", None)
    if not isinstance(name, str):
        return None
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        return None


def local_date(ts: float, zone: tzinfo | None = None) -> date:
    return datetime.fromtimestamp(ts, zone).date()


def day_start(day: date, zone: tzinfo | None = None) -> float:
    return datetime.combine(day, time.min, tzinfo=zone).timestamp()
