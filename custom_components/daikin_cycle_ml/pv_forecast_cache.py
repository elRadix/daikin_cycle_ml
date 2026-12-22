"""Per-unit, per-source day-ahead PV snapshots for the Planner's advice only."""
from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from typing import Any

import aiosqlite

from homeassistant.core import HomeAssistant

from .energy_setup import async_solar_forecast_by_entry

_LOGGER = logging.getLogger(__name__)
KEY = "planner_pv_forecast_v1"
CACHE_VERSION = 3
SCOPE_UNAVAILABLE = {"status": "unavailable", "reason": "forecast_scope_ambiguous"}
HOUR = 3600.0


@dataclass(frozen=True)
class Snapshot:
    """A forecast with its quality metadata, never a meter observation."""

    watt_hours: dict[float, float]
    status: dict[str, Any] | None
    outlook: dict[float, float] = field(default_factory=dict)
    cached: frozenset[float] = frozenset()

    def rolling_status(self, rows: Sequence[Mapping[str, Any]], now: float) -> dict[str, Any]:
        """Assess the actual 24-hour rows, which can straddle two source hours."""
        known = [row["ts"] for row in rows if row["kw"] is not None]
        if not known:
            return dict(SCOPE_UNAVAILABLE) if self.status == SCOPE_UNAVAILABLE else {"status": "unavailable"}
        cached = sum(any(h < t + HOUR and t < h + HOUR for h in self.cached) for t in known)
        covered = None
        for row in rows:
            if row["kw"] is None:
                break
            covered = row["ts"] + HOUR
        status = "partial"
        if len(known) == len(rows) and cached in (0, len(rows)):
            status = "cached" if cached else "fresh"
        return {"status": status, "cached_hours": cached, "covered_until_ts": covered,
                "updated_ts": (self.status or {}).get("updated_ts") if cached else now}

    def outlook_status(self, rows: Sequence[Mapping[str, Any]], now: float) -> dict[str, Any] | None:
        """Assess Tomorrow's rendered PV slots without carrying over today's cache."""
        if self.status is None:
            return None
        return Snapshot({}, self.status).rolling_status(rows, now)


