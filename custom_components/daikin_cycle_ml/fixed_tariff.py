"""Explicit currency evidence for fixed Energy dashboard rates."""
from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.helpers import config_validation as cv

OPTION = "confirmed_fixed_tariff_v1"
DIRECTIONS = ("import", "export")


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def source(prefs: Mapping[str, Any] | None, direction: str,
           line: Mapping[str, Any]) -> dict[str, Any] | None:
    """Identify the exact selected grid statistic, never merely its numeric rate."""
    number = _number(line.get("number"))
    if number is None or line.get("from") != "energy_dashboard":
        return None
    suffix = "from" if direction == "import" else "to"
    stat = f"stat_energy_{suffix}"
    money = "stat_cost" if direction == "import" else "stat_compensation"
    seen: list[tuple[Any, Any, Any, Any]] = []
    meters: list[Any] = []
    for grid in (prefs or {}).get("energy_sources") or []:
        if grid.get("type") != "grid":
            continue
        for flow in grid.get(f"flow_{suffix}") or []:
            meters.append(flow.get(stat))
            seen.append((flow.get(stat), flow.get("entity_energy_price"), flow.get("number_energy_price"), flow.get(money)))
        if grid.get(stat):
            meters.append(grid[stat])
            extra = "_export" if direction == "export" else ""
            seen.append((grid[stat], grid.get(f"entity_energy_price{extra}"),
                         grid.get(f"number_energy_price{extra}"), grid.get(money)))
    # HA gives a dedicated monetary statistic precedence over a generated
    # cost sensor. Its retained rate is not proof of the active tariff.
    quotes = [row for row in seen if row[1] or row[2] is not None or row[3] is not None]
    if len(quotes) != 1:
        return None
    meter, entity, raw, monetary_stat = quotes[0]
    if (not isinstance(meter, str) or not meter or meters.count(meter) != 1
            or entity or monetary_stat is not None or _number(raw) != number):
        return None
    return {"source_type": "ha_energy_fixed", "statistic_id": meter, "number": number}


def confirmation(selected: Mapping[str, Any], currency: str, now: float) -> dict[str, Any]:
    """Record an explicitly selected ISO denomination for this exact source."""
    return {**selected, "currency": currency, "unit": f"{currency}/kWh", "confirmed_ts": now}


def valid_currency(value: Any) -> bool:
    if not isinstance(value, str) or re.fullmatch(r"[A-Z]{3}", value) is None:
        return False
    try:
        return bool(cv.currency(value) == value)
    except vol.Invalid:
        return False


def confirmed_records(value: Any) -> dict[str, Any]:
    """Treat malformed or unrelated persisted options as unconfirmed."""
    return {d: value[d] for d in DIRECTIONS if d in value} if isinstance(value, Mapping) else {}


def evidence(selected: Mapping[str, Any] | None, record: Any, currency: str) -> dict[str, Any]:
    """An old or missing confirmation cannot supply a denomination."""
    if not isinstance(record, Mapping):
        return {"status": "unconfirmed"}
    if selected is None or any(record.get(k) != v for k, v in selected.items()):
        return {"status": "source_changed"}
    confirmed = record.get("currency")
    timestamp = _number(record.get("confirmed_ts"))
    if not valid_currency(confirmed) or record.get("unit") != f"{confirmed}/kWh" or timestamp is None or timestamp <= 0:
        return {"status": "unconfirmed"}
    return {"status": "confirmed" if confirmed == currency else "currency_mismatch",
            "currency": confirmed, "unit": record["unit"], "confirmed_ts": timestamp,
            "statistic_id": selected["statistic_id"]}
