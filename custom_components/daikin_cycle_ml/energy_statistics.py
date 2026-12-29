"""#646 §9: running totals for Home Assistant's long-term statistics.

Called by ``savings_tracker.async_refresh`` every 6 h with the finalised
days. Each new day adds once to the totals of ``engine/energy_totals.py``
(model_state ``energy_totals``); the four total sensors read
``coordinator.energy_totals``. Prices come from the control ledger's price
lookup (#652). Green kWh from the recorder's hourly statistics: the heat
pump meter (the Energy dashboard's device line, else this integration's
own ``electrical_energy_total_today``), the solar lines and the grid
export lines.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
from collections.abc import Mapping, Sequence
from typing import Any

from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_conversion import EnergyConverter

from . import control_ledger, quote_currency
from .const import DOMAIN
from .engine import energy_totals as et
from .engine import period_reports as pr

_LOGGER = logging.getLogger(__name__)

TOTALS_KEY = "energy_totals"
HP_SENSOR_KEY = "electrical_energy_total_today"


def _lines(coordinator: Any) -> Mapping[str, Any]:
    return ((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {})


def meters(hass: HomeAssistant, coordinator: Any) -> dict[str, Any]:
    """The statistic ids for green kWh: heat pump, solar, export."""
    lines = _lines(coordinator)
    hp = (lines.get("heat_pump_meter") or {}).get("entity")
    if not isinstance(hp, str):
        hp = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{DOMAIN}_{coordinator.entry.entry_id}_{HP_SENSOR_KEY}")
    solar = [e for e in (lines.get("solar") or {}).get("entities") or [] if isinstance(e, str)]
    export = [e for e in (lines.get("grid") or {}).get("exports") or [] if isinstance(e, str)]
    return {"heat_pump": hp, "solar": solar, "export": export}


async def _hourly(hass: HomeAssistant, ids: Sequence[str], start: dt.datetime,
                  end: dt.datetime) -> dict[str, dict[float, float]]:
    """Hourly ``change`` per statistic id; {} without a recorder."""
    if not ids or "recorder" not in hass.config.components:
        return {}
    from homeassistant.components.recorder.statistics import (  # pylint: disable=import-outside-toplevel
        get_metadata, statistics_during_period,
    )
    from homeassistant.helpers.recorder import get_instance  # pylint: disable=import-outside-toplevel
    def read() -> dict[str, Any]:
        # Recorder forbids combining explicit IDs with a statistic type.
        meta = get_metadata(hass, statistic_ids=set(ids))
        valid = {sid for sid, (_, m) in meta.items()
                 if m["has_sum"] and m["unit_class"] == EnergyConverter.UNIT_CLASS
                 and m["unit_of_measurement"] in EnergyConverter.VALID_UNITS}
        if not valid:
            return {}
        return statistics_during_period(
            hass, start, end, valid, "hour", {EnergyConverter.UNIT_CLASS: UnitOfEnergy.KILO_WATT_HOUR}, {"change"},
        )

    try:
        res = await get_instance(hass).async_add_executor_job(read)
    except Exception:
        _LOGGER.warning("Unable to read hourly energy statistics; will retry", exc_info=True)
        return {}
    out: dict[str, dict[float, float]] = {}
    for sid, rows in (res or {}).items():
        out[sid] = {float(r["start"]): float(ch) for r in rows
                    if isinstance(ch := r.get("change"), (int, float))
                    and not isinstance(ch, bool) and math.isfinite(ch)}
    return out


def _sum(series: Sequence[Mapping[float, float]]) -> dict[float, float]:
    out: dict[float, float] = {}
    for s in series:
        for h, v in s.items():
            out[h] = out.get(h, 0.0) + v
    return out


GREEN_RETRY_DAYS = 60
HOUR_S = 3600


def _green_day_bounds(day: str, tz: dt.tzinfo) -> tuple[float, float]:
    d = dt.date.fromisoformat(day)
    return (dt.datetime.combine(d, dt.time(), tzinfo=tz).timestamp(),
            dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), tzinfo=tz).timestamp())


def _aligned(bounds: tuple[float, float]) -> bool:
    return all(ts % HOUR_S == 0 for ts in bounds)


async def green_by_day(hass: HomeAssistant, m: Mapping[str, Any], days: Sequence[str],
                       tz: dt.tzinfo) -> dict[str, float | None]:
    """Green kWh of each of ``days`` (sorted); None without solar or meter."""
    if not days or not m["solar"] or not isinstance(m["heat_pump"], str):
        return {d: None for d in days}
    start = dt.datetime.combine(dt.date.fromisoformat(days[0]), dt.time(), tzinfo=tz)
    end = dt.datetime.combine(dt.date.fromisoformat(days[-1]) + dt.timedelta(days=1), dt.time(), tzinfo=tz)
    # Recorder can carry an unobserved hour's consumption into the next
    # bucket. Read one prior UTC hour even at a local calendar boundary.
    lookback = dt.datetime.fromtimestamp(start.timestamp() - HOUR_S, dt.UTC)
    # A migrated Energy configuration can reference the same physical
    # meter through both legacy and modern fields; count each ID once.
    solar_ids = list(dict.fromkeys(m["solar"]))
    export_ids = list(dict.fromkeys(m["export"]))
    stats = await _hourly(hass, [m["heat_pump"], *solar_ids, *export_ids], lookback, end)
    hp = stats.get(m["heat_pump"]) or {}
    solar = _sum([stats.get(s) or {} for s in solar_ids])
    export = _sum([stats.get(s) or {} for s in export_ids])
    out: dict[str, float | None] = {}
    for d in days:
        bounds = _green_day_bounds(d, tz)
        lo, hi = bounds
        day_hp = {h: v for h, v in hp.items() if lo <= h < hi}
        reset = any(v < 0 or not math.isfinite(v) for entity in [m["heat_pump"], *m["solar"], *m["export"]]
                    for h, v in stats.get(entity, {}).items() if lo <= h < hi)
        # Recorder hours are UTC buckets. A fractional local midnight cannot
        # be resolved by these coarse rows; leave the day's total incomplete.
        # Missing PV at an active heat-pump hour is not measured zero.
        incomplete_pv = any(
            h not in stats.get(s, {}) for h, v in day_hp.items() if v > 0
            for s in m["solar"]
        )
        # A configured export meter is not a measured zero during an outage.
        incomplete_export = any(
            h not in stats.get(s, {}) for h, v in day_hp.items() if v > 0 and solar.get(h, 0) > 0
            for s in m["export"]
        )
        day_solar = {h: v for h, v in solar.items() if lo <= h < hi}
        # Only a gap relevant to sunny hours can change this attribution.
        # An explicit zero in the current bucket is still valid evidence.
        incomplete_hp = any(
            h not in day_hp or (day_hp[h] > 0 and hp.get(h - HOUR_S, -1.0) < 0)
            for h, v in day_solar.items() if v > 0
        )
        out[d] = (
            et.green_hours(day_hp, day_solar, export)
            if day_hp and _aligned(bounds) and not (reset or incomplete_pv or incomplete_export or incomplete_hp) else None
        )
    return out


async def _green_for_totals(
    hass: HomeAssistant, m: Mapping[str, Any], new: Sequence[str], final: Sequence[str],
    tz: dt.tzinfo, acc: Mapping[str, Any],
) -> dict[str, float | None]:
    todo = sorted(set(new) | (set(acc.get("green_retry") or ()) & set(final)))
    return await green_by_day(hass, m, todo, tz)


def _merge_green_retries(
    res: dict[str, Any], green: Mapping[str, float | None], new: Sequence[str],
    m: Mapping[str, Any], tz: dt.tzinfo, final: Sequence[str],
) -> None:
    for d, v in green.items():
        if d not in new and v is not None:
            res["green_kwh"] = round(float(res["green_kwh"]) + v, 4)
            res["days_green_kwh"] += 1
    pending = []
    if m["solar"] and isinstance(m["heat_pump"], str) and final:
        cutoff = dt.date.fromisoformat(final[-1]) - dt.timedelta(days=GREEN_RETRY_DAYS - 1)
        pending = [d for d, v in green.items() if v is None and d >= cutoff.isoformat()
                   and _aligned(_green_day_bounds(d, tz))]
    if pending:
        res["green_retry"] = pending
    else:
        res.pop("green_retry", None)


def _complete_cost(row: Mapping[str, Any]) -> bool:
    expected = row.get("expected_hours")
    return isinstance(expected, int) and expected > 0 and row.get("priced_hours") == expected


def _finite(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def _avoidance_scope(
    hass: HomeAssistant, src: Mapping[str, Any], day: str, tz: dt.tzinfo,
) -> dict[str, Any] | None:
    entity_id = src["entity"]
    bounds = _green_day_bounds(day, tz)
    entry = er.async_get(hass).async_get(entity_id)
    # A Belgian contract can be switched within the same upstream entry, which
    # is only written by the user's own changes there. A day that began before
    # the last one may have recorded another contract: leave its money unverified.
    if src.get("all_in") is True:
        contract = hass.config_entries.async_get_entry(entry.config_entry_id or "") if entry is not None else None
        if contract is None or contract.modified_at.timestamp() > bounds[0]:
            return None
    state = hass.states.get(entity_id)
    currency = hass.config.currency
    unit = state.attributes.get("unit_of_measurement") if state is not None else None
    # Without a registry identity and unchanged registry history since the start
    # of the day, Recorder's entity-id history could refer to a different source.
    # Require currency per kWh, not cents, other currencies or unlabeled numbers.
    if (
        entry is None or entry.disabled or entry.platform in ("energy", "daikin_cycle_ml")
        or entry.modified_at.timestamp() > bounds[0]
        or not currency or quote_currency.unit_currency(unit) != currency
        or state is None
        or not quote_currency.observation_consistent(state.attributes, quote_currency.provider_keys(entry.platform, state.attributes))
    ):
        return None
    return {
        "price": dict(src), "bounds": list(bounds), "currency": currency, "unit": unit,
        "registry_id": entry.id, "platform": entry.platform,
    }


def _quote_timestamp(raw: Any) -> float | None:
    try:
        value = dt.datetime.fromisoformat(raw) if isinstance(raw, str) else raw
        return value.timestamp() if isinstance(value, dt.datetime) and value.utcoffset() is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def _bounded_quote(raw: Mapping[str, Any]) -> tuple[float, float, float] | None:
    start, end = _quote_timestamp(raw.get("start")), _quote_timestamp(raw.get("end"))
    value = _finite(raw.get("value"))
    if start is None or end is None or end - start not in (900, 1800, 3600) or value is None:
        return None
    return (start, end, value)


def _declared_quotes(platform: str, state: str, attributes: Mapping[str, Any]) -> list[tuple[float, float, float]] | None:
    """Only explicit endpoints can prove a past tariff interval.

    None means contradictory denomination, not an ordinary missing quote.
    """
    if not quote_currency.observation_consistent(attributes, quote_currency.provider_keys(platform, attributes)):
        return None
    if platform == "nordpool":
        rows = [
            raw for kind in ("raw_today", "raw_tomorrow")
            if isinstance(period := attributes.get(kind), (list, tuple))
            for raw in period if isinstance(raw, Mapping)
        ]
    else:
        try:
            rows = [{"start": attributes.get("start"), "end": attributes.get("end"), "value": float(state)}]
        except ValueError:
            return []
    return [quote for row in rows if (quote := _bounded_quote(row)) is not None]


def _mean_declared_quotes(quotes: set[tuple[float, float, float]], lo: float, hi: float) -> float | None:
    # Duplicates are benign when the full bound/value triple agrees. An
    # overlapping but different quote is not safe to silently prefer.
    cursor = lo
    amount = 0.0
    for start, end, rate in sorted(quotes):
        if end <= lo or start >= hi:
            continue
        start, end = max(start, lo), min(end, hi)
        if start != cursor:
            return None
        amount += (end - start) * rate
        cursor = end
    return _finite(amount / (hi - lo)) if cursor == hi else None


async def _verified_retry_prices(
    hass: HomeAssistant, src: Mapping[str, Any], scopes: Mapping[str, Mapping[str, Any]],
) -> dict[str, float | None]:
    if not scopes or "recorder" not in hass.config.components:
        return {}
    from homeassistant.components.recorder.history import get_significant_states
    from homeassistant.helpers.recorder import get_instance

    entity_id = src["entity"]
    start = min(s["bounds"][0] for s in scopes.values())
    end = max(s["bounds"][1] for s in scopes.values())
    # All scopes were matched against the current single configured tariff.
    first_scope = next(iter(scopes.values()))
    unit, platform = first_scope["unit"], first_scope["platform"]

    def read() -> dict[str, float | None]:
        # Keep attribute-only events: the unit can change while the number
        # stays the same. Never use the untyped ordinary tariff lookup to retry.
        result = get_significant_states(
            hass, dt.datetime.fromtimestamp(start, dt.UTC) - dt.timedelta(microseconds=1),
            dt.datetime.fromtimestamp(end, dt.UTC), entity_ids=[entity_id],
            include_start_time_state=False, significant_changes_only=False,
        )
        observations: list[tuple[float, list[tuple[float, float, float]] | None]] = []
        for state in result.get(entity_id, []):
            if isinstance(state, dict):
                return {}
            # Recorder's carry-in is a synthetic midnight state which may
            # belong to a prior registry occupant. Use only actual, same-day
            # rows; query just before midnight because Recorder uses > start.
            observed_at = state.last_updated.timestamp()
            quotes = (
                _declared_quotes(platform, state.state, state.attributes)
                if state.attributes.get("unit_of_measurement") == unit else None
            )
            observations.append((observed_at, quotes))
        out: dict[str, float | None] = {}
        for day, scope in scopes.items():
            lo, hi = scope["bounds"]
            samples = [quotes for ts, quotes in observations if lo <= ts < hi]
            if not any(quotes is None for quotes in samples):
                declared = {quote for quotes in samples if quotes is not None for quote in quotes}
                out[day] = control_ledger.tariff(src, _mean_declared_quotes(declared, lo, hi))
        return out

    try:
        # Keep Recorder's lazily decoded attributes on its executor.
        return await get_instance(hass).async_add_executor_job(read)
    except Exception:
        _LOGGER.warning("Unable to read audited tariff history; will retry", exc_info=True)
        return {}

def _apply_avoided_cost(
    res: dict[str, Any], pending: dict[str, Any], prices: Mapping[str, float | None],
) -> None:
    for day, context in sorted(pending.items()):
        saved, rate = _finite(context.get("saved_kwh")), _finite(prices.get(day))
        if saved is not None and rate is not None and (cost := _finite(saved * rate)) is not None:
            res["avoided_cost"] = round(res["avoided_cost"] + cost, 4)
            res["days_avoided_cost"] += 1
            del pending[day]
    if pending:
        res["pending_avoided_cost"] = pending
    else:
        res.pop("pending_avoided_cost", None)


def _record_currency(proof: dict[str, Any], key: str, currency: str | None) -> None:
    """A missing or incompatible contribution can never verify a lifetime total."""
    if key not in proof:
        proof[key] = currency
    elif proof[key] != currency:
        proof[key] = None


def _currency_history(acc: Mapping[str, Any]) -> dict[str, Any]:
    existing = acc.get("monetary_currency")
    proof = dict(existing) if isinstance(existing, Mapping) else {}
    for key in ("heat_cost", "avoided_cost"):
        if acc.get(f"days_{key}"):
            proof.setdefault(key, None)
    return proof


def _reprove(res: dict[str, Any], proof: dict[str, Any], ledger: Mapping[str, Any], currency: str,
             blocks: Mapping[str, Mapping[str, Any]]) -> None:
    """Count a total whose currency was never proven again, from the days the
    price ledger holds in ``currency``; without this one old day blocks it for good.
    shortcut: the ledger keeps 400 days; keep the proven part apart when it must span more."""
    days = {d: r for d, r in ledger.items() if r.get("currency") == currency and d <= res["through"]
            and r.get("expected_hours") in (None, r.get("priced_hours"))}
    for key in [k for k, v in proof.items() if v is None]:
        waiting = res.get(f"pending_{key}") or {}
        if key == "heat_cost":
            vals = [_finite(r.get("cost")) for d, r in days.items() if d not in waiting]
        else:
            vals = [et.day_item(d, blocks.get(d), None, r.get("price_mean"), None)["avoided_cost"]
                    for d, r in days.items() if d not in waiting]
        if known := [v for v in vals if v is not None]:
            res[key], res[f"days_{key}"], proof[key] = round(sum(known), 4), len(known), currency


async def async_update(hass: HomeAssistant, coordinator: Any, *, final: Sequence[str],
                       by_day: Mapping[str, Mapping[str, Mapping[str, Any]]],
                       blocks: Mapping[str, Mapping[str, Any]], tz: dt.tzinfo) -> dict[str, Any]:
    """Add the finalised days after the stored ``through`` day."""
    db = coordinator.db
    configured_zone = hass.config.time_zone
    currency = hass.config.currency
    stored = await db.async_get_model_state(TOTALS_KEY)
    acc = stored if isinstance(stored, dict) and stored.get("v") == et.TOTALS_VERSION else et.empty()
    new = [d for d in final if acc["through"] is None or d > acc["through"]]
    src = control_ledger.price_source(coordinator)
    m = meters(hass, coordinator)
    from .price_cost_tracker import BACKFILL_DAYS, STATE_KEY, _confirmed_fixed_currency, _fixed_evidence  # pylint: disable=import-outside-toplevel
    evidence = _fixed_evidence(coordinator)
    proof = _currency_history(acc)
    # Pending valuation expires by the HA calendar, not by the cadence of
    # newly finalized reports. Only the previous BACKFILL_DAYS are eligible.
    cutoff = (dt.datetime.now(tz).date() - dt.timedelta(days=BACKFILL_DAYS)).isoformat()
    raw_avoided = acc.get("pending_avoided_cost")
    pending_avoided = {
        d: context for d, context in raw_avoided.items()
        if isinstance(d, str) and isinstance(context, Mapping)
        and acc["through"] is not None and d <= acc["through"]
        and d >= cutoff
    } if isinstance(raw_avoided, Mapping) else {}
    retry_avoided: dict[str, Mapping[str, Any]] = {}
    if src is not None and src["kind"] == "entity":
        for d in final:
            if d in pending_avoided and (scope := _avoidance_scope(hass, src, d, tz)) is not None:
                if pending_avoided[d].get("scope") == scope:
                    retry_avoided[d] = scope
    current_scopes: dict[str, Mapping[str, Any]] = {}
    if src is not None and src["kind"] == "entity" and not (src.get("formula") or {}).get("b"):
        current_scopes = {day: scope for day in new
                          if (scope := _avoidance_scope(hass, src, day, tz)) is not None}
    prices = await control_ledger.day_prices(hass, src, new, tz)
    verified = await _verified_retry_prices(hass, src, current_scopes) if src is not None and current_scopes else {}
    audited_prices = await _verified_retry_prices(hass, src, retry_avoided) if src is not None else {}
    green = await _green_for_totals(hass, m, new, final, tz, acc)
    items = [et.day_item(d, blocks.get(d), ((by_day[d].get(pr.ALL) or {}).get("data") or {}).get("el_kwh"),
                         prices[d], green[d]) for d in new]
    ledger = await db.async_get_model_state(STATE_KEY)
    current_source, current_meters = control_ledger.price_source(coordinator), meters(hass, coordinator)
    if (hass.config.time_zone != configured_zone or hass.config.currency != currency
            or current_source != src or _fixed_evidence(coordinator) != evidence or current_meters != m):
        # The cumulative through-day watermark cannot be rolled backwards.
        # Leave it unchanged so the entire new day can be retried under one
        # coherent meter, tariff, denomination and civil-day scope.
        out = {**acc, "price": current_source, "meters": current_meters, "reason": "source_changed"}
        if proof:
            # Keep the display's denomination evidence explicit even when an
            # older accumulator lacked it; do not persist or reprove totals.
            out["monetary_currency"] = proof
        coordinator.energy_totals = out
        return out
    ledger_days: Mapping[str, Any] = (ledger.get("days") or {}) if isinstance(ledger, dict) else {}
    priced: Mapping[str, Any] = {}
    recovered_currency: list[str | None] = []
    if src is not None and src["kind"] != "fixed":
        for it in items:
            d = it["day"]
            saved = _finite(it["savings_kwh"])
            if (
                d >= cutoff and it["avoided_cost"] is None and saved is not None
                and hass.config.time_zone == configured_zone
                and (scope := _avoidance_scope(hass, src, d, tz)) is not None
            ):
                pending_avoided[d] = {"scope": scope, "saved_kwh": saved}
        priced = ledger_days
        for it in items:
            row = priced.get(it["day"]) or {}
            it["heat_cost"] = row.get("cost") if _complete_cost(row) else None
        # The existing cumulative watermark advances even if today's meter
        # read failed. Retry only newly tracked gaps, not old priced totals.
        recent = set(final[-BACKFILL_DAYS:])
        source = {"price": src, "meter": m["heat_pump"]}
        pending = {d: context for d, context in (acc.get("pending_heat_cost") or {}).items() if d in recent}
        for it in items:
            if it["day"] in recent and it["heat_cost"] is None:
                pending[it["day"]] = source
        recovered: list[float] = []
        for d, context in list(pending.items()):
            row = priced.get(d) or {}
            if context == source and _complete_cost(row) and isinstance(cost := row.get("cost"), (int, float)):
                recovered.append(float(cost))
                recovered_currency.append(row.get("currency"))
                del pending[d]
    else:
        pending, recovered = {}, []
    stable = (hass.config.time_zone == configured_zone and hass.config.currency == currency
              and control_ledger.price_source(coordinator) == src and _fixed_evidence(coordinator) == evidence)
    for it in items:
        day = it["day"]
        fixed = (_confirmed_fixed_currency(evidence, currency, _green_day_bounds(day, tz)[0])
                 if stable and src is not None and src["kind"] == "fixed" else None)
        same_quote = (stable and src is not None and day in current_scopes
                      and verified.get(day) is not None and prices[day] == verified[day]
                      and _avoidance_scope(hass, src, day, tz) == current_scopes[day])
        if it["avoided_cost"] is not None:
            _record_currency(proof, "avoided_cost", currency if same_quote else fixed)
        if it["heat_cost"] is not None:
            row_currency = priced.get(day, {}).get("currency")
            _record_currency(proof, "heat_cost", fixed or row_currency)
    res = et.fold(acc, items)
    _merge_green_retries(res, green, new, m, tz, final)
    # The wall clock may have crossed midnight during Recorder work. Do not
    # book (or retain) expired pending days, even if they were eligible at start.
    cutoff = (dt.datetime.now(tz).date() - dt.timedelta(days=BACKFILL_DAYS)).isoformat()
    pending_avoided = {d: context for d, context in pending_avoided.items() if d >= cutoff}
    if src is not None and audited_prices:
        # Source or HA time-zone settings may have changed during awaits.
        current_src = control_ledger.price_source(coordinator)
        audited_prices = {
            d: p for d, p in audited_prices.items()
            if d in pending_avoided and hass.config.time_zone == configured_zone
            and current_src == src and _avoidance_scope(hass, src, d, tz) == retry_avoided[d]
        }
    previous_pending = set(pending_avoided)
    _apply_avoided_cost(res, pending_avoided, audited_prices)
    for day in previous_pending - set(pending_avoided):
        # The original observation and current scope already agree; never
        # infer denomination of an unconfirmed monetary adder.
        retry_currency = retry_avoided[day]["currency"] if not ((src or {}).get("formula") or {}).get("b") else None
        _record_currency(proof, "avoided_cost", retry_currency)
    for row_currency in recovered_currency:
        _record_currency(proof, "heat_cost", row_currency)
    if recovered:
        res["heat_cost"] = round(res["heat_cost"] + sum(recovered), 4)
        res["days_heat_cost"] += len(recovered)
    if pending:
        res["pending_heat_cost"] = pending
    else:
        res.pop("pending_heat_cost", None)
    if proof:
        if hass.config.currency == currency:
            _reprove(res, proof, ledger_days, currency, blocks)
        res["monetary_currency"] = proof
    if res != stored:
        await db.async_set_model_state(TOTALS_KEY, res)
    out = {**res, "price": src, "meters": m}
    coordinator.energy_totals = out
    return out
