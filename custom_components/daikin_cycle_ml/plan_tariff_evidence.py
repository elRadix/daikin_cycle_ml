"""Source-scoped tariff denomination for live Planner presentation only.

Recorder points still participate in the existing model, but cannot prove a
currency. A provider quote with explicit endpoints may independently attest a
whole slot, including a past published quote; no historical currency is inferred
from today's state.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from . import control_ledger as cl
from . import quote_currency
from .engine import day_plan as dp
from .engine import energy_detect as ed
from .engine import be_electricity_prices, be_price_sources, zonneplan


@dataclass(frozen=True)
class QuoteSource:
    entity: str
    registry_id: str
    platform: str
    state: State
    currency: str
    role: str | None = None


def be_role(reg: Any) -> str | None:
    """Canonical provider role, never infer from a mutable entity ID."""
    if reg is None or reg.disabled:
        return None
    return be_price_sources.role(reg.platform, reg.translation_key, reg.unique_id, reg.config_entry_id)


def _observation_ok(platform: str, attrs: Mapping[str, Any], currency: str) -> bool:
    keys = quote_currency.provider_keys(platform, attrs)
    return (quote_currency.unit_currency(attrs.get("unit_of_measurement")) == currency
            and quote_currency.observation_consistent(attrs, keys))


def snapshot(hass: HomeAssistant, entity: Any) -> QuoteSource | None:
    if not isinstance(entity, str):
        return None
    state = hass.states.get(entity)
    reg = er.async_get(hass).async_get(entity)
    if state is None or reg is None or reg.disabled or reg.platform in ("energy", "daikin_cycle_ml"):
        return None
    if state.state in ("unknown", "unavailable"):
        return None
    currency = quote_currency.unit_currency(state.attributes.get("unit_of_measurement"))
    if currency is None or not _observation_ok(reg.platform, state.attributes, currency):
        return None
    role = be_role(reg) if reg.platform == be_electricity_prices.DOMAIN else None
    if reg.platform == be_electricity_prices.DOMAIN and (
            role is None or currency != "EUR"
            or (role == "import_price" and state.attributes.get("snapshot_stale") is not False)):
        return None
    return QuoteSource(entity, reg.id, reg.platform, state, currency, role)


def unchanged(hass: HomeAssistant, source: QuoteSource) -> bool:
    current = snapshot(hass, source.entity)
    return current == source and current.state is source.state if current is not None else False


def _timestamp(value: Any) -> float | None:
    try:
        dt = datetime.fromisoformat(value) if isinstance(value, str) else value
        return dt.timestamp() if isinstance(dt, datetime) and dt.utcoffset() is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return n if math.isfinite(n) else None


def _row(source: QuoteSource, row: Mapping[str, Any], starts: Sequence[str],
         values: Sequence[str], rate: Mapping[str, Any], scale: float = 1.0) -> tuple[float, float, float] | None:
    if not quote_currency.consistent(row, source.currency):
        return None
    lo = next((_timestamp(row[k]) for k in starts if k in row), None)
    hi = next((_timestamp(row[k]) for k in ("end", "to", "endsAt", "end_time") if k in row), None)
    raw = next((_number(row[k]) for k in values if k in row), None)
    quote = cl.tariff(rate, None if raw is None else round(raw * scale, 6))    # as the plan reads it
    if lo is None or hi is None or hi - lo not in (900, 1800, 3600) or quote is None or not math.isfinite(quote):
        return None
    return lo, hi, quote


def _bounded(platform: str, rows: Sequence[Any], start_key: str) -> list[Any]:
    """Rows of a back-to-back list with the end their neighbour states. One
    even spacing over the whole list, or no end at all: never across a gap."""
    if platform not in ed.BACK_TO_BACK:
        return list(rows)
    starts = [_timestamp(row.get(start_key)) if isinstance(row, Mapping) else None for row in rows]
    known = [t for t in starts if t is not None]
    steps = {b - a for a, b in pairwise(known)}
    if len(known) != len(rows) or len(steps) != 1:
        return list(rows)
    step = steps.pop()
    return [{"end": datetime.fromtimestamp(t + step, UTC), **row} for t, row in zip(known, rows)]


def declared(source: QuoteSource, rate: Mapping[str, Any], now: float | None = None) -> set[tuple[float, float, float]]:
    """Only explicit bounds in the same declared unit; no inferred cadence."""
    attrs = source.state.attributes
    if not _observation_ok(source.platform, attrs, source.currency):
        return set()
    quotes: set[tuple[float, float, float]] = set()
    if source.platform == be_electricity_prices.DOMAIN:
        # All-in contract values are already retail quotes. Require one
        # current, matching interval and its native currency, not a scalar
        # carried past an unavailable or unpublished slot.
        if source.role != "import_price" or now is None or source.currency != "EUR" or rate.get("formula"):
            return set()
        contract = be_electricity_prices.import_quotes(attrs)
        if not be_electricity_prices.current_matches(contract, source.state.state, now):
            return set()
        return set(contract)
    if source.platform == zonneplan.DOMAIN and (modern := zonneplan.modern_quotes(attrs)) is not None:
        if (now is None or not zonneplan.current_matches(modern, source.state.state, now)
                or any(a[1] != b[0] for a, b in pairwise(modern))):
            return set()
        for start, end, value in modern:
            converted = cl.tariff(rate, value)
            if converted is None or not math.isfinite(converted):
                return set()
            quotes.add((start, end, converted))
        return quotes
    adapter = ed.PRICE_ADAPTERS.get(source.platform)
    if adapter is not None:
        keys, starts, values, scale = adapter
        for key in keys:
            period = attrs.get(key)
            if isinstance(period, (list, tuple)):
                for row in _bounded(source.platform, period, starts[0]):
                    if not isinstance(row, Mapping) or (quote := _row(source, row, starts, values, rate, scale)) is None:
                        return set()
                    quotes.add(quote)
        # A raw scale is only trusted when the sensor's own price per kWh, in
        # its declared unit, matches the current interval (#1683). A prior or
        # future price cannot attest the current observation.
        if scale != 1.0:
            current = cl.tariff(rate, _number(source.state.state))
            active = [q[2] for q in quotes if now is not None and q[0] <= now < q[1]]
            if current is None or len(active) != 1 or not math.isclose(active[0], current, abs_tol=2e-6):
                return set()
        # A provider's own contradictory or incomplete list is not replaced
        # by a scalar with invented bounds.
        return quotes
    scalar = {"start": attrs.get("start"), "end": attrs.get("end"), "value": source.state.state}
    quote = _row(source, scalar, ("start",), ("value",), rate)
    return {quote} if quote is not None else set()


def _matches(prices: Sequence[tuple[float, float | None]],
             quotes: set[tuple[float, float, float]], lo: float, hi: float) -> bool:
    """All parts of an entire displayed slot must match independent quotes."""
    cursor = lo
    for start, end, rate in sorted(quotes):
        if end <= lo or start >= hi:
            continue
        start, end = max(start, lo), min(end, hi)
        if start != cursor:
            return False
        boundaries = [start, *(t for t, _ in prices if start < t < end), end]
        for a, b in pairwise(boundaries):
            paid = dp.step_mean(prices, a, b, complete=True)
            if paid is None or not math.isclose(paid, rate, rel_tol=0.0, abs_tol=1e-8):
                return False
        cursor = end
    return cursor == hi


def evidence(source: QuoteSource, rate: Mapping[str, Any], currency: str,
             prices: Sequence[tuple[float, float | None]], view: Mapping[str, Any], now: float,
             export_status: str | None = None, *, dynamic: bool = False) -> dict[str, Any]:
    """The numerical model stays intact; expose the qualified display subset."""
    proof: dict[str, Any] = {"status": "confirmed" if source.currency == currency else "currency_mismatch",
                            "currency": source.currency, "unit": f"{source.currency}/kWh",
                            "verified_price_ts": [], "verified_history_ts": [], "cost_status": "unconfirmed", "current_status": "unconfirmed"}
    if export_status is not None:
        proof["export_status"] = export_status
    # A configured fixed adder has no independently declared denomination.
    if (rate.get("formula") or {}).get("b") or not _observation_ok(source.platform, source.state.attributes, source.currency):
        proof["status"] = "unconfirmed"
        return proof
    if source.currency != currency:
        return proof
    quotes = declared(source, rate, now)
    rows = [row for row in view.get("price") or [] if isinstance(row, Mapping)
            and isinstance(row.get("ts"), (int, float))
            and _number(row["ts"]) is not None and _number(row.get("v")) is not None]
    needed = [row for row in rows if row["ts"] + dp.H > now]
    # Historical provider quotes are display-only: they must satisfy the same
    # per-slot evidence, but must never become prospective cost authority.
    matched = [row["ts"] for row in rows
                if (mean := dp.step_mean(prices, row["ts"], row["ts"] + dp.H, complete=True)) is not None
                and round(round(mean, 6), 4) == row["v"]
                and _matches(prices, quotes, row["ts"], row["ts"] + dp.H)]
    verified = [ts for ts in matched if ts + dp.H > now]
    proof["verified_price_ts"] = verified
    proof["verified_history_ts"] = [ts for ts in matched if ts + dp.H <= now]
    complete = True
    if source.platform == be_electricity_prices.DOMAIN:
        proof["attribution"] = ("Belgian Electricity Prices · day-ahead fallback: energy-charts.info / "
                                "Bundesnetzagentur | SMARD.de · CC BY 4.0")
        # A known subset does not substantiate a complete forecast cost.
        # Missing tomorrow or a gap in today's rows stays explicitly unknown.
        complete = all(_number(row.get("v")) is not None for row in view.get("price") or []
                       if isinstance(row, Mapping) and (ts := _number(row.get("ts"))) is not None
                       and ts + dp.H > now)
    if complete and needed and len(needed) == len(verified) and export_status in (None, "confirmed"):
        proof["cost_status"] = "confirmed"
    current = _number(view.get("price_now"))
    quote = cl.tariff(rate, _number(source.state.state))
    if dynamic:
        # Do not infer the live tariff from an hourly model mean. The selected
        # entity's scalar must independently agree with one active provider
        # interval, including its half-open real-time bounds across DST.
        active = [q for q in quotes if q[0] <= now < q[1]]
        if quote is not None and len(active) == 1 and math.isclose(active[0][2], quote, rel_tol=0.0, abs_tol=2e-6):
            lo, hi, value = active[0]
            proof.update(current_status="confirmed", current_valid_from=lo,
                         current_valid_until=hi, current_rate=value)
    elif current is not None and quote is not None and current == quote:
        proof["current_status"] = "confirmed"
    return proof


def fixed_evidence(record: Mapping[str, Any], currency: str, rate: float | None,
                   view: Mapping[str, Any], now: float,
                   export_status: str | None = None) -> dict[str, Any]:
    """Apply a confirmed fixed quote only prospectively, never to past slots."""
    proof: dict[str, Any] = {**record, "verified_price_ts": [],
                            "cost_status": "unconfirmed", "current_status": "unconfirmed"}
    if export_status is not None:
        proof["export_status"] = export_status
    confirmed = record.get("confirmed_ts")
    if record.get("status") != "confirmed":
        return proof
    if record.get("currency") != currency:
        proof["status"] = "currency_mismatch"
        return proof
    if (record.get("unit") != f"{currency}/kWh"
            or isinstance(confirmed, bool) or not isinstance(confirmed, (int, float))
            or not math.isfinite(confirmed) or not 0 < confirmed <= now
            or _number(rate) is None):
        proof["status"] = "unconfirmed"
        return proof
    assert rate is not None
    proof["verified_price_ts"] = [
        row["ts"] for row in view.get("price") or []
        if isinstance(row, Mapping) and (ts := _number(row.get("ts"))) is not None
        and ts + dp.H > now and ts >= confirmed
        and row.get("v") == round(round(rate, 6), 4)
    ]
    # A modelled future fixed-rate estimate does not need a historical hour's
    # monetary identity: the constant confirmed rate applies from now onward.
    if export_status in (None, "confirmed"):
        proof["cost_status"] = "confirmed"
    if _number(view.get("price_now")) == rate:
        proof["current_status"] = "confirmed"
    return proof
