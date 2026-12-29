"""#643 PR 2: the heat pump's electricity cost per hour, in Home Assistant.

Called from ``savings_tracker.async_refresh`` (every 6 h) for the
finalised days: the heat pump meter's hourly kWh (recorder statistics,
the same meter as #646 §9) times the hour's import price as you pay it
(``control_ledger.price_source`` + ``tariff``; a price entity as the
hour's time-weighted mean of its recorded states), worked out by
``engine/price_cost.py``. Days are kept in the model state
(``STATE_KEY``); the ``heat_cost_total`` sensor carries yesterday and the
week / month / year (attribute ``tariff``).

``exclude``: days on which a blueprint moved the heat pump to cheaper
hours (#643 PR 4) are left out of the usual shape, so it stays the shape
without shifting.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from homeassistant.core import HomeAssistant

from . import control_ledger as cl
from . import energy_statistics as es
from .engine import day_plan as dp
from .engine import period_reports as pr
from .engine import price_cost as pc

STATE_KEY = "price_cost_v1"
KEEP_DAYS = 400
BACKFILL_DAYS = 60
RECENT_DAYS = 14
MONTHS = 12          # month rows for the bars on the savings page
MIDNIGHT_S = 60.0
PERIODS = ("week", "month", "year")
H = 3600.0


def _start(day: str, tz: dt.tzinfo) -> float:
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(), tzinfo=tz).timestamp()


def _local_hours(hp: Mapping[float, float], day: str, tz: dt.tzinfo) -> dict[int, float]:
    lo, hi = _start(day, tz), _start((dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat(), tz)
    if lo % H or hi % H:
        return {}
    out: dict[int, float] = {}
    covered = 0
    for h, v in hp.items():
        if lo <= h and h + H <= hi:
            if not math.isfinite(v) or v < 0:
                return {}
            lh = dt.datetime.fromtimestamp(h, tz).hour
            out[lh] = out.get(lh, 0.0) + v
            covered += 1
    return out if covered == round((hi - lo) / H) else {}


async def _hour_prices(hass: HomeAssistant, src: Mapping[str, Any], start: float,
                       hours: Sequence[float]) -> dict[float, float | None]:
    if src["kind"] == "fixed":
        return {h: float(src["number"]) for h in hours}
    pts = await cl._points(hass, str(src["entity"]), start)          # pylint: disable=protected-access
    return {h: cl.tariff(src, dp.step_mean(pts, h, h + H, complete=True)) if pts else None for h in hours}


def _shift(day: str, n: int) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


def shifted_days(coordinator: Any, tz: dt.tzinfo) -> set[str]:
    """#643 PR 4: the local days on which the Cheap hours pre-heat blueprint
    wrote (hold / step): left out of the usual hourly shape."""
    from .control import tracker_of  # pylint: disable=import-outside-toplevel
    t = tracker_of(coordinator)
    ctrls = (t.state.get("controllers") or {}) if t is not None else {}
    return {dt.datetime.fromtimestamp(float(a["ts"]), tz).date().isoformat()
            for c in ctrls.values() if c.get("role") == "price_shift"
            for a in c.get("actions") or [] if a.get("kind") in ("hold", "step") and a.get("ts")}


def _fixed_evidence(coordinator: Any, direction: str = "import") -> dict[str, Any]:
    line = (((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get(f"{direction}_price") or {})
    evidence = line.get("price_evidence")
    return dict(evidence) if isinstance(evidence, Mapping) else {}


def _confirmed_fixed_currency(evidence: Mapping[str, Any], currency: str, lo: float) -> str | None:
    confirmed = evidence.get("confirmed_ts")
    if (evidence.get("status") == "confirmed" and evidence.get("currency") == currency
            and evidence.get("unit") == f"{currency}/kWh"
            and isinstance(confirmed, (int, float)) and not isinstance(confirmed, bool)
            and math.isfinite(confirmed) and confirmed <= lo):
        return currency
    return None


def _published_day(row: Mapping[str, Any], currency: str) -> dict[str, Any]:
    """Do not retrofit HA's present currency onto an old numeric ledger row."""
    out = dict(row)
    if row.get("currency") != currency:
        for key in ("cost", "price_paid", "price_mean", "eur_per_kwh_heat", "normal_cost", "saved"):
            out.pop(key, None)
        out["currency_status"] = "unverified" if not row.get("currency") else "currency_mismatch"
    return out


def _published_period(items: Sequence[Mapping[str, Any]], currency: str) -> dict[str, Any]:
    known = [row for row in items if row.get("currency") == currency and row.get("cost") is not None]
    result = pc.aggregate(known)
    missing = sum(row.get("cost") is not None and row.get("currency") != currency for row in items)
    return {**result, "cost": result["cost"] if known else None, "currency": currency,
            "days_unpriced_currency": missing}

