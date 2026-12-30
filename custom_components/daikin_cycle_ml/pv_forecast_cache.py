"""Per-unit, per-source day-ahead PV snapshots for the Planner's advice only."""
from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any

import aiosqlite
from astral import Observer
from astral.sun import sunrise, sunset

from homeassistant.core import HomeAssistant

from .energy_setup import async_solar_forecast_by_entry

_LOGGER = logging.getLogger(__name__)
KEY = "planner_pv_forecast_v1"
CACHE_VERSION = 3
SCOPE_UNAVAILABLE = {"status": "unavailable", "reason": "forecast_scope_ambiguous"}
HOUR = 3600.0
FINEST_S = 300      # no provider sends steps shorter than 5 minutes
TWILIGHT_S = 120    # the provider's sunrise and sunset can differ this much from ours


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
    try:
        value = float(v)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def _site(hass: HomeAssistant, entry_id: str) -> Observer:
    """Where the panels of a forecast entry are; Home Assistant's home when it does not say."""
    entry = hass.config_entries.async_get_entry(entry_id)
    lat, lon = (_finite((entry.data if entry else {}).get(k)) for k in ("latitude", "longitude"))
    if lat is None or lon is None:
        lat, lon = hass.config.latitude, hass.config.longitude
    return Observer(lat, lon)


def _nights(site: Observer, first: datetime, last: datetime) -> list[tuple[int, int]]:
    """Each night from the one before ``first`` to the one after ``last``, in absolute time."""
    out = []
    for n in range(-1, (last.date() - first.date()).days + 1):
        day = first.date() + timedelta(days=n)
        try:
            dusk = sunset(site, day, tzinfo=first.tzinfo).timestamp()
            dawn = sunrise(site, day + timedelta(days=1), tzinfo=first.tzinfo).timestamp()
        except ValueError:      # the sun does not rise or set: nothing is certain
            continue
        out.append((int(dusk) - TWILIGHT_S, int(dawn) + TWILIGHT_S))
    return out


