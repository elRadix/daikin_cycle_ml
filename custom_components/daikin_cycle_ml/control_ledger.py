"""#652 phase 1: the control ledger in Home Assistant.

Called by ``savings_tracker.async_refresh`` every 6 h: one row per
controller and finalised day in ``control_savings`` (``engine/
control_savings.py``), its period totals on the ``savings`` sensor
(attribute ``controllers``). Days of the last ``RECOMPUTE_DAYS`` are worked
out again (their actions are still in the control store, which keeps the
last 60 per controller); older days are only written when missing, and
once more after the formula changed (``REVISION``).

Price: the import price of the energy auto-detect (#658): a fixed tariff
as is, a price entity as the time-weighted mean of its recorded states over
the day. Without a price the ledger is in kWh only.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .engine import control_savings as cs
from .engine import day_plan as dp
from .engine import day_expect as de
from .engine import period_reports as pr
from .storage import control_savings_store as store

RECOMPUTE_DAYS = 14
# 2: less heat counts too (#1883); 3: hot water per kWh of heat (#1918); raise it when the formula changes
REVISION, REVISION_KEY = 3, "control_savings_revision"
PERIODS = ("week", "month", "season")


CONF_PRICE_FACTOR = "price_factor"   # #643: import price = factor x the price sensor + adder (Configure -> Energy)
CONF_PRICE_ADDER = "price_adder"


def _opt(coordinator: Any, key: str) -> float | None:
    v = (getattr(coordinator, "options", None) or {}).get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def fixed_number(value: Any) -> float | None:
    """Fixed tariff numbers must be real and finite, including zero and negatives."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        result = float(value)
    except OverflowError:
        return None
    return result if math.isfinite(result) else None


def price_source(coordinator: Any) -> dict[str, Any] | None:
    """The import price: a fixed tariff, or a price entity with the
    tariff formula (#643; only when it is not 1 x price + 0)."""
    line = (((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("import_price") or {})
    if isinstance(line.get("number"), (int, float)):
        number = fixed_number(line["number"])
        return {"kind": "fixed", "number": number} if number is not None else None
    if isinstance(line.get("entity"), str):
        src: dict[str, Any] = {"kind": "entity", "entity": line["entity"]}
        # Belgian Electricity Prices already includes variable network charges,
        # levies and VAT. A previously configured generic surcharge must not
        # be added again when a user explicitly changes their source.
        if line.get("provider_domain") == "be_electricity_prices" and line.get("all_in") is True:
            src["all_in"] = True
            return src
        a, b = _opt(coordinator, CONF_PRICE_FACTOR), _opt(coordinator, CONF_PRICE_ADDER)
        if (a is not None and a != 1.0) or b:
            src["formula"] = {"a": 1.0 if a is None else a, "b": b or 0.0}
        return src
    return None


def tariff(src: Mapping[str, Any] | None, v: float | None) -> float | None:
    """A price sensor's value as the price you pay (the formula of ``src``)."""
    value = fixed_number(v)
    f = (src or {}).get("formula")
    if value is None or not f:
        return value
    if not isinstance(f, Mapping):
        return None
    a, b = fixed_number(f.get("a")), fixed_number(f.get("b"))
    return fixed_number(round(value * a + b, 6)) if a is not None and b is not None else None


mean_over = dp.step_mean           # time-weighted mean of a step series (the engine's)


async def _points(hass: HomeAssistant, entity: str, start: float) -> list[tuple[float, float | None]]:
    if "recorder" not in hass.config.components:
        return []
    from homeassistant.components.recorder import history  # pylint: disable=import-outside-toplevel
    from homeassistant.helpers.recorder import get_instance  # pylint: disable=import-outside-toplevel
    res = await get_instance(hass).async_add_executor_job(
        lambda: history.state_changes_during_period(
            hass, dt_util.utc_from_timestamp(start), None, entity, True, False, None, True))
    out: list[tuple[float, float | None]] = []
    for st in res.get(entity, []):
        try:
            value = float(st.state)
        except ValueError:
            value = math.nan
        # A nonnumeric marker ends the previous tariff instead of extending it.
        out.append((st.last_updated.timestamp(), value if math.isfinite(value) else None))
    return out


def _bounds(day: str, tz: dt.tzinfo) -> tuple[float, float]:
    d = dt.date.fromisoformat(day)
    return (dt.datetime.combine(d, dt.time(), tzinfo=tz).timestamp(),
            dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), tzinfo=tz).timestamp())


