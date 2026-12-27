"""Local previews of published tariff intervals, not metering or control data."""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime, time, timedelta
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import DOMAIN

Quote = tuple[float, float, float]
SavedQuote = tuple[float, float, float, float]
MAX_AGE_S = 48 * 3600
MAX_QUOTES = 204  # two local calendar days, each with up to 25 hours


def cache_store(hass: HomeAssistant, coordinator: Any, purpose: str) -> Store[dict[str, Any]] | None:
    """Keep caches independent per Daikin system, and from accounting."""
    key = getattr(getattr(coordinator, "entry", None), "entry_id", None)
    if not isinstance(key, str) or not key:
        return None
    return Store(hass, 1, f"{DOMAIN}.tariff_{purpose}_{key}", private=True)


def day_bounds(now: float, zone: ZoneInfo) -> tuple[float, float]:
    day = datetime.fromtimestamp(now, zone).date()
    return (datetime.combine(day, time(), zone).timestamp(),
            datetime.combine(day + timedelta(days=2), time(), zone).timestamp())


def overlaps(quotes: Sequence[Quote] | Sequence[SavedQuote]) -> bool:
    return any(left[1] > right[0] for left, right in pairwise(quotes))


def _parse(data: Any, key: str, now: float, bounds: tuple[float, float]) -> list[SavedQuote]:
    if not isinstance(data, dict) or data.get("source") != key:
        return []
    raw = data.get("quotes")
    if not isinstance(raw, list):
        return []
    rows: list[SavedQuote] = []
    for row in raw[:MAX_QUOTES]:
        if not isinstance(row, (list, tuple)) or len(row) != 4 or not all(
            type(v) in (int, float) for v in row
        ):
            continue
        try:
            start, end, value, updated = map(float, row)
        except OverflowError:
            continue
        if not all(math.isfinite(v) for v in (start, end, value, updated)):
            continue
        if (bounds[0] <= start < end <= bounds[1] and end - start in (900, 1800, 3600)
                and 0 <= now - updated <= MAX_AGE_S):
            rows.append((start, end, value, updated))
    rows.sort()
    return [] if overlaps(rows) else rows


async def merge(
    store: Store[dict[str, Any]] | None, *, key: str, now: float, bounds: tuple[float, float],
    live: list[Quote],
) -> tuple[list[Quote], dict[str, Any] | None]:
    """Return native quotes and indicate which retained prices were reused.

    New intervals supersede overlapping old quotes without slicing the latter.
    We never extrapolate missing intervals or relabel retained quotes as fresh.
    """
    if store is None:
        return live, None
    try:
        old = _parse(await store.async_load(), key, now, bounds)
    except (HomeAssistantError, OSError):
        old = []
    fresh = [r for r in live if bounds[0] <= r[0] < r[1] <= bounds[1]]
    retained = [r for r in old if not any(r[0] < end and r[1] > start for start, end, _ in live)]
    combined = sorted([*retained, *((s, e, p, now) for s, e, p in fresh)])[:MAX_QUOTES]
    if fresh:
        try:
            await store.async_save({"source": key, "quotes": combined})
        except (HomeAssistantError, OSError):
            pass  # a storage failure does not suppress a provider's live rates
    cached = [r for r in retained if r[1] > now]
    active = [r for r in retained if r[0] <= now < r[1]]
    new_ahead = [r for r in fresh if r[1] > now]
    status = "partial" if cached and new_ahead else "cached" if cached else "fresh" if new_ahead else "unavailable"
    useful = [r for r in combined if r[1] > now]
    through = now
    for start, end, _price, _received in useful:
        if start > through:
            break
        through = end
    details = {"status": status, "updated_ts": min((r[3] for r in useful), default=None),
               "covered_until_ts": through if through > now else None, "current_cached": bool(active)}
    # Keep valid provider rows even when outside this bounded persistence horizon.
    return sorted([*live, *((s, e, p) for s, e, p, _ in retained)]), details
