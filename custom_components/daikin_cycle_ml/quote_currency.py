"""Independent denomination checks for tariff quote evidence.

A quoted unit is not a conversion instruction. These checks accept equivalent
currency/kWh spellings only; an explicitly conflicting denomination poisons
the entire observation rather than allowing other rows to cover its interval.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from .fixed_tariff import valid_currency
from .engine.energy_detect import GENERIC_TIME, GENERIC_VALUE, PRICE_ADAPTERS


def unit_currency(unit: Any) -> str | None:
    if not isinstance(unit, str):
        return None
    symbol = {"€/kWh": "EUR", "£/kWh": "GBP"}.get(unit)
    match = re.fullmatch(r"([A-Z]{3})/kWh", unit)
    currency = symbol or (match.group(1) if match else None)
    return currency if valid_currency(currency) else None


def consistent(row: Mapping[str, Any], currency: str | None) -> bool:
    """Optional fields may be absent, but never contradict the primary unit."""
    declared = row.get("currency")
    if declared is not None and (currency is None or declared != currency):
        return False
    for field in ("unit", "unit_of_measurement"):
        unit = row.get(field)
        if unit is not None and (currency is None or unit_currency(unit) != currency):
            return False
    return True


def observation_consistent(attrs: Mapping[str, Any], keys: Sequence[str]) -> bool:
    """Check all quote rows supplied by this observation, even duplicates."""
    currency = unit_currency(attrs.get("unit_of_measurement"))
    if not consistent(attrs, currency):
        return False
    return all(
        consistent(row, currency)
        for key in keys
        if isinstance(period := attrs.get(key), (list, tuple))
        for row in period
        if isinstance(row, Mapping)
    )


def provider_keys(platform: str, attrs: Mapping[str, Any]) -> tuple[str, ...]:
    """The provider's price-list attributes, or recognizable generic quotes."""
    adapter = PRICE_ADAPTERS.get(platform)
    if adapter is not None:
        return adapter[0]
    return tuple(
        key for key, period in attrs.items() if isinstance(period, (list, tuple))
        and any(isinstance(row, Mapping) and any(t in row for t in GENERIC_TIME)
                and any(v in row for v in GENERIC_VALUE) for row in period)
    )