def _provider_slots(rows: Mapping[str, Any], site: Observer | None) -> list[tuple[float, float, float | None]]:
    """The period of each point: start, end and energy. None is a point without a valid value."""
    # Include invalid-value timestamps in the grid, but never in coverage.
    points: dict[float, float | None] = {}
    stamps: dict[float, datetime] = {}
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
        points[ts], stamps[ts] = v if v is not None and v >= 0 else None, stamp

    times = sorted(points)
    gaps = [int(right - left) for left, right in pairwise(times)]
    cadence = math.gcd(int(HOUR), *gaps)
    if cadence >= FINEST_S:
        return [(ts, ts + cadence, points[ts]) for ts in times]

    # Forecast.Solar adds sunrise and sunset to the second and sends no nights (#1655).
    # A point then lasts until the next one, at most one step. The time in between is
    # zero only while the sun is down: a missing part of a day stays unknown (#1686).
    step = min(int(HOUR), sorted(gaps)[len(gaps) // 2])
    stops = [min(ts + step, after) for ts, after in zip(times, [*times[1:], math.inf], strict=True)]
    slots = [(ts, stop, points[ts]) for ts, stop in zip(times, stops, strict=True)]
    if site is not None:
        nights = _nights(site, stamps[times[0]], stamps[times[-1]])
        slots += [(max(a, dusk), min(b, dawn), 0.0)
                  for a, b in zip([-math.inf, *stops], [*times, math.inf], strict=True)
                  for dusk, dawn in nights if max(a, dusk) < min(b, dawn)]
    return slots


def _bucket_between(rows: Mapping[str, Any], first: float, end: float,
                    site: Observer | None = None) -> dict[float, float]:
    # Each provider slot contributes only the share overlapping this hour.
    # A missing slot is never zero, even when the hole crosses a boundary.
    buckets: dict[float, tuple[float, float]] = {}
    for begin, until, value in _provider_slots(rows, site):
        start, stop = max(begin, first), min(until, end)
        if value is None or start >= stop:
            continue
        boundary = first + ((start - first) // HOUR) * HOUR
        while start < stop:
            part = min(stop, boundary + HOUR) - start
            covered, energy = buckets.get(boundary, (0.0, 0.0))
            buckets[boundary] = covered + part, energy + value * (part / (until - begin))
            start += part
            boundary += HOUR
    return {start: energy for start, (covered, energy) in buckets.items() if covered == HOUR and math.isfinite(energy)}


def _bucket(rows: Mapping[str, Any], hours: Sequence[float], site: Observer | None = None) -> dict[float, float]:
    return _bucket_between(rows, hours[0], hours[-1] + HOUR, site)


def _live_grid(raw: Mapping[str, Mapping[str, Any]], sites: Mapping[str, Observer],
               first: float, end: float) -> dict[float, float]:
    lines = [_bucket_between(raw.get(eid, {}), first, end, site) for eid, site in sites.items()]
    common = set.intersection(*(set(line) for line in lines))
    return {h: value for h in sorted(common) if math.isfinite(value := sum(r[h] for r in lines))}


def _source_identities(hass: HomeAssistant, ids: Sequence[str]) -> dict[str, list[str]]:
    return {eid: [entry.domain, entry.modified_at.isoformat()] for eid in ids
            if (entry := hass.config_entries.async_get_entry(eid)) is not None and entry.disabled_by is None}


async def async_live_grids(hass: HomeAssistant, ids: Sequence[str], line: Mapping[str, Any], *,
                           local_hours: Sequence[float] = ()) -> tuple[dict[float, float], dict[float, float]]:
    """Read live forecasts once; only admit complete unambiguous source coverage."""
    if not ids or line.get("forecast_scope_ambiguous"):
        return {}, {}
    sources = _source_identities(hass, ids)
    if len(sources) != len(set(ids)):
        return {}, {}
    sites = {eid: _site(hass, eid) for eid in ids}
    raw = await async_solar_forecast_by_entry(hass, list(ids))
    if sources != _source_identities(hass, ids) or sites != {eid: _site(hass, eid) for eid in ids}:
        return {}, {}
    utc = _live_grid(raw, sites, 0.0, math.inf)
    local = _live_grid(raw, sites, local_hours[0], local_hours[-1] + HOUR) if local_hours else {}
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
            value = sum(r[h][0] for r in lines)
            if not math.isfinite(value):
                continue
            combined[h] = value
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


def source_receipt(hass: HomeAssistant, coordinator: Any) -> tuple[Any, ...]:
    """The selected installation, including each provider's config identity."""
    solar = (((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("solar")) or {}
    ids = list(dict.fromkeys(str(e) for e in solar.get("forecast_entries") or []))
    return (ids, bool(solar.get("forecast_scope_ambiguous")), _source_identities(hass, ids),
            {eid: _site(hass, eid) for eid in ids})


async def async_read(hass: HomeAssistant, coordinator: Any, hours: Sequence[float], now: float, *,
                     outlook_hours: Sequence[float] = ()) -> Snapshot:
    """Fetch valid current slots first, falling back only for the same source and local day.

    The coordinator's existing DB is scoped to a single heat pump. Only the
    exact energy-dashboard forecast entries are accepted; control and learning
    continue to read their existing independent fresh inputs.
    """
    def scope() -> tuple[list[str], bool]:
        solar = (((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("solar") or {})
        return (list(dict.fromkeys(str(e) for e in solar.get("forecast_entries") or [])),
                bool(solar.get("forecast_scope_ambiguous")))

    ids, ambiguous = scope()
    if not ids:
        return Snapshot({}, None)
    if ambiguous:
        return Snapshot({}, dict(SCOPE_UNAVAILABLE))
    lock = getattr(coordinator, "_pv_forecast_cache_lock", None)
    if not isinstance(lock, asyncio.Lock):
        lock = coordinator._pv_forecast_cache_lock = asyncio.Lock()
    async with lock:
        return await _read_locked(hass, coordinator.db, ids, hours, now, outlook_hours,
                                  lambda: scope() == (ids, ambiguous))


async def _read_locked(hass: HomeAssistant, db: Any, ids: list[str], hours: Sequence[float], now: float,
                       outlook_hours: Sequence[float], scope_current: Callable[[], bool]) -> Snapshot:
    sources = _source_identities(hass, ids)
    sites = {eid: _site(hass, eid) for eid in ids}

    def current() -> bool:
        return (scope_current() and sources == _source_identities(hass, ids)
                and sites == {eid: _site(hass, eid) for eid in ids})

    try:
        previous = await db.async_get_model_state(KEY)
    except aiosqlite.Error:
        _LOGGER.debug("Could not read stored Planner PV forecast", exc_info=True)
        previous = None
    if not current():
        return Snapshot({}, {"status": "unavailable"})
    raw = await async_solar_forecast_by_entry(hass, list(sources))
    if not current():
        return Snapshot({}, {"status": "unavailable"})
    cache: dict[str, Any] = {}
    best = []
    fresh = []
    for eid in ids:
        identity = sources.get(eid)
        values = _bucket(raw.get(eid, {}), hours, sites[eid]) if identity is not None else {}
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
    if not current():
        return Snapshot({}, {"status": "unavailable"})
    combined = _combine(best, fresh, hours, now)
    if not outlook_hours:
        return combined
    outlook = [_bucket(raw.get(eid, {}), outlook_hours, sites[eid]) if eid in sources else {} for eid in ids]
    common = set.intersection(*(set(line) for line in outlook))
    return Snapshot(combined.watt_hours, combined.status,
                    {h: value for h in sorted(common) if math.isfinite(value := sum(r[h] for r in outlook))}, combined.cached)
