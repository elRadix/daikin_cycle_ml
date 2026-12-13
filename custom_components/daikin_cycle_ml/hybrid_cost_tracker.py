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
from collections.abc import Mapping, Sequence
from typing import Any

from homeassistant.core import HomeAssistant

from . import control_ledger as cl
from . import energy_statistics as es
from .engine import boiler_gas as bg
from .engine import day_expect as de
from .engine import hybrid_cost as hc
from .engine import period_reports as pr
from .price_cost_tracker import PERIODS, RECENT_DAYS, _hour_prices, _shift, _start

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


def live(hass: HomeAssistant, coordinator: Any) -> dict[str, Any] | None:
    if not is_hybrid(coordinator):
        return None
    eta, eta_src = eta_of(coordinator)
    fn = getattr(coordinator, "_outdoor_now", None)
    t_out = _num(fn()) if callable(fn) else None
    el_now, gas_now = _now_price(hass, cl.price_source(coordinator)), _now_price(hass, gas_source(hass, coordinator))
    bands = _bands(coordinator)
    out = hc.compare(el_now, gas_now, eta, de.cop_at(bands, t_out))
    paid = _paid(coordinator)
    adv = hc.switch_over(lambda t: de.cop_at(bands, t), el=paid if paid is not None else el_now, gas=gas_now, eta=eta,
                         setting=_setting(coordinator))
    adv["el_from"] = "month_paid" if paid is not None else "now"
    return {**out, "eta": eta, "eta_source": eta_src, "t_out": t_out, "advice": adv}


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
    data = ((by_day.get(day) or {}).get(pr.ALL) or {}).get("data") or {}
    th, el = _num(data.get("th_kwh")), _num(data.get("el_kwh"))
    return th / el if th is not None and el else None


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
    stored = await coordinator.db.async_get_model_state(STATE_KEY)
    st: dict[str, Any] = dict(stored) if isinstance(stored, dict) else {}
    days: dict[str, Any] = dict(st.get("days") or {})
    if st.get("since") is None:
        st["since"] = _shift(final[-1], 1) if final else None
    since = st["since"]
    todo = [d for d in final if since is not None and d >= since and d not in days]
    eta, eta_src = eta_of(coordinator)
    meter = _meter(coordinator)
    if todo:
        lo, hi = _start(todo[0], tz), _start(_shift(todo[-1], 1), tz)
        hp_id = es.meters(hass, coordinator)["heat_pump"]
        hp: dict[float, float] = {}
        if isinstance(hp_id, str):
            hp = (await es._hourly(hass, [hp_id], dt.datetime.fromtimestamp(lo, tz),   # pylint: disable=protected-access
                                   dt.datetime.fromtimestamp(hi, tz))).get(hp_id) or {}
        runs = [r for r in meter.state["runs"] if lo <= float(r["start_ts"]) < hi]
        hours = sorted({h for h in hp if lo <= h < hi} | {float(r["start_ts"]) // H * H for r in runs})
        el = await _hour_prices(hass, src, lo, hours)
        gas = await _hour_prices(hass, gsrc, lo, hours)
        cops = await _cop_hours(coordinator, lo, hi)
        bands, cv = _bands(coordinator), meter.cv()
        for d in todo:
            d_lo, d_hi = _start(d, tz), _start(_shift(d, 1), tz)
            day_cop = _day_cop(by_day, d)

            def run_cop(r: Mapping[str, Any], fallback: float | None = day_cop) -> float | None:
                return de.cop_at(bands, _num(r.get("t_out"))) if bands and r.get("t_out") is not None else fallback

            items = hc.judge_runs([r for r in runs if d_lo <= float(r["start_ts"]) < d_hi],
                                  el_at=lambda ts: el.get(ts // H * H), gas_at=lambda ts: gas.get(ts // H * H),
                                  eta=eta, cop_at=run_cop, cv=cv)
            items += hc.judge_hours({h: (hp[h], cops.get(h, day_cop), el.get(h), gas.get(h))
                                     for h in hp if d_lo <= h < d_hi}, eta=eta)
            days[d] = hc.day_item(d, items, eta=eta, eta_source=eta_src)
        days = dict(sorted(days.items())[-KEEP_DAYS:])
    new = {"v": hc.COST_VERSION, "since": since, "days": days}
    if new != stored:
        await coordinator.db.async_set_model_state(STATE_KEY, new)
    last = final[-1] if final else None
    ssm = pr.season_start_month(getattr(coordinator, "options", None))
    periods: dict[str, Any] = {}
    if last is not None:
        for ptype in PERIODS:
            key = pr.period_key(ptype, last, ssm)
            lo_d, hi_d = pr.period_bounds(ptype, key, ssm)
            periods[ptype] = {"key": key, **hc.aggregate(v for d, v in days.items() if lo_d <= d <= hi_d)}
    out = {"reason": None, "since": since, "gas_price": gsrc, "eta": eta, "eta_source": eta_src,
           "yesterday": days.get(last) if last else None, "periods": periods,
           "days": [days[d] for d in sorted(days)[-RECENT_DAYS:]]}
    coordinator.hybrid_cost = out
    return out


def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    res = getattr(coordinator, "hybrid_cost", None)
    if not isinstance(res, dict):
        return None
    return {k: v for k, v in res.items() if k != "days"} | {"n_days": len(res.get("days") or []),
                                                             "now": getattr(coordinator, "hybrid_cost_now", None)}
