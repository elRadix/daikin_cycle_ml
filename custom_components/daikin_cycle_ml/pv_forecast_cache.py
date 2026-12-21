"""Per-unit, per-source day-ahead PV snapshots for the Planner's advice only."""
from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import aiosqlite

from homeassistant.core import HomeAssistant

from .energy_setup import async_solar_forecast_by_entry

_LOGGER = logging.getLogger(__name__)
KEY = "planner_pv_forecast_v1"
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
            return {"status": "unavailable"}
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


def _finite(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _bucket_between(rows: Mapping[str, Any], first: float, end: float) -> dict[float, float]:
    points: dict[float, float] = {}
    for iso, value in rows.items():
        v = _finite(value)
        if v is None or v < 0 or not isinstance(iso, str):
            continue
        try:
            stamp = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        except ValueError:
            continue
        if stamp.tzinfo is not None and first <= (ts := stamp.timestamp()) < end:
            points[ts] = v  # equivalent offsets name the same interval
    out: dict[float, float] = {}
    for ts, value in points.items():
        start = first + ((ts - first) // HOUR) * HOUR
        out[start] = out.get(start, 0.0) + value
    return out


def _bucket(rows: Mapping[str, Any], hours: Sequence[float]) -> dict[float, float]:
    return _bucket_between(rows, hours[0], hours[-1] + HOUR)


def _total(values: Sequence[float], groups: Sequence[Sequence[int]]) -> float:
    """Reserve only energy supported by every forecast for the same meter."""
    grouped = {i for group in groups for i in group}
    independent = sum(v for i, v in enumerate(values) if i not in grouped)
    return independent + sum(min(values[i] for i in group) for group in groups)


def _groups(ids: Sequence[str], line: Mapping[str, Any]) -> list[list[int]]:
    return [[ids.index(eid) for eid in group] for group in line.get("forecast_groups", [])]


async def async_live_hourly(hass: HomeAssistant, ids: Sequence[str], line: Mapping[str, Any]) -> dict[float, float]:
    """Use only hours with fresh readings from every configured array."""
    raw = await async_solar_forecast_by_entry(hass, list(ids))
    # Align to UTC hours, just as the live planner's previous raw input did.
    lines = [_bucket_between(raw.get(eid, {}), 0.0, math.inf) for eid in ids]
    common = set.intersection(*(set(line) for line in lines))
    groups = _groups(ids, line)
    return {h: _total([r[h] for r in lines], groups) for h in sorted(common)}


def _stored(storage: Any, key: str, source: list[str], hours: Sequence[float], now: float) -> dict[float, tuple[float, float]]:
    line = storage.get(key) if isinstance(storage, Mapping) else None
    if not isinstance(line, Mapping) or line.get("source") != source:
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
             hours: Sequence[float], now: float, groups: Sequence[Sequence[int]] = ()) -> Snapshot:
    combined: dict[float, float] = {}
    cached: set[float] = set()
    updated: list[float] = []
    future = [h for h in hours if h + HOUR > now]
    for h in hours:
        if all(h in r for r in lines):
            combined[h] = _total([r[h][0] for r in lines], groups)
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
    lock = getattr(coordinator, "_pv_forecast_cache_lock", None)
    if not isinstance(lock, asyncio.Lock):
        lock = coordinator._pv_forecast_cache_lock = asyncio.Lock()
    async with lock:
        return await _read_locked(hass, coordinator.db, ids, hours, now, outlook_hours,
                                  _groups(ids, lines["solar"]))


async def _read_locked(hass: HomeAssistant, db: Any, ids: list[str], hours: Sequence[float], now: float,
                       outlook_hours: Sequence[float], groups: Sequence[Sequence[int]]) -> Snapshot:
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
            cache[eid] = {"source": identity, "rows": [[h, v, ts] for h, (v, ts) in sorted(saved.items())]}
    if cache != (previous or {}):
        try:
            await db.async_set_model_state(KEY, cache)
        except aiosqlite.Error:
            _LOGGER.debug("Could not store Planner PV forecast", exc_info=True)
    current = _combine(best, fresh, hours, now, groups)
    if not outlook_hours:
        return current
    outlook = [_bucket(raw.get(eid, {}), outlook_hours) for eid in ids]
    common = set.intersection(*(set(line) for line in outlook))
    return Snapshot(current.watt_hours, current.status,
                    {h: _total([r[h] for r in outlook], groups) for h in sorted(common)}, current.cached)