async def day_prices(hass: HomeAssistant, src: Mapping[str, Any] | None, days: Sequence[str],
                     tz: dt.tzinfo) -> dict[str, float | None]:
    """The import price of each of ``days`` (sorted): the fixed tariff, or
    the day's mean of the price entity's recorded states."""
    if src and src["kind"] == "fixed":
        return {d: float(src["number"]) for d in days}
    pts = await _points(hass, src["entity"], _bounds(days[0], tz)[0]) if src and days else []
    return {d: tariff(src, mean_over(pts, *_bounds(d, tz), complete=True)) if pts else None for d in days}


def _currency_aggregate(rows: Sequence[Mapping[str, Any]], currency: str) -> dict[str, Any]:
    """KWh includes all judged rows; money only includes proven matching rows."""
    known = [row for row in rows if row.get("currency") == currency and row.get("cost_delta") is not None]
    projected = [row if row in known else {**row, "cost_delta": None} for row in rows]
    return {**cs.aggregate(projected), "currency": currency, "cost_days": len(known),
            "days_unpriced_currency": sum(row.get("cost_delta") is not None for row in rows) - len(known)}


def comparison_functions(rows: Sequence[Mapping[str, Any]], days: set[str],
                         price_days: Mapping[str, Mapping[str, Any]], currency: str) -> dict[str, Any] | None:
    """Compare only function rows on days judged by the whole-system baseline."""
    from .price_cost_tracker import _published_period  # pylint: disable=import-outside-toplevel
    scoped = [r for r in rows if r["day"] in days]
    parts = [_currency_aggregate([r for r in scoped if r["controller"] == name], currency)
             for name in sorted({r["controller"] for r in scoped})]
    known = [p for p in parts if p["kwh_delta"] is not None]
    if not known:
        return None
    price = _published_period([v for d, v in price_days.items() if d in days], currency)["price_paid"]
    functions = {"kwh": round(sum(p["kwh_delta"] for p in known), 2), "price_paid": price, "currency": currency}
    complete = [p for p in known if p["cost_delta"] is not None and p["cost_days"] == p["days_judged"]]
    if complete:
        costs = [p["cost_delta"] if p in complete else p["kwh_delta"] * price if price is not None else None
                 for p in known]
        functions["cost_delta"] = sum(costs) if all(v is not None for v in costs) else None
    return functions


def _series(rows: Sequence[Mapping[str, Any]], since: str) -> dict[str, dict[str, float]]:
    """The saved kWh per day since ``since`` and per month: the Planner's stacked chart (#1889)."""
    judged = [r for r in rows if r["kwh_delta"] is not None]
    months: dict[str, float] = {}
    for r in judged:
        months[r["day"][:7]] = months.get(r["day"][:7], 0.0) + float(r["kwh_delta"])
    return {"daily": {r["day"]: round(float(r["kwh_delta"]), 2) for r in judged if r["day"] >= since},
            "monthly": {k: round(v, 2) for k, v in sorted(months.items())[-12:]}}


