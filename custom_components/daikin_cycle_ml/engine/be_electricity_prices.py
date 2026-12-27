"""Read-only tariff contract for renaudallard/homeassistant_be_electricity_prices.

Validated against upstream 901941dd: the current_price sensor reports all-in
EUR/kWh, while injection_price reports a distinct export schedule. Both use local
ISO timestamps without explicit interval ends. No provider API calls or writes.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import datetime
from itertools import pairwise
from typing import Any

DOMAIN = "be_electricity_prices"
UNITS = ("EUR/kWh", "€/kWh")
Quote = tuple[float, float, float]


def _eur(row: Mapping[str, Any]) -> bool:
    return row.get("currency") in (None, "EUR") and all(
        row.get(key) in (None, *UNITS) for key in ("unit", "unit_of_measurement"))


def _number(value: Any) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        price = float(value)
    except OverflowError:
        return None
    return price if math.isfinite(price) else None


def _date(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        date = datetime.fromisoformat(value)
        if date.utcoffset() is not None and date.timestamp() % 900 == 0:
            return date
    except (ValueError, OverflowError, OSError):
        pass
    return None


def _full_hourly(rows: Sequence[tuple[datetime, float]]) -> bool:
    """One whole local day proves the hourly grid, including DST days.

    Without this positive evidence, sparse on-hour timestamps could actually
    be quarter-hour rows separated by gaps. In that case cover only quarters.
    """
    return (len(rows) in (23, 24, 25) and rows[0][0].hour == 0
            and rows[-1][0].hour == 23 and all(date.minute == 0 for date, _ in rows)
            and all(b[0].timestamp() - a[0].timestamp() == 3600 for a, b in pairwise(rows)))


def _quotes(attrs: Mapping[str, Any], value_key: str) -> list[Quote]:
    if attrs.get("unit_of_measurement") not in UNITS or not _eur(attrs):
        return []
    buckets: list[list[tuple[datetime, float]]] = []
    seen: set[float] = set()
    for key in ("today", "tomorrow"):
        raw = attrs.get(key, [])
        if not isinstance(raw, (tuple, list)):
            return []
        parsed: list[tuple[datetime, float]] = []
        for row in raw:
            if not isinstance(row, Mapping) or not _eur(row):
                return []
            date, price = _date(row.get("start")), _number(row.get(value_key))
            if date is None or price is None or date.timestamp() in seen:
                return []
            seen.add(date.timestamp())
            parsed.append((date, price))
        parsed.sort(key=lambda quote: quote[0].timestamp())
        if parsed and any(date.date() != parsed[0][0].date() for date, _ in parsed):
            return []
        buckets.append(parsed)
    today, tomorrow = buckets
    if today and tomorrow and (tomorrow[0][0].date() - today[0][0].date()).days != 1:
        return []
    rows = today + tomorrow
    has_quarter = any(date.minute != 0 for date, _ in rows)
    hourly = any(_full_hourly(bucket) for bucket in buckets)
    if hourly and has_quarter:
        return []  # the contract settles on one grid; do not blend contradictory feeds
    width = 3600 if hourly else 900
    quotes = [(date.timestamp(), date.timestamp() + width, price) for date, price in rows]
    return [] if any(a[1] > b[0] for a, b in pairwise(quotes)) else quotes


def import_quotes(attrs: Mapping[str, Any]) -> list[Quote]:
    """All-in variable consumption charges, never commodity-only prices.

    The upstream current_price state explicitly reports whether its tariff-card
    snapshot is stale. Missing evidence is not permission to plan on old costs.
    """
    return _quotes(attrs, "all_in") if attrs.get("snapshot_stale") is False else []


def export_quotes(attrs: Mapping[str, Any]) -> list[Quote]:
    """Feed-in quotes; caller must also attest the contract's import freshness.

    The injection_price entity does not expose a snapshot-stale field upstream.
    """
    return _quotes(attrs, "injection") if attrs.get("snapshot_stale", False) is False else []


def current_matches(quotes: Sequence[Quote], state: Any, now: float) -> bool:
    """Only a matching current native state attests the active quote interval."""
    if isinstance(state, bool):
        return False
    try:
        current = float(state)
    except (TypeError, ValueError, OverflowError):
        return False
    active = [price for start, end, price in quotes if start <= now < end]
    return len(active) == 1 and math.isfinite(current) and math.isclose(current, active[0], rel_tol=0, abs_tol=2e-6)