def _declared_unit_hours(rows: Sequence[tuple[float, float | None]], src: Mapping[str, Any],
                         priced: Mapping[float, float | None], lo: float, hi: float) -> bool:
    """A price sensor without quote intervals: its own recorded states, all in
    the declared unit, must carry the day. The first one may be written a few
    seconds after midnight; the price before that hour ends is not compared."""
    if not rows or rows[0][0] - lo > MIDNIGHT_S:
        return False
    pts = [(lo, rows[0][1]), *rows[1:]]
    hours = [(h, p) for h, p in priced.items() if lo <= h < hi and p is not None]
    for h, p in hours:
        quoted = cl.tariff(src, dp.step_mean(pts, h, h + H, complete=True))
        if quoted is None or (h != lo and not math.isclose(quoted, p, abs_tol=1e-8)):
            return False
    return bool(hours)


def state_price(state: Any) -> float | None:
    try:
        value = float(state.state)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


async def _verified_day_currencies(
    hass: HomeAssistant, src: Mapping[str, Any], days: Sequence[str], tz: dt.tzinfo,
    priced: Mapping[float, float | None],
) -> dict[str, str]:
    """Accept an exact declared quote history, never today's unit alone."""
    if "recorder" not in hass.config.components or (src.get("formula") or {}).get("b"):
        return {}
    scopes = {d: scope for d in days if (scope := es._avoidance_scope(hass, src, d, tz)) is not None}
    if not scopes:
        return {}
    from homeassistant.components.recorder.history import get_significant_states
    from homeassistant.helpers.recorder import get_instance

    entity = src["entity"]
    start = min(s["bounds"][0] for s in scopes.values())
    end = max(s["bounds"][1] for s in scopes.values())

    def read() -> dict[str, str]:
        observed = get_significant_states(
            hass, dt.datetime.fromtimestamp(start, dt.UTC) - dt.timedelta(microseconds=1),
            dt.datetime.fromtimestamp(end, dt.UTC), entity_ids=[entity],
            include_start_time_state=False, significant_changes_only=False,
        ).get(entity, [])
        out: dict[str, str] = {}
        for day, scope in scopes.items():
            lo, hi = scope["bounds"]
            samples = [state for state in observed
                       if not isinstance(state, dict) and lo <= state.last_updated.timestamp() < hi]
            if not samples or any(isinstance(state, dict) for state in observed):
                continue
            typed = [state for state in samples if state.state not in ("unavailable", "unknown")]
            if any(state.attributes.get("unit_of_measurement") != scope["unit"] for state in typed):
                continue
            observations = [es._declared_quotes(scope["platform"], state.state, state.attributes) for state in typed]
            if any(quotes is None for quotes in observations):
                continue
            quotes = {quote for observation in observations if observation is not None for quote in observation}
            if not quotes:
                rows = sorted((state.last_updated.timestamp(), state_price(state)) for state in samples)
                if _declared_unit_hours(rows, src, priced, lo, hi):
                    out[day] = scope["currency"]
                continue
            if len(typed) != len(samples):
                continue
            hours = [(h, p) for h, p in priced.items() if lo <= h < hi and p is not None]
            matches = []
            for h, p in hours:
                quoted = cl.tariff(src, es._mean_declared_quotes(quotes, h, h + H))
                matches.append(quoted is not None and h + H <= hi and math.isclose(quoted, p, abs_tol=1e-8))
            if matches and all(matches):
                out[day] = scope["currency"]
        return out

    try:
        verified = await get_instance(hass).async_add_executor_job(read)
    except Exception:
        return {}
    return {d: currency for d, currency in verified.items()
            if es._avoidance_scope(hass, src, d, tz) == scopes[d]}


