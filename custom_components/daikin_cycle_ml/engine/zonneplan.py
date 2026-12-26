"""Read-only contract for fsaris/home-assistant-zonneplan-one, 2026.12.1.

Upstream 194a7cf publishes the modern hourly and quarter-hourly forecast as
explicit intervals of tax-inclusive raw EUR amounts (10^-7 EUR/kWh).
The legacy flat forecast is handled by energy_detect, not this parser.
No credentials, provider service calls or controls are required.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import datetime
from itertools import pairwise
from typing import Any

DOMAIN = "zonneplan_one"
UNITS = ("EUR/kWh", "€/kWh")
GAS_UNITS = ("EUR/m³", "€/m³")
ROLE_KEYS = {
    "current_quarter_hourly_electricity_tariff": "import_quarter",
    "current_hourly_electricity_tariff": "import_hour",
    "current_electricity_tariff": "import_legacy",
    "current_return_price": "export_estimate",
    "current_epex_price": "market_only",
    "electricity_consumption_today": "grid_import",
    "electricity_returned_today": "grid_export",
    "yield_today": "pv_today",
    "yield_total": "pv_total",
    "state_of_charge": "battery_soc",
    "delivery_today": "battery_delivery",
    "production_today": "battery_production",
    "dynamic_charging_enabled": "battery_dynamic",
    "battery_control_mode": "battery_mode",
    "powerplay_scenario": "battery_scenario",
    "charge_point_power": "ev_power",
    "charge_point_energy_delivered_session": "ev_session",
    "gas_consumption_today": "gas_meter",
    "current_gas_tariff": "gas_price",
}
Quote = tuple[float, float, float]


def _time(value: Any) -> float | None:
    try:
        date = datetime.fromisoformat(value) if isinstance(value, str) else value
        return date.timestamp() if isinstance(date, datetime) and date.utcoffset() is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def _eur(row: Mapping[str, Any], units: tuple[str, ...]) -> bool:
    currency = row.get("currency")
    return (currency in (None, "EUR") and all(row.get(key) in (None, *units)
                                              for key in ("unit", "unit_of_measurement")))


def modern_quotes(attrs: Mapping[str, Any]) -> list[Quote] | None:
    """None means legacy shape; [] means unusable modern forecast.

    Only actual aware bounds and inclusive amounts are accepted. Unknown gaps
    remain gaps; overlapping, duplicate or mixed malformed intervals fail closed.
    """
    quotes = _quotes(attrs, UNITS, (900, 3600))
    if quotes and len({end - start for start, end, _ in quotes}) != 1:
        return []                     # upstream hourly and quarter-hourly are separate feeds
    return quotes


def gas_quotes(attrs: Mapping[str, Any]) -> list[Quote] | None:
    """Explicit gas delivery days can be 23, 24 or 25 hours across DST."""
    return _quotes(attrs, GAS_UNITS, (23 * 3600, 24 * 3600, 25 * 3600))


def _quotes(attrs: Mapping[str, Any], units: tuple[str, ...], widths: tuple[int, ...]) -> list[Quote] | None:
    raw = attrs.get("forecast")
    if not isinstance(raw, (tuple, list)) or not any(
            isinstance(row, Mapping) and ("price_tax_included" in row or "end_date" in row) for row in raw):
        return None
    if attrs.get("unit_of_measurement") not in units or not _eur(attrs, units):
        return []
    out: list[Quote] = []
    for row in raw:
        if not isinstance(row, Mapping) or not _eur(row, units):
            return []
        start, end = _time(row.get("start_date")), _time(row.get("end_date"))
        tax = row.get("price_tax_included")
        if not isinstance(tax, Mapping) or not _eur(tax, units):
            return []
        amount = tax.get("amount")
        if type(amount) is not int or start is None or end is None or end - start not in widths:
            return []
        try:
            price = amount / 10_000_000
        except OverflowError:
            return []
        out.append((start, end, price))
    out.sort()
    if any(left[1] > right[0] for left, right in pairwise(out)):
        return []
    return out


def current_matches(quotes: Sequence[Quote], state: Any, now: float) -> bool:
    """The live entity's native EUR/kWh value attests the current interval."""
    try:
        value = float(state)
    except (TypeError, ValueError, OverflowError):
        return False
    active = [p for start, end, p in quotes if start <= now < end]
    return len(active) == 1 and math.isfinite(value) and math.isclose(active[0], value, rel_tol=0, abs_tol=2e-6)


def candidates(entities: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """Disclose exact registered roles only. Never nominate a billing source.

    A Home Assistant account may contain several separate addresses/contracts;
    the Energy dashboard or explicit selection remains the scope authority.
    """
    result: dict[str, list[str]] = {}
    for row in entities:
        entity = row.get("entity_id")
        if row.get("platform") != DOMAIN or not isinstance(entity, str) or not entity.startswith(("sensor.", "binary_sensor.")):
            continue
        role = ROLE_KEYS.get(str(row.get("translation_key")))
        if role:
            result.setdefault(role, []).append(entity)
    return {role: sorted(set(ids)) for role, ids in result.items()}


def scoped_candidates(entities: Sequence[Mapping[str, Any]], selected: set[str]) -> dict[str, list[str]]:
    """Only expose linked devices, or one unambiguous electricity contract.

    No account-level inference: a provider config entry can hold several homes.
    Unlinked assets are documented rather than named across installations.
    """
    own = [row for row in entities if row.get("platform") == DOMAIN]
    devices = {row["device_id"] for row in own
               if row.get("entity_id") in selected and row.get("device_id")}
    if not any(row.get("entity_id") in selected for row in own):
        imports = [row for row in own if ROLE_KEYS.get(str(row.get("translation_key"))) in (
            "import_quarter", "import_hour", "import_legacy")]
        contracts = {row.get("device_id") for row in imports}
        if len(contracts) == 1 and all(contracts):
            devices.update(contracts)
    return candidates([row for row in own if row.get("entity_id") in selected or
                       row.get("device_id") in devices])


def selected_ids(lines: Mapping[str, Any], devices: Sequence[Mapping[str, Any]]) -> set[str]:
    """The entities explicitly selected as energy sources or household loads."""
    selected = {row["entity"] for row in devices if isinstance(row.get("entity"), str)}
    for line in lines.values():
        if line.get("status") in ("not_used", "missing"):
            continue
        for key in ("entity", "meter", "soc"):
            if isinstance(line.get(key), str):
                selected.add(line[key])
        for key in ("entities", "imports", "exports", "ins", "outs"):
            selected.update(item for item in line.get(key) or [] if isinstance(item, str))
        price = line.get("price") or {}
        if isinstance(price.get("entity"), str):
            selected.add(price["entity"])
    return selected
