"""Read-only auto tariff preview. Explicit prices still use the existing path."""
from __future__ import annotations

import asyncio
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo

import voluptuous as vol

from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

PREVIEW_MARKETS = {"BE", "FR", "NL"}
_ACTIONS = {"nordpool": "get_prices_for_date", "energyzero": "get_energy_prices",
            "zonneplan": "get_electricity_prices"}
_PROVIDER = {"nordpool": "Nord Pool", "energyzero": "EnergyZero",
             "zonneplan": "Zonneplan", "octopus_energy": "Octopus Agile"}


@dataclass(frozen=True)
class Feed:
    provider: str
    key: str
    market: str
    retail: bool
    meter: tuple[str, str] | None = None

def _feeds(hass: HomeAssistant) -> list[Feed]:
    country = hass.config.country
    candidates: list[Feed] = []
    for domain in _ACTIONS:
        for entry in hass.config_entries.async_entries(domain, include_ignore=False, include_disabled=False):
            if domain == "nordpool":
                areas = PREVIEW_MARKETS.intersection(entry.data.get("areas") or ())
                for area in areas:
                    if area == country or (country is None and len(entry.data["areas"]) == 1):
                        candidates.append(Feed(domain, entry.entry_id, area, False))
            elif country in (None, "NL"):
                candidates.append(Feed(domain, entry.entry_id, "NL", domain == "zonneplan"))
    if country in (None, "GB"):
        registry = er.async_get(hass)
        for state in hass.states.async_all("sensor"):
            entity = registry.async_get(state.entity_id)
            a = state.attributes
            if (entity is not None and entity.platform == "octopus_energy"
                    and a.get("is_export") is False
                    and a.get("mpan") and a.get("serial_number")
                    and entity.unique_id == _octopus_key(a) + "_current_rate"
                    and str(a.get("tariff", "")).startswith("E-1R-AGILE-")):
                candidates.append(Feed("octopus_energy", entity.unique_id, "GB", True,
                                       (str(a["mpan"]), str(a["serial_number"]))))
    return candidates

def _octopus_key(attributes: Mapping[str, Any]) -> str:
    return f"octopus_energy_electricity_{attributes.get('serial_number')}_{attributes.get('mpan')}"

def _scalar(state: State) -> list[tuple[float, float, float]]:
    """Only explicit native quote bounds and units can establish a current rate."""
    a = state.attributes
    units = {"GBP/kWh": 1.0, "£/kWh": 1.0, "p/kWh": 0.01, "GBp/kWh": 0.01}
    scale = units.get(str(a.get("unit_of_measurement")))
    if scale is None:
        return []
    try:
        price = float(state.state)
    except ValueError:
        return []
    return _intervals([{"start": a.get("start"), "end": a.get("end"), "price": price}], scale=scale)


def _ts(value: Any) -> float | None:
    try:
        dt = datetime.fromisoformat(value) if isinstance(value, str) else value
        return dt.timestamp() if isinstance(dt, datetime) and dt.utcoffset() is not None else None
    except (ValueError, OverflowError, OSError):
        return None

def _intervals(value: Any, *, start_key: str = "start", rate_key: str = "price",
               seconds: float | None = None, scale: float = 1.0) -> list[tuple[float, float, float]]:
    """Accept only finite, signed interval prices with absolute timestamps."""
    out: list[tuple[float, float, float]] = []
    for row in value if isinstance(value, list) else []:
        if not isinstance(row, Mapping):
            continue
        start = _ts(row.get(start_key))
        end = _ts(row.get("end")) if seconds is None else None if start is None else start + seconds
        price = row.get(rate_key)
        if (start is not None and end is not None and end - start in (900, 1800, 3600)
                and isinstance(price, (int, float)) and not isinstance(price, bool) and math.isfinite(price)):
            out.append((start, end, round(price * scale, 7)))
    return sorted(set(out))

