"""Read-only auto tariff preview. Explicit prices still use the existing path."""
from __future__ import annotations

import asyncio
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant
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
                    and state.entity_id.startswith("sensor.octopus_energy_electricity_")
                    and state.entity_id.endswith("_current_rate")
                    and a.get("is_export") is False
                    and a.get("mpan") and a.get("serial_number")
                    and str(a.get("tariff", "")).startswith("E-1R-AGILE-")):
                candidates.append(Feed("octopus_energy", state.entity_id, "GB", True))
    return candidates


def _ts(value: Any) -> float | None:
    try:
        dt = datetime.fromisoformat(value) if isinstance(value, str) else value
        return dt.timestamp() if isinstance(dt, datetime) and dt.utcoffset() is not None else None
    except (ValueError, OverflowError):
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


async def _action(hass: HomeAssistant, feed: Feed, **data: Any) -> Any:
    try:
        async with asyncio.timeout(5):
            return await hass.services.async_call(
                feed.provider, _ACTIONS[feed.provider], {"config_entry": feed.key, **data},
                blocking=True, return_response=True,
            ) or {}
    except (TimeoutError, HomeAssistantError):
        return {}


async def _rows(hass: HomeAssistant, feed: Feed, now: float) -> list[tuple[float, float, float]]:
    if feed.provider == "octopus_energy":
        sensor = hass.states.get(feed.key)
        if sensor is None or sensor.state in ("unavailable", "unknown"):
            return []
        base = feed.key.removeprefix("sensor.").removesuffix("_current_rate")
        out = []
        for day in ("current", "next"):
            event = hass.states.get(f"event.{base}_{day}_day_rates")
            if event is not None and event.state not in ("unavailable", "unknown"):
                a, s = event.attributes, sensor.attributes
                if (a.get("mpan"), a.get("serial_number"), a.get("tariff_code")) == (
                        s.get("mpan"), s.get("serial_number"), s.get("tariff")):
                    out.extend(_intervals(a.get("rates"), rate_key="value_inc_vat"))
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
        data = await _action(hass, feed, interval="quarter", price_type="market", incl_vat=True)
        return _intervals(data.get("prices"), start_key="timestamp", seconds=900)
    data = await _action(hass, feed, interval="quarter")
    return _intervals(data.get("prices"))


async def async_preview(hass: HomeAssistant, coordinator: Any, now: float) -> dict[str, Any]:
    """Select a single compatible source; do not switch on a data outage."""
    lines = (getattr(coordinator, "energy_setup", None) or {}).get("lines", {})
    line = lines.get("import_price", {})
    if line.get("status") != "missing":
        return {}
    candidates = _feeds(hass)
    # Country may be absent, but a GB and a Dutch account are not interchangeable.
    if len({f.market for f in candidates}) > 1:
        return {"status": "ambiguous"}
    best = [f for f in candidates if f.retail] or candidates
    if len(best) != 1:
        return {"status": "ambiguous"} if best else {}
    selected = best[0]
    ccy = "GBP" if selected.market == "GB" else "EUR"
    if hass.config.currency != ccy:
        return {"status": "currency"}
    rows = await _rows(hass, selected, now)
    data: dict[str, Any] = {"status": "unavailable", "provider": _PROVIDER[selected.provider],
                            "currency": ccy, "basis": "retail" if selected.retail else "market"}
    if any(left[1] > right[0] for left, right in pairwise(rows)):
        return data
    active = next((r for r in rows if r[0] <= now < r[1]), None)
    if active is None:
        return data
    end = active[1]
    future = []
    for row in rows:
        if row[0] < end:
            continue
        if row[0] != end:
            break
        future.append(row)
        end = row[1]
    data.update(status="available", rate=active[2], expires=active[1], through=end)
    if future:
        at, until, rate = min(future, key=lambda row: row[2])
        data["cheapest"] = {"start": at, "end": until, "rate": rate}
    return data
