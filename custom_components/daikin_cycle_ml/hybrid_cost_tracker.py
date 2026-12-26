"""#644 PR 2: heat from the heat pump or the boiler, at what it cost.

Hybrid installs only (``is_hybrid`` and the boiler meter of PR 1).

- Live (``live``, every minute from ``boiler_meter.refresh``): the cost of
  a kWh of heat from each source now, the break-even COP and the cheaper
  source, with the COP the heat pump reaches at today's outdoor temperature
  (the measured bands of ``report_builder.expect_models``).
- Per finished day (``async_update``, from ``savings_tracker`` every 6 h):
  the boiler runs of PR 1 and the heat pump meter's hourly kWh with each
  hour's COP (cop_hourly heating, else the day's COP), judged by
  ``engine/hybrid_cost.py``. Days are kept in the model state
  (``STATE_KEY``) from the first day the tracker ran (``since``), so days
  before the boiler was followed are not judged on heat pump hours only.

Gas price: the option ``gas_price_kwh`` (EUR per kWh of gas, with
transport), else the Energy dashboard's gas price (per meter unit,
converted with the calorific value).
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import control_ledger as cl
from . import energy_statistics as es
from .fixed_tariff import valid_currency
from .engine import boiler_gas as bg
from .engine import day_expect as de
from .engine import hybrid_cost as hc
from .engine import zonneplan
from .engine import period_reports as pr
from .price_cost_tracker import (PERIODS, RECENT_DAYS, _hour_prices, _shift, _start,
                                 _confirmed_fixed_currency, _fixed_evidence, _verified_day_currencies)

STATE_KEY = "hybrid_cost_v1"
KEEP_DAYS = 400
CONF_GAS_PRICE = "gas_price_kwh"
H = 3600.0


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _meter(coordinator: Any) -> Any:
    from .boiler_meter import BoilerMeter  # pylint: disable=import-outside-toplevel
    m = getattr(coordinator, "boiler_meter", None)
    return m if isinstance(m, BoilerMeter) else None


def is_hybrid(coordinator: Any) -> bool:
    return _meter(coordinator) is not None and getattr(getattr(coordinator, "data", None), "is_hybrid", False) is True


def gas_source(hass: HomeAssistant, coordinator: Any) -> dict[str, Any] | None:
    """EUR per kWh of gas: fixed (option or Energy dashboard number) or a
    price entity (per the gas meter's unit)."""
    opt = _num((getattr(coordinator, "options", None) or {}).get(CONF_GAS_PRICE))
    if opt is not None and opt > 0:
        return {"kind": "fixed", "number": opt, "from": "option"}
    line = ((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("gas") or {}
    price = line.get("price") or {}
    m = _meter(coordinator)
    cv = m.cv() if m is not None else bg.CV_DEFAULT
    st = hass.states.get(str(line.get("meter") or line.get("entity") or ""))
    unit = st.attributes.get("unit_of_measurement") if st is not None else None
    if isinstance(price.get("number"), (int, float)):
        v = hc.gas_per_kwh(float(price["number"]), unit, cv)
        return {"kind": "fixed", "number": v, "from": "energy_dashboard"} if v is not None else None
    if isinstance(price.get("entity"), str):
        price_entity = price["entity"]
        per: float | None
        registered = er.async_get(hass).async_get(price_entity)
        if (registered is not None and registered.platform == zonneplan.DOMAIN
                and registered.translation_key == "current_gas_tariff"):
            # Zonneplan quotes EUR/m³ regardless of the selected meter's unit.
            # A configured conversion, actual active provider quote and matching
            # currency are required. No default heating value or stale tariff.
            rate = hass.states.get(price_entity)
            configured_cv = _num((getattr(coordinator, "options", None) or {}).get("gas_calorific_kwh_m3"))
            if rate is None or configured_cv is None or not 8 <= configured_cv <= 14 or hass.config.currency != "EUR":
                return None
            quotes = zonneplan.gas_quotes(rate.attributes)
            if not quotes or not zonneplan.current_matches(quotes, rate.state, dt.datetime.now(dt.UTC).timestamp()):
                return None
            per = configured_cv
        else:
            per = bg.to_kwh(1.0, unit, cv)
        if per:
            return {"kind": "entity", "entity": price["entity"], "formula": {"a": 1.0 / per, "b": 0.0},
                    "from": "energy_dashboard"}
    return None


def eta_of(coordinator: Any) -> tuple[float, str]:
    eta = _num((getattr(coordinator, "boiler_gas", None) or {}).get("eta"))
    return (eta, "measured") if eta is not None else (hc.ETA_DEFAULT, "assumed")


def _bands(coordinator: Any) -> Mapping[str, Any]:
    models = getattr(coordinator, "_expect_models", None)
    cop = models.get("cop") if isinstance(models, Mapping) else None
    return cop if isinstance(cop, Mapping) else {}


def _now_price(hass: HomeAssistant, src: Mapping[str, Any] | None) -> float | None:
    if src is None:
        return None
    if src["kind"] == "fixed":
        return float(src["number"])
    st = hass.states.get(str(src["entity"]))
    return cl.tariff(src, _num(st.state)) if st is not None else None


def _measured_weather(bands: Mapping[str, Any], outdoor: float | None) -> dict[str, dict[str, float]]:
    """Contiguous measured COP bands covering the current outdoor temperature."""
    if outdoor is None or not math.isfinite(outdoor):
        return {}
    points: dict[float, float] = {}
    for key, row in bands.items():
        low = _num(key)
        if low is None or not math.isfinite(low) or not isinstance(row, Mapping):
            continue
        if row.get("src") not in (None, "meter", "hourly"):
            continue
        cop = _num(row.get("cop"))
        if cop is not None and hc.COP_RANGE[0] <= cop <= hc.COP_RANGE[1]:
            points[low] = cop
    groups: list[list[float]] = []
    for low in sorted(points):
        if not groups or low != groups[-1][-1] + de.BAND_K:
            groups.append([])
        groups[-1].append(low)
    for group in groups:
        if group[0] <= outdoor < group[-1] + de.BAND_K:
            return {str(low): {"cop": points[low]} for low in group}
    return {}


def _source_currency(hass: HomeAssistant, coordinator: Any, source: Mapping[str, Any] | None,
                     *, gas: bool = False) -> str | None:
    """Current independent quote denomination; gas's bare fixed number is not proof."""
    currency = hass.config.currency
    if not valid_currency(currency) or source is None:
        return None
    if source.get("kind") == "fixed":
        return None if gas else _confirmed_fixed_currency(_fixed_evidence(coordinator), currency, dt.datetime.now(dt.UTC).timestamp())
    if (source.get("formula") or {}).get("b"):
        return None
    entity_id = source.get("entity")
    if not isinstance(entity_id, str):
        return None
    entity = er.async_get(hass).async_get(entity_id)
    state = hass.states.get(entity_id)
    if entity is None or entity.disabled or entity.platform in ("energy", "daikin_cycle_ml") or state is None:
        return None
    rate = _num(state.state)
    if rate is None or not math.isfinite(rate):
        return None
    unit = state.attributes.get("unit_of_measurement")
    # Keep the first evidence scope deliberately to actual per-kWh rates.
    # A converted volumetric gas quote needs independent verification of its
    # originally declared denomination and meter unit, not an assumed kWh.
    if gas and (source.get("formula") or {}).get("a", 1) != 1:
        return None
    if unit == f"{currency}/kWh" or (currency == "EUR" and unit == "€/kWh"):
        return currency
    return None


def _currency_period(rows: Sequence[Mapping[str, Any]], currency: str) -> dict[str, Any]:
    """The money/choice comparison is restricted to matched denominations."""
    usable = [row for row in rows if row.get("reason") is None]
    known = [row for row in usable if row.get("currency") == currency and valid_currency(currency)]
    result = hc.aggregate(known)
    if not known:
        result = {"days": 0}
    return {**result, "currency": currency, "days_unpriced_currency": len(usable) - len(known)}


def published(coordinator: Any) -> dict[str, Any]:
    """Public view only: never change the raw hybrid input to native decisions."""
    raw = getattr(coordinator, "hybrid_cost", None) or {}
    currency = getattr(getattr(getattr(coordinator, "hass", None), "config", None), "currency", None)
    live = getattr(coordinator, "hybrid_cost_now", None) or {}
    now = None
    if valid_currency(currency) and live.get("currency") == currency:
        now = dict(live)
        if (now.get("advice") or {}).get("currency") != currency:
            now["advice"] = None
    periods = {}
    for key, period in (raw.get("periods") or {}).items():
        evidence = (raw.get("published_periods") or {}).get(key) or {}
        if valid_currency(currency) and evidence.get("currency") == currency:
            periods[key] = evidence
        else:
            periods[key] = {"days": 0, "days_unpriced_currency": period.get("days", 0)}
    return {"now": now, "periods": periods, "reason": raw.get("reason"),
            "eta_source": raw.get("eta_source"), "currency": currency,
            "currency_unverified": bool(live and not now),
            "days": [row for row in raw.get("days", []) if valid_currency(currency) and row.get("currency") == currency]}


def live(hass: HomeAssistant, coordinator: Any) -> dict[str, Any] | None:
    if not is_hybrid(coordinator):
        return None
    eta, eta_src = eta_of(coordinator)
    fn = getattr(coordinator, "_outdoor_now", None)
    t_out = _num(fn()) if callable(fn) else None
    src, gsrc = cl.price_source(coordinator), gas_source(hass, coordinator)
    el_now, gas_now = _now_price(hass, src), _now_price(hass, gsrc)
    currency = _source_currency(hass, coordinator, src)
    if currency != _source_currency(hass, coordinator, gsrc, gas=True):
        currency = None
    bands = _measured_weather(_bands(coordinator), t_out)
    out = hc.compare(el_now, gas_now, eta, de.cop_at(bands, t_out))
    centres = [float(k) + de.BAND_K / 2 for k in bands]
    support = (min(centres), max(centres)) if len(centres) > 1 else None
    if support is not None and (t_out is None or not support[0] <= t_out <= support[1]):
        support = None

    def covered_cop(t: float) -> float | None:
        return de.cop_at(bands, t) if support is not None and support[0] <= t <= support[1] else None

    paid = _paid(coordinator)
    adv = hc.switch_over(covered_cop, el=paid if paid is not None else el_now, gas=gas_now, eta=eta,
                         setting=_setting(coordinator))
    if (adv["always"] is not None and support is not None
            and (support[0] > hc.T_SCAN[0] or support[1] < hc.T_SCAN[1])):
        # A local advantage is not evidence that either source always wins.
        adv.update(always=None, action=None, reason="insufficient_weather_coverage")
    adv["support_c"] = list(support) if support is not None else None
    adv["el_from"] = "month_paid" if paid is not None else "now"
    month = (((getattr(coordinator, "price_cost", None) or {}).get("periods") or {}).get("month") or {})
    adv["currency"] = currency if paid is None or month.get("currency") == currency else None
    return {**out, "eta": eta, "eta_source": eta_src, "t_out": t_out, "advice": adv, "currency": currency}


def _paid(coordinator: Any) -> float | None:
    """#644 PR 3: what the heat pump paid per kWh this month (#643 PR 2)."""
    month = (((getattr(coordinator, "price_cost", None) or {}).get("periods") or {}).get("month") or {})
    return _num(month.get("price_paid"))


def _setting(coordinator: Any) -> float | None:
    """The unit's bivalent switch-over temperature (field setting C-03,
    read through a P1/P2 bridge)."""
    fields = getattr(coordinator, "_p1p2_fields", None)
    c03 = fields.get("C-03") if isinstance(fields, Mapping) else None
    return _num(c03.get("value")) if isinstance(c03, Mapping) else None


async def _cop_hours(coordinator: Any, lo: float, hi: float) -> dict[float, float]:
    rows = await coordinator.db.async_query_cop_hourly(since_ts=lo, until_ts=hi - 1, mode="heating")
    return {float(r["ts_hour"]) * H: float(r["cop_mean"]) for r in rows if r.get("cop_mean") is not None}


def _day_cop(by_day: Mapping[str, Mapping[str, Mapping[str, Any]]], day: str) -> float | None:
    report = (by_day.get(day) or {}).get(pr.ALL) or {}
    if set(report.get("checks") or ()) & pr.ENERGY_CHECKS:
        return None
    data = report.get("data") or {}
    if "cop" in data:
        cop = _num(data["cop"])
    else:
        # Legacy reports did not store a separate COP. Do not apply this
        # fallback to a modern report that explicitly withheld its COP.
        th, el = _num(data.get("th_kwh")), _num(data.get("el_kwh"))
        cop = th / el if th is not None and el and el > 0 else None
    return cop if cop is not None and hc.COP_RANGE[0] <= cop <= hc.COP_RANGE[1] else None


def _empty(coordinator: Any, reason: str) -> dict[str, Any]:
    out: dict[str, Any] = {"reason": reason}
    coordinator.hybrid_cost = out
    return out


async def async_update(hass: HomeAssistant, coordinator: Any, *, final: Sequence[str],
                       by_day: Mapping[str, Mapping[str, Mapping[str, Any]]], tz: dt.tzinfo) -> dict[str, Any]:
    if not is_hybrid(coordinator):
        return _empty(coordinator, "not_hybrid")
    src, gsrc = cl.price_source(coordinator), gas_source(hass, coordinator)
    if src is None or gsrc is None:
        return _empty(coordinator, "no_price" if src is None else "no_gas_price")
    currency, zone, evidence = hass.config.currency, hass.config.time_zone, _fixed_evidence(coordinator)
    stored = await coordinator.db.async_get_model_state(STATE_KEY)
    st: dict[str, Any] = dict(stored) if isinstance(stored, dict) else {}
    days: dict[str, Any] = dict(st.get("days") or {})
    if st.get("since") is None:
        st["since"] = _shift(final[-1], 1) if final else None
    since = st["since"]
    eta, eta_src = eta_of(coordinator)
    meter = _meter(coordinator)
    closed_counts: dict[str, int] = dict(st.get("closed_boiler_runs") or {})
    runs_by_day: dict[str, list[Mapping[str, Any]]] = {}
    for run in meter.state["runs"]:
        day = dt.datetime.fromtimestamp(float(run["start_ts"]), tz).date().isoformat()
        runs_by_day.setdefault(day, []).append(run)

    def needs_update(day: str) -> bool:
        if day not in days:
            return True
        # Older cached rows only tracked judged runs; do one repair when
        # more closed evidence becomes available. Do not recalculate when
        # the boiler meter's bounded raw history has merely pruned runs.
        baseline = closed_counts.get(day, (days[day].get("boiler") or {}).get("n", 0))
        return len(runs_by_day.get(day, ())) > (_num(baseline) or 0)

    todo = [d for d in final if since is not None and d >= since and needs_update(d)]
    if todo:
        lo, hi = _start(todo[0], tz), _start(_shift(todo[-1], 1), tz)
        hp_id = es.meters(hass, coordinator)["heat_pump"]
        hp: dict[float, float] = {}
        if isinstance(hp_id, str):
            hp = (await es._hourly(hass, [hp_id], dt.datetime.fromtimestamp(lo, tz),   # pylint: disable=protected-access
                                   dt.datetime.fromtimestamp(hi, tz))).get(hp_id) or {}
        runs = [r for d in todo for r in runs_by_day.get(d, ())]
        hours = sorted({h for h in hp if lo <= h < hi} | {float(r["start_ts"]) // H * H for r in runs})
        el = await _hour_prices(hass, src, lo, hours)
        gas = await _hour_prices(hass, gsrc, lo, hours)
        el_proof = await _verified_day_currencies(hass, src, todo, tz, el) if src["kind"] == "entity" else {}
        gas_proof = (await _verified_day_currencies(hass, gsrc, todo, tz, gas)
                     if gsrc["kind"] == "entity" and (gsrc.get("formula") or {}).get("a", 1) == 1 else {})
        cops = await _cop_hours(coordinator, lo, hi)
        bands, cv = _bands(coordinator), meter.cv()
        for d in todo:
            d_lo, d_hi = _start(d, tz), _start(_shift(d, 1), tz)
            day_cop = _day_cop(by_day, d)

            def run_cop(r: Mapping[str, Any], fallback: float | None = day_cop) -> float | None:
                return de.cop_at(bands, _num(r.get("t_out"))) if bands and r.get("t_out") is not None else fallback

            day_runs = runs_by_day.get(d, [])
            items = hc.judge_runs(day_runs,
                                  el_at=lambda ts: el.get(ts // H * H), gas_at=lambda ts: gas.get(ts // H * H),
                                  eta=eta, cop_at=run_cop, cv=cv)
            items += hc.judge_hours({h: (hp[h], cops.get(h, day_cop), el.get(h), gas.get(h))
                                     for h in hp if d_lo <= h < d_hi}, eta=eta)
            row = hc.day_item(d, items, eta=eta, eta_source=eta_src)
            el_currency = (_confirmed_fixed_currency(evidence, currency, d_lo)
                           if src["kind"] == "fixed" else el_proof.get(d))
            if (el_currency == gas_proof.get(d) == currency and valid_currency(currency)
                    and hass.config.currency == currency and hass.config.time_zone == zone
                    and cl.price_source(coordinator) == src and gas_source(hass, coordinator) == gsrc
                    and _fixed_evidence(coordinator) == evidence):
                row["currency"] = currency
            previous = days.get(d, {})
            if previous.get("currency") and previous.get("currency") != row.get("currency"):
                continue
            days[d] = row
            closed_counts[d] = len(day_runs)
        days = dict(sorted(days.items())[-KEEP_DAYS:])
    new = {"v": hc.COST_VERSION, "since": since, "days": days,
           "closed_boiler_runs": {d: n for d, n in closed_counts.items() if d in days}}
    if new != stored:
        await coordinator.db.async_set_model_state(STATE_KEY, new)
    last = final[-1] if final else None
    ssm = pr.season_start_month(getattr(coordinator, "options", None))
    periods: dict[str, Any] = {}
    published_periods: dict[str, Any] = {}
    if last is not None:
        for ptype in PERIODS:
            key = pr.period_key(ptype, last, ssm)
            lo_d, hi_d = pr.period_bounds(ptype, key, ssm)
            selected = [v for d, v in days.items() if lo_d <= d <= hi_d]
            periods[ptype] = {"key": key, **hc.aggregate(selected)}
            published_periods[ptype] = {"key": key, **_currency_period(selected, hass.config.currency)}
    out = {"reason": None, "since": since, "gas_price": gsrc, "eta": eta, "eta_source": eta_src,
           "yesterday": days.get(last) if last else None, "periods": periods, "published_periods": published_periods,
           "days": [days[d] for d in sorted(days)[-RECENT_DAYS:]]}
    coordinator.hybrid_cost = out
    return out


def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    res = getattr(coordinator, "hybrid_cost", None)
    if not isinstance(res, dict):
        return None
    return {k: v for k, v in res.items() if k != "days"} | {"n_days": len(res.get("days") or []),
                                                             "now": getattr(coordinator, "hybrid_cost_now", None)}