def _energyzero_intervals(
    value: Any, seconds: float,
) -> list[tuple[float, float, float]]:
    """New responses carry bounds; old responses only carry their start."""
    out: list[tuple[float, float, float]] = []
    for row in value if isinstance(value, list) else []:
        if not isinstance(row, Mapping):
            continue
        if "start" in row or "end" in row:
            out.extend(_intervals([row]))
        else:
            out.extend(_intervals([row], start_key="timestamp", seconds=seconds))
    return sorted(set(out))


async def _action(hass: HomeAssistant, feed: Feed, **data: Any) -> Mapping[str, Any]:
    """The provider owns refresh and authentication; our call reads its response."""
    try:
        async with asyncio.timeout(5):
            result = await hass.services.async_call(
                feed.provider, _ACTIONS[feed.provider], {"config_entry": feed.key, **data},
                blocking=True, return_response=True,
            )
            return result if isinstance(result, Mapping) else {}
    except (TimeoutError, HomeAssistantError):
        return {}

async def _rows(hass: HomeAssistant, feed: Feed, now: float) -> list[tuple[float, float, float]]:
    if feed.provider == "octopus_energy":
        registry = er.async_get(hass)
        eid = registry.async_get_entity_id("sensor", "octopus_energy", feed.key)
        sensor = hass.states.get(eid) if eid else None
        if (sensor is None or sensor.state in ("unavailable", "unknown")
                or (str(sensor.attributes.get("mpan")), str(sensor.attributes.get("serial_number"))) != feed.meter):
            return []
        base = _octopus_key(sensor.attributes)
        out = []
        for day in ("current", "next"):
            uid = f"{base}_{day}_day_rates"
            eid = registry.async_get_entity_id("event", "octopus_energy", uid)
            event = hass.states.get(eid or f"event.{uid}")
            if event is not None and event.state not in ("unavailable", "unknown"):
                a, s = event.attributes, sensor.attributes
                if a.get("is_export") is not True and (a.get("mpan"), a.get("serial_number"), a.get("tariff_code")) == (
                        s.get("mpan"), s.get("serial_number"), s.get("tariff")):
                    out.extend(_intervals(a.get("rates"), rate_key="value_inc_vat"))
        if not any(start <= now < end for start, end, _ in out):
            # A scalar must never supply a future window or fill a feed gap.
            return _scalar(sensor)
        return sorted(set(out))
    if feed.provider == "nordpool":
        # BE/FR/NL all use this CET/CEST market calendar.
        market_day = datetime.fromtimestamp(now, ZoneInfo("Europe/Brussels")).date()
        today, tomorrow = await asyncio.gather(*(
            _action(hass, feed, date=d.isoformat(), areas=[feed.market], currency="EUR")
            for d in (market_day, market_day + timedelta(days=1))
        ))
        return sorted(set(_intervals(today.get(feed.market), scale=0.001)
                          + _intervals(tomorrow.get(feed.market), scale=0.001)))
    if feed.provider == "energyzero":
        # EnergyZero defaults both bounds to today in HA's calendar. Its
        # service uses datetime strings; ask in the supplier's market calendar.
        zone = ZoneInfo("Europe/Amsterdam")
        market_date = datetime.fromtimestamp(now, zone).date()
        start = datetime.combine(market_date, time(), zone).isoformat()
        end = datetime.combine(market_date + timedelta(days=2), time(), zone).isoformat()
        try:
            data = await _action(hass, feed, interval="quarter", price_type="market",
                                 incl_vat=True, start=start, end=end)
        except vol.Invalid:
            # Older HA action schemas do not accept interval/price_type and
            # document hourly market prices. Never reinterpret rows after a
            # successful quarter-hour call or fill a missing quarter.
            data = await _action(hass, feed, incl_vat=True, start=start, end=end)
            return _energyzero_intervals(data.get("prices"), 3600)
        return _energyzero_intervals(data.get("prices"), 900)
    data = await _action(hass, feed, interval="quarter")
    return _intervals(data.get("prices"))