async def async_update(hass: HomeAssistant, coordinator: Any, *, final: Sequence[str],
                       by_day: Mapping[str, Mapping[str, Mapping[str, Any]]], tz: dt.tzinfo,
                       exclude: Collection[str] = ()) -> dict[str, Any]:
    src = cl.price_source(coordinator)
    currency = hass.config.currency
    evidence = _fixed_evidence(coordinator)
    zone = hass.config.time_zone
    meter = es.meters(hass, coordinator)["heat_pump"]
    if src is None or not isinstance(meter, str):
        out: dict[str, Any] = {"reason": "no_price" if src is None else "no_meter"}
        coordinator.price_cost = out
        return out
    stored = await coordinator.db.async_get_model_state(STATE_KEY)
    days: dict[str, Any] = dict(stored.get("days") or {}) if isinstance(stored, dict) else {}
    todo = [d for d in final[-BACKFILL_DAYS:]
            if d not in days or days[d].get("reason") in ("no_data", "partial")]
    # Priced days whose currency was not proven: try once more while the
    # recorder still holds their prices. Only the currency can be added.
    unproven = {d for d in final[-RECENT_DAYS:] if src["kind"] == "entity" and d in days and d not in todo
                and days[d].get("cost") is not None and not days[d].get("currency")}
    todo = sorted(unproven.union(todo))
    if todo:
        first = _shift(todo[0], -pc.PROFILE_DAYS)
        start = dt.datetime.fromtimestamp(_start(first, tz), tz)
        end = dt.datetime.fromtimestamp(_start(_shift(todo[-1], 1), tz), tz)
        hp = (await es._hourly(hass, [meter], start, end)).get(meter) or {}   # pylint: disable=protected-access
        hours = sorted(h for h in hp if h >= _start(todo[0], tz))
        prices = await _hour_prices(hass, src, _start(todo[0], tz), hours)
        verified = await _verified_day_currencies(hass, src, todo, tz, prices) if src["kind"] == "entity" else {}
        if (cl.price_source(coordinator) != src or _fixed_evidence(coordinator) != evidence
                or es.meters(hass, coordinator)["heat_pump"] != meter or hass.config.currency != currency
                or hass.config.time_zone != zone):
            # This calculation belongs to the old selection. Never make its
            # untyped values a completed day that would block later retries.
            out = {"reason": "source_changed"}
            coordinator.price_cost = out
            return out
        for d in todo:
            lo, hi = _start(d, tz), _start(_shift(d, 1), tz)
            before = [_shift(d, -k) for k in range(pc.PROFILE_DAYS, 0, -1)]
            usual = pc.profile(_local_hours(hp, b, tz) for b in before if b not in exclude)
            rows = {h: (dt.datetime.fromtimestamp(h, tz).hour, hp.get(h), prices.get(h)) for h in hours if lo <= h and h + H <= hi}
            heat = (((by_day.get(d) or {}).get(pr.ALL) or {}).get("data") or {}).get("th_kwh")
            item = pc.day_item(d, rows, heat_kwh=heat, usual=usual, fixed=src["kind"] == "fixed",
                               expected_hours=math.ceil((hi - lo) / H))
            known = (_confirmed_fixed_currency(evidence, currency, lo) if src["kind"] == "fixed"
                     else verified.get(d))
            if (known == currency and cl.price_source(coordinator) == src
                    and _fixed_evidence(coordinator) == evidence and hass.config.currency == currency
                    and hass.config.time_zone == zone and item.get("cost") is not None):
                item["currency"] = known
            prior = days.get(d, {})
            if d in unproven:
                if item.get("currency") and math.isclose(item["cost"], prior["cost"], abs_tol=0.005):
                    days[d] = {**prior, "currency": item["currency"]}
                continue
            # Never replace an already denominated partial period with an
            # unverified or differently denominated recalculation.
            if prior.get("currency") and prior.get("currency") != item.get("currency"):
                continue
            if item["priced_hours"] >= prior.get("priced_hours", 0):
                days[d] = item
        days = dict(sorted(days.items())[-KEEP_DAYS:])
        await coordinator.db.async_set_model_state(STATE_KEY, {"v": pc.COST_VERSION, "days": days})
    last = final[-1] if final else None
    ssm = pr.season_start_month(getattr(coordinator, "options", None))
    periods: dict[str, Any] = {}
    if last is not None:
        for ptype in PERIODS:
            key = pr.period_key(ptype, last, ssm)
            lo_d, hi_d = pr.period_bounds(ptype, key, ssm)
            # The electricity of every finished day: a day without a proven cost still used it.
            used = [float(kwh) for d in final if lo_d <= d <= hi_d
                    and (kwh := (((by_day.get(d) or {}).get(pr.ALL) or {}).get("data") or {}).get("el_kwh")) is not None]
            periods[ptype] = {"key": key, **_published_period([v for d, v in days.items() if lo_d <= d <= hi_d], hass.config.currency),
                              "kwh_all": round(sum(used), 2), "days_all": len(used)}
    months = {key: _published_period([v for d, v in days.items() if d[:7] == key], hass.config.currency)
              for key in sorted({d[:7] for d in days})[-MONTHS:]}
    out = {"reason": None, "price": src, "currency": hass.config.currency, "currency_status": "confirmed",
           "yesterday": _published_day(days[last], hass.config.currency) if last in days else None, "periods": periods,
           "days": [_published_day(days[d], hass.config.currency) for d in sorted(days)[-RECENT_DAYS:]],
           "months": [{"key": key, "cost": row.get("cost"), "kwh": row.get("kwh")} for key, row in months.items()]}
    coordinator.price_cost = out
    return out


def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    res = getattr(coordinator, "price_cost", None)
    if not isinstance(res, dict):
        return None
    return {k: v for k, v in res.items() if k not in ("days", "months")} | {"n_days": len(res.get("days") or [])}