def _finite(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _provider_slots(rows: Mapping[str, Any]) -> tuple[dict[float, float | None], int]:
    # Provider spacing is independent of the receiving bucket's phase.
    # Include invalid-value timestamps in the grid, but never in coverage.
    points: dict[float, float | None] = {}
    for iso, value in rows.items():
        if not isinstance(iso, str):
            continue
        try:
            stamp = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        except ValueError:
            continue
        if stamp.tzinfo is None or not (ts := stamp.timestamp()).is_integer():
            continue
        v = _finite(value)
        points[ts] = v if v is not None and v >= 0 else None

    cadence = int(HOUR)
    for left, right in pairwise(sorted(points)):
        cadence = math.gcd(cadence, int(right - left))

    return points, cadence


def _bucket_between(rows: Mapping[str, Any], first: float, end: float) -> dict[float, float]:
    points, cadence = _provider_slots(rows)
    # Each provider slot contributes only the share overlapping this hour.
    # A missing slot is never zero, even when the hole crosses a boundary.
    buckets: dict[float, tuple[float, float]] = {}
    for ts, value in points.items():
        start, stop = max(ts, first), min(ts + cadence, end)
        if value is None or start >= stop:
            continue
        boundary = first + ((start - first) // HOUR) * HOUR
        while start < stop:
            part = min(stop, boundary + HOUR) - start
            covered, energy = buckets.get(boundary, (0.0, 0.0))
            buckets[boundary] = covered + part, energy + value * (part / cadence)
            start += part
            boundary += HOUR
    return {start: energy for start, (covered, energy) in buckets.items() if covered == HOUR}


def _bucket(rows: Mapping[str, Any], hours: Sequence[float]) -> dict[float, float]:
    return _bucket_between(rows, hours[0], hours[-1] + HOUR)


def _live_grid(raw: Mapping[str, Mapping[str, Any]], ids: Sequence[str],
               first: float, end: float) -> dict[float, float]:
    lines = [_bucket_between(raw.get(eid, {}), first, end) for eid in ids]
    common = set.intersection(*(set(line) for line in lines))
    return {h: sum(r[h] for r in lines) for h in sorted(common)}


async def async_live_grids(hass: HomeAssistant, ids: Sequence[str], line: Mapping[str, Any], *,
                           local_hours: Sequence[float] = ()) -> tuple[dict[float, float], dict[float, float]]:
    """Read live forecasts once; only admit complete unambiguous source coverage."""
    if not ids or line.get("forecast_scope_ambiguous"):
        return {}, {}
    raw = await async_solar_forecast_by_entry(hass, list(ids))
    utc = _live_grid(raw, ids, 0.0, math.inf)
    local = _live_grid(raw, ids, local_hours[0], local_hours[-1] + HOUR) if local_hours else {}
    return utc, local


async def async_live_hourly(hass: HomeAssistant, ids: Sequence[str], line: Mapping[str, Any]) -> dict[float, float]:
    """Accept only complete UTC hours from every unambiguous production source."""
    utc, _ = await async_live_grids(hass, ids, line)
    return utc


def _stored(storage: Any, key: str, source: list[str], hours: Sequence[float], now: float) -> dict[float, tuple[float, float]]:
    line = storage.get(key) if isinstance(storage, Mapping) else None
    if not isinstance(line, Mapping) or line.get("source") != source or line.get("version") != CACHE_VERSION:
        return {}
    out: dict[float, tuple[float, float]] = {}
    rows = line.get("rows") or []
    if isinstance(rows, list):
        for point in rows:
            if not isinstance(point, list) or len(point) != 3:
                continue
            h, value, seen = map(_finite, point)
            if h in hours and h is not None and value is not None and value >= 0 and seen is not None:
                if hours[0] <= seen <= now:
                    out[h] = value, seen
    return out


def _combine(lines: Sequence[dict[float, tuple[float, float]]], fresh: Sequence[dict[float, float]],
             hours: Sequence[float], now: float) -> Snapshot:
    combined: dict[float, float] = {}
    cached: set[float] = set()
    updated: list[float] = []
    future = [h for h in hours if h + HOUR > now]
    for h in hours:
        if all(h in r for r in lines):
            combined[h] = sum(r[h][0] for r in lines)
            # Keep elapsed values for the chart, but report freshness for the outlook.
            if h + HOUR > now:
                if not all(h in r for r in fresh):
                    cached.add(h)
                updated.extend(r[h][1] for r in lines)
    if not updated:
        return Snapshot(combined, {"status": "unavailable"})
    covered = None
    for h in future:
        if h not in combined:
            break
        covered = h + HOUR
    count = len(cached)
    if any(h not in combined for h in future) or 0 < count < len(future):
        status = "partial"
    else:
        status = "cached" if cached else "fresh"
    return Snapshot(combined, {"status": status, "cached_hours": len(cached),
                               "updated_ts": min(updated), "covered_until_ts": covered},
                    cached=frozenset(cached))


async def async_read(hass: HomeAssistant, coordinator: Any, hours: Sequence[float], now: float, *,
                     outlook_hours: Sequence[float] = ()) -> Snapshot:
    """Fetch valid current slots first, falling back only for the same source and local day.

    The coordinator's existing DB is scoped to a single heat pump. Only the
    exact energy-dashboard forecast entries are accepted; control and learning
    continue to read their existing independent fresh inputs.
    """
    lines = (getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}
    ids = list(dict.fromkeys(str(e) for e in (lines.get("solar") or {}).get("forecast_entries") or []))
    if not ids:
        return Snapshot({}, None)
    if lines["solar"].get("forecast_scope_ambiguous"):
        return Snapshot({}, dict(SCOPE_UNAVAILABLE))
    lock = getattr(coordinator, "_pv_forecast_cache_lock", None)
    if not isinstance(lock, asyncio.Lock):
        lock = coordinator._pv_forecast_cache_lock = asyncio.Lock()
    async with lock:
        return await _read_locked(hass, coordinator.db, ids, hours, now, outlook_hours)


async def _read_locked(hass: HomeAssistant, db: Any, ids: list[str], hours: Sequence[float], now: float,
                       outlook_hours: Sequence[float]) -> Snapshot:
    try:
        previous = await db.async_get_model_state(KEY)
    except aiosqlite.Error:
        _LOGGER.debug("Could not read stored Planner PV forecast", exc_info=True)
        previous = None
    sources = {eid: [entry.domain, entry.modified_at.isoformat()] for eid in ids
               if (entry := hass.config_entries.async_get_entry(eid)) is not None}
    raw = await async_solar_forecast_by_entry(hass, list(sources))
    cache: dict[str, Any] = {}
    best = []
    fresh = []
    for eid in ids:
        identity = sources.get(eid)
        values = _bucket(raw.get(eid, {}), hours)
        saved = _stored(previous, eid, identity, hours, now) if identity is not None else {}
        saved.update({h: (value, now) for h, value in values.items()})
        best.append(saved)
        fresh.append(values)
        if saved:
            cache[eid] = {"source": identity, "version": CACHE_VERSION, "rows": [[h, v, ts] for h, (v, ts) in sorted(saved.items())]}
    if cache != (previous or {}):
        try:
            await db.async_set_model_state(KEY, cache)
        except aiosqlite.Error:
            _LOGGER.debug("Could not store Planner PV forecast", exc_info=True)
    current = _combine(best, fresh, hours, now)
    if not outlook_hours:
        return current
    outlook = [_bucket(raw.get(eid, {}), outlook_hours) for eid in ids]
    common = set.intersection(*(set(line) for line in outlook))
    return Snapshot(current.watt_hours, current.status,
                    {h: sum(r[h] for r in outlook) for h in sorted(common)}, current.cached)