def _linked_feeds(hass: HomeAssistant, lines: Mapping[str, Any], candidates: list[Feed]) -> list[Feed]:
    # Only a verified native Octopus metering sensor with matching identifiers
    # can disambiguate meters. Do not equate account-wide device identity or
    # friendly names with a particular physical electricity meter.
    imports = lines.get("grid", {}).get("imports") or ()
    reg = er.async_get(hass)
    meters = set()
    for eid in imports:
        entity = reg.async_get(eid)
        state = hass.states.get(eid)
        if entity is not None and entity.platform == "octopus_energy" and state is not None:
            a = state.attributes
            if a.get("is_export") is False and a.get("mpan") and a.get("serial_number"):
                meters.add((str(a["mpan"]), str(a["serial_number"])))
    return [feed for feed in candidates if feed.meter in meters]

def _provider_status(feed: Feed) -> dict[str, Any]:
    return {"status": "unavailable", "reason": "unavailable", "provider": _PROVIDER[feed.provider],
            "market": feed.market, "vat_basis": "excluded" if feed.provider == "nordpool" else "included",
            "currency": "GBP" if feed.market == "GB" else "EUR", "basis": "retail" if feed.retail else "market"}

def _choose(candidates: list[Feed], linked: list[Feed]) -> list[Feed]:
    if linked:
        return linked
    if len({f.market for f in candidates}) > 1:
        return candidates
    return [f for f in candidates if f.retail] or candidates


async def async_preview(hass: HomeAssistant, coordinator: Any, now: float) -> dict[str, Any]:
    """Select a single compatible source; do not switch on a data outage."""
    lines = (getattr(coordinator, "energy_setup", None) or {}).get("lines", {})
    line = lines.get("import_price", {})
    if line.get("status") != "missing":
        coordinator._auto_tariff_feed = None
        return {}
    candidates = _feeds(hass)
    linked = _linked_feeds(hass, lines, candidates)
    best = _choose(candidates, linked)
    cached = getattr(coordinator, "_auto_tariff_feed", None)
    previous = cached if isinstance(cached, Feed) else None
    if previous is not None and hass.config.country not in (None, previous.market):
        coordinator._auto_tariff_feed = None
        previous = None
    if previous is not None and previous not in candidates:
        # Discovery can lose a provider entirely (for instance Octopus
        # dropping tariff attributes). Do not temporarily adopt another.
        return _provider_status(previous) | {"reason": "selected_source_unavailable"}
    if len(best) > 1 or (previous is not None and linked and previous not in linked):
        return {"status": "ambiguous"}
    if not best:
        return {}
    selected = previous or best[0]
    data = _provider_status(selected)
    if hass.config.currency != data["currency"]:
        return {"status": "currency"}
    try:
        rows = await _rows(hass, selected, now)
    except vol.Invalid:
        return data
    if any(left[1] > right[0] for left, right in pairwise(rows)):
        return data | {"reason": "overlap"}
    active = next((r for r in rows if r[0] <= now < r[1]), None)
    if active is None:
        return data | {"reason": "expired"} if rows and rows[-1][1] <= now else data
    end = active[1]
    future = []
    for row in rows:
        if row[0] < end:
            continue
        if row[0] != end:
            break
        future.append(row)
        end = row[1]
    coordinator._auto_tariff_feed = selected
    market_zone = ZoneInfo("Europe/London" if selected.market == "GB" else "Europe/Brussels")
    tomorrow = datetime.fromtimestamp(now, market_zone).date() + timedelta(days=1)
    next_start = datetime.combine(tomorrow, time(), market_zone).timestamp()
    next_end = datetime.combine(tomorrow + timedelta(days=1), time(), market_zone).timestamp()
    data.pop("reason")
    data.update(status="available", rate=active[2], expires=active[1], through=end,
                coverage="gap" if end < rows[-1][1] else "continuous" if future else "current_only",
                tomorrow_available=any(a < next_end and b > next_start for a, b, _ in rows))
    if future:
        at, until, rate = min(future, key=lambda row: row[2])
        data["cheapest"] = {"start": at, "end": until, "rate": rate}
    return data