async def async_update(hass: HomeAssistant, coordinator: Any, conn: Any, *, final: Sequence[str],
                       by_day: Mapping[str, Mapping[str, Mapping[str, Any]]],
                       blocks: Mapping[str, Mapping[str, Any]], controllers: Mapping[str, Mapping[str, Any]],
                       today: str, now: float, tz: dt.tzinfo, ssm: int) -> dict[str, Any]:
    """Write the ledger rows and return the period totals per controller."""
    if await store.migrate_v37(conn):                        # a database from before #652
        await coordinator.db.async_set_model_state(store.MIGRATION_MARKER, {"completed": True})
    have = await store.days(conn)
    recent = (dt.date.fromisoformat(today) - dt.timedelta(days=RECOMPUTE_DAYS)).isoformat()
    again = bool(controllers) and await coordinator.db.async_get_model_state(REVISION_KEY) != {"revision": REVISION}
    todo = [d for d in final if again or d >= recent or d not in have] if controllers else []
    from . import energy_statistics as es  # pylint: disable=import-outside-toplevel
    from .price_cost_tracker import _confirmed_fixed_currency, _fixed_evidence  # pylint: disable=import-outside-toplevel
    src = price_source(coordinator)
    currency, zone = hass.config.currency, hass.config.time_zone
    evidence = _fixed_evidence(coordinator)
    scopes: dict[str, Mapping[str, Any]] = {}
    if src is not None and src["kind"] == "entity" and not (src.get("formula") or {}).get("b"):
        scopes = {d: scope for d in todo if (scope := es._avoidance_scope(hass, src, d, tz)) is not None}
    prices = await day_prices(hass, src, todo, tz)
    audited = await es._verified_retry_prices(hass, src, scopes) if src is not None and scopes else {}
    prior = {(r["day"], r["controller"]): r
             for r in await store.fetch(conn, todo[0], todo[-1])} if todo else {}
    rows: list[dict[str, Any]] = []
    for day in todo:
        modes = by_day[day]
        price = prices[day]
        stable = (price_source(coordinator) == src and hass.config.currency == currency
                  and hass.config.time_zone == zone and _fixed_evidence(coordinator) == evidence)
        proven = (_confirmed_fixed_currency(evidence, currency, _bounds(day, tz)[0])
                  if stable and src is not None and src["kind"] == "fixed" else None)
        if (stable and src is not None and day in scopes and audited.get(day) is not None
                and audited[day] == price and es._avoidance_scope(hass, src, day, tz) == scopes[day]):
            proven = currency
        for r in cs.day_rows(day, controllers, block=blocks.get(day),
                             heating=(modes.get("heating") or {}).get("data"),
                             t_out=de.t_out_of((modes.get(pr.ALL) or {}).get("data") or {}),
                             price=price, now=now, tz=tz):
            previous = prior.get((day, r["controller"])) or {}
            if previous.get("kwh_delta") is not None and day not in blocks and r["kwh_delta"] is None:
                # Resetting a baseline does not erase previously measured controller history,
                # including days that still fall in the recent recomputation window.
                continue
            if previous and day < recent:
                # An old day keeps its price, and its row when the actions or the comparison are gone (#1885).
                if r["kwh_delta"] is None or r["actions"] < previous["actions"]:
                    continue
                if (paid := previous.get("price")) is not None:
                    rows.append({**r, "confidence": "low", "price": paid, "currency": previous.get("currency"),
                                 "cost_delta": round(r["kwh_delta"] * paid, 3)})
                    continue
            if previous.get("currency") and previous.get("currency") != proven:
                continue
            rows.append({**r, "confidence": "low", "price": price, "currency": proven})
    await store.upsert(conn, rows)
    if again:
        await coordinator.db.async_set_model_state(REVISION_KEY, {"revision": REVISION})
    ledger = await store.fetch(conn, "0000-00-00", today)
    last = final[-1] if final else today
    since = min(pr.period_bounds(t, pr.period_key(t, last, ssm), ssm)[0] for t in ("week", "month"))
    out: dict[str, Any] = {}
    for name in sorted({r["controller"] for r in ledger}):
        mine = [r for r in ledger if r["controller"] == name]
        entry: dict[str, Any] = {"blueprint": mine[-1]["blueprint"], "role": mine[-1]["role"],
                                 "first_day": mine[0]["day"], "last_day": mine[-1]["day"],
                                 **_series(mine, since)}
        for ptype in PERIODS:
            lo, hi = pr.period_bounds(ptype, pr.period_key(ptype, last, ssm), ssm)
            entry[ptype] = _currency_aggregate([r for r in mine if lo <= r["day"] <= hi], hass.config.currency)
        entry["total"] = _currency_aggregate(mine, hass.config.currency)
        out[name] = entry
    from .price_cost_tracker import STATE_KEY as COST_KEY  # pylint: disable=import-outside-toplevel
    paid_days = (await coordinator.db.async_get_model_state(COST_KEY) or {}).get("days") or {}
    judged = {day for day, block in blocks.items() if block.get("reason") is None}
    comparison = {}
    for ptype in PERIODS:
        lo, hi = pr.period_bounds(ptype, pr.period_key(ptype, last, ssm), ssm)
        comparison[ptype] = comparison_functions(ledger, {d for d in judged if lo <= d <= hi}, paid_days, currency)
    comparison["since_freeze"] = comparison_functions(ledger, judged, paid_days, currency)
    result: dict[str, Any] = {"controllers": out, "price": src, "rows_written": len(rows), "comparison": comparison}
    # Separate rolling study. Never add external results to blueprint totals.
    external = getattr(coordinator, "emhass_report", None)
    if isinstance(external, dict):
        result["external"] = {"emhass": {k: v for k, v in external.items() if k not in ("plan", "series", "mapping")}}
    return result
