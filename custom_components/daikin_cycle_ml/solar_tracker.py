"""#641 PR 2: the heat pump's green share on every day and period.

Reads the recorder's hourly statistics of the meters the energy setup
found (#658): the heat pump meter, solar, grid import / export and the
battery's charge / discharge meters, and runs ``engine/solar_share.py``
over them. Two entry points:

- ``day_blocks``: the ``solar`` block of finalised days for ``daily_stats``
  (called by the savings refresh every 6 h; days without a block are
  backfilled from the recorder's long-term statistics, which Home
  Assistant keeps for good);
- ``async_refresh``: today so far plus week / month / season / year from
  the stored blocks, for the ``solar`` sensor (every hour).

Without a solar meter or a heat pump meter nothing is written and the
sensor says why (``reason``).
"""
from __future__ import annotations

import datetime as dt
import math
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from . import control_ledger, energy_statistics, price_cost_tracker
from .engine import period_reports as pr
from .engine import solar_share as ss
from .storage import report_builder as rb
from .storage import reports as rp

CONF_SOLAR_SHARE = "solar_share"          # Configure -> Energy: proportional | hp_first
EVERY = timedelta(hours=1)
WARMUP_DAYS = 2                           # hours before the first day fill the battery store
RECENT_DAYS = 31
HOUR_S = 3600
PERIODS = ("week", "month", "season", "year")


def mode_of(coordinator: Any) -> str:
    m = (getattr(coordinator, "options", None) or {}).get(CONF_SOLAR_SHARE)
    return m if m in ss.MODES else ss.MODES[0]


def meters(hass: HomeAssistant, coordinator: Any) -> dict[str, Any]:
    """The statistic ids per series (``solar_share.SERIES``)."""
    m = energy_statistics.meters(hass, coordinator)
    lines = ((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {})
    grid, batt = lines.get("grid") or {}, lines.get("battery") or {}

    def ids(v: Any) -> list[str]:
        return [e for e in v or [] if isinstance(e, str)]
    return {"hp": [m["heat_pump"]] if isinstance(m["heat_pump"], str) else [], "solar": m["solar"],
            "import": ids(grid.get("imports")), "export": m["export"],
            "b_in": ids(batt.get("ins")), "b_out": ids(batt.get("outs"))}


def charge_source_receipt(hass: HomeAssistant, m: Mapping[str, Sequence[str]],
                          battery: Mapping[str, Any]) -> tuple[Any, ...]:
    """Private complete-load identity including registered source bindings.

    Statistic-only sources still have their explicit statistic id. If an HA
    entity alias gets rebound to a different registry entry, the receipt must
    change even if the public name and current numerical state are identical.
    """
    ids = {e for members in m.values() for e in members}
    ids.update(e for e in [battery.get("soc"), *(u.get("soc") for u in battery.get("units") or [])]
               if isinstance(e, str))
    registry = er.async_get(hass)
    identity = tuple((e, reg.id, reg.device_id, reg.config_entry_id, bool(reg.disabled_by))
                     if (reg := registry.async_get(e)) is not None else (e, None, None, None, False)
                     for e in sorted(ids))
    return m, battery, identity


def reason(m: Mapping[str, Sequence[str]]) -> str | None:
    return "no_solar" if not m["solar"] else "no_heat_pump_meter" if not m["hp"] else None


def _start(day: str, tz: dt.tzinfo) -> float:
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(), tzinfo=tz).timestamp()


def _next(day: str) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()


async def _stats(hass: HomeAssistant, m: Mapping[str, Sequence[str]], start: float,
                 end: float) -> dict[str, dict[float, float]]:
    every = list(dict.fromkeys(i for ids in m.values() for i in ids))
    return await energy_statistics._hourly(hass, every, dt_util.utc_from_timestamp(start),  # pylint: disable=protected-access
                                           dt_util.utc_from_timestamp(end))


def _merge_series(m: Mapping[str, Sequence[str]], stats: Mapping[str, Mapping[float, float]]) -> dict[str, dict[float, float]]:
    return {k: energy_statistics._sum([stats.get(i, {}) for i in dict.fromkeys(ids)])  # pylint: disable=protected-access
            for k, ids in m.items()}


async def _series(hass: HomeAssistant, m: Mapping[str, Sequence[str]], start: float,
                  end: float, *, complete_bank: bool = False, complete_load: bool = False) -> dict[str, dict[float, float]]:
    stats = await _stats(hass, m, start, end)
    series = _merge_series(m, stats)
    # Forecast bias learns a total generation series, not whichever inverter
    # happened to report. Recorder resets may also cancel out a valid member's
    # output when summed before validation.
    solar = set(m.get("solar", ()))
    if solar:
        observed = set.intersection(*({h for h, v in stats.get(meter, {}).items()
                                      if math.isfinite(v) and v >= 0} for meter in solar))
        series["solar"] = {h: v for h, v in series["solar"].items() if h in observed}
    if complete_bank:
        # A missing member is unknown, not zero charging/discharging. Keep
        # only hours with independent valid observations from every bank
        # meter. Other series (especially measured PV) remain independent.
        meters = set(m["b_in"]) | set(m["b_out"])
        hours = set.intersection(*(
            {h for h, v in stats.get(meter, {}).items() if math.isfinite(v) and v >= 0}
            for meter in meters
        )) if meters else set()
        for key in ("b_in", "b_out"):
            series[key] = {h: v for h, v in series[key].items() if h in hours}
    if complete_load:
        series["complete_load"] = _complete_base_load(m, stats, series, end)
    return series


def _complete_base_load(m: Mapping[str, Sequence[str]], stats: Mapping[str, Mapping[float, float]],
                        series: Mapping[str, Mapping[float, float]], end: float) -> dict[float, float]:
    """Household without HP from independently complete AC-side meter hours."""
    keys = ss.SERIES
    if not all(m.get(k) for k in keys):
        return {}
    members = [meter for k in keys for meter in m[k]]
    if len(set(members)) != len(members):
        return {}
    hours = set.intersection(*({h for h, v in stats.get(meter, {}).items()
                               if math.isfinite(v) and v >= 0 and h + HOUR_S <= end} for meter in members))
    result = {}
    for h in hours:
        load = series["import"][h] + series["solar"][h] + series["b_out"][h] - series["export"][h] - series["b_in"][h] - series["hp"][h]
        if load >= 0:
            result[h] = load
    return result


def _sources(m: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    return {k: sorted(set(ids)) for k, ids in m.items()}


def _export_source(coordinator: Any) -> dict[str, Any] | None:
    line = (((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("export_price") or {})
    return ({"kind": "fixed", "number": float(line["number"])} if isinstance(line.get("number"), (int, float))
            else {"kind": "entity", "entity": line["entity"]} if isinstance(line.get("entity"), str) else None)


async def _prices(hass: HomeAssistant, coordinator: Any, days: Sequence[str],
                  tz: dt.tzinfo) -> tuple[dict[str, float | None], dict[str, float | None]]:
    imp = await control_ledger.day_prices(hass, control_ledger.price_source(coordinator), days, tz)
    exp = await control_ledger.day_prices(hass, _export_source(coordinator), days, tz)
    return imp, exp


async def _recorded_currency_days(hass: HomeAssistant, src: Mapping[str, Any], days: Sequence[str],
                                  tz: dt.tzinfo) -> set[str]:
    """Days on which every recorded price, the one carried into the day included, had the currency's unit."""
    scopes = {d: scope for d in days
              if (scope := energy_statistics._avoidance_scope(hass, src, d, tz)) is not None}  # pylint: disable=protected-access
    if not scopes or (src.get("formula") or {}).get("b") or "recorder" not in hass.config.components:
        return set()
    from homeassistant.components.recorder.history import get_significant_states  # pylint: disable=import-outside-toplevel
    from homeassistant.helpers.recorder import get_instance  # pylint: disable=import-outside-toplevel
    lo = min(s["bounds"][0] for s in scopes.values())
    hi = max(s["bounds"][1] for s in scopes.values())

    def read() -> set[str]:
        rows = [(s.last_updated.timestamp(), s) for s in get_significant_states(
            hass, dt_util.utc_from_timestamp(lo), dt_util.utc_from_timestamp(hi), entity_ids=[src["entity"]],
            include_start_time_state=True, significant_changes_only=False).get(src["entity"], [])
            if not isinstance(s, dict)]
        out = set()
        for day, scope in scopes.items():
            a, b = scope["bounds"]
            seen = [s for ts, s in rows if ts <= a][-1:] + [s for ts, s in rows if a < ts < b]
            typed = [s for s in seen if s.state not in ("unavailable", "unknown")]
            if typed and all(s.attributes.get("unit_of_measurement") == scope["unit"]
                             and energy_statistics._declared_quotes(  # pylint: disable=protected-access
                                 scope["platform"], s.state, s.attributes) is not None for s in typed):
                out.add(day)
        return out
    try:
        verified = await get_instance(hass).async_add_executor_job(read)
    except Exception:
        return set()
    return {d for d in verified if energy_statistics._avoidance_scope(hass, src, d, tz) == scopes[d]}


async def _currencies(hass: HomeAssistant, coordinator: Any, days: Sequence[str],
                      tz: dt.tzinfo) -> dict[str, str]:
    """The currency of each day whose import and export prices are both proven."""
    currency, zone = hass.config.currency, hass.config.time_zone
    sources = {"import": control_ledger.price_source(coordinator), "export": _export_source(coordinator)}
    confirmations = {direction: price_cost_tracker._fixed_evidence(coordinator, direction)
                     for direction, source in sources.items() if source is not None and source["kind"] == "fixed"}
    if sources["import"] is None:
        return {}
    proven = set(days)
    for direction, src in sources.items():
        if src is None or not proven:
            continue                                   # no export price: the value has none in it
        if src["kind"] == "fixed":
            evidence = confirmations[direction]
            fixed = price_cost_tracker._confirmed_fixed_currency  # pylint: disable=protected-access
            proven = {d for d in proven if fixed(evidence, currency, _start(d, tz))}
        else:
            proven = await _recorded_currency_days(hass, src, sorted(proven), tz)
    same = sources == {"import": control_ledger.price_source(coordinator), "export": _export_source(coordinator)}
    same = same and all(price_cost_tracker._fixed_evidence(coordinator, direction) == evidence
                        for direction, evidence in confirmations.items())
    return dict.fromkeys(proven, currency) if same and (hass.config.currency, hass.config.time_zone) == (currency, zone) else {}


def _valuation_signature(hass: HomeAssistant, coordinator: Any) -> tuple[Any, ...]:
    """The exact source and denomination that an asynchronous valuation belongs to."""
    sources = (control_ledger.price_source(coordinator), _export_source(coordinator))
    registry = er.async_get(hass)
    entries = tuple(registry.async_get(src["entity"]) if src and src["kind"] == "entity" else None
                    for src in sources)
    confirmations = tuple(price_cost_tracker._fixed_evidence(coordinator, direction)
                          for direction in ("import", "export"))
    return sources, entries, confirmations, hass.config.currency, hass.config.time_zone


async def blocks_for(hass: HomeAssistant, coordinator: Any, days: Sequence[str], tz: dt.tzinfo,
                     *, end: float | None = None) -> dict[str, dict[str, Any] | None]:
    """Compute each day from complete Recorder hours only; a gap is unknown."""
    m = meters(hass, coordinator)
    if not days or reason(m):
        return {d: None for d in days}
    mode = mode_of(coordinator)
    signature = _valuation_signature(hass, coordinator)
    first = (dt.date.fromisoformat(days[0]) - dt.timedelta(days=WARMUP_DAYS)).isoformat()
    lo = _start(first, tz)
    hi = end - end % HOUR_S if end is not None else _start(_next(days[-1]), tz)
    stats = await _stats(hass, m, lo, hi)
    series = _merge_series(m, stats)
    coverage = set.intersection(*({h for h, v in stats.get(i, {}).items() if math.isfinite(v) and v >= 0}
                                  for ids in m.values() for i in ids))
    seen = {dt.datetime.fromtimestamp(h, tz).date().isoformat()
            for h in {ts for values in series.values() for ts in values} if lo <= h < hi}
    # Warm up the battery using complete measured intervals, not a row with
    # zero fabricated for an unavailable configured meter.
    hours = sorted(h for h in coverage if lo <= h < hi)
    rows, _ = ss.allocate(hours, series, mode=mode)
    # A missing preceding battery interval makes later discharged stock
    # unqualified, even when the reported day itself has all meter rows.
    uncertain_days = set()
    gap = False
    previous = None
    for h in hours:
        gap = gap or (previous is not None and h != previous + HOUR_S)
        if gap and series["b_out"].get(h, 0.0) > 0:
            uncertain_days.add(dt.datetime.fromtimestamp(h, tz).date().isoformat())
        previous = h
    imp, exp = await _prices(hass, coordinator, days, tz)
    out: dict[str, dict[str, Any] | None] = {}
    for d in days:
        a, b = _start(d, tz), min(_start(_next(d), tz), hi)
        if b <= a or d not in seen:
            out[d] = None
        elif d in uncertain_days or a % HOUR_S or b % HOUR_S or not coverage.issuperset(range(int(a), int(b), HOUR_S)):
            # An hourly UTC bucket cannot establish a full fractional local day.
            out[d] = ss.unknown()
        else:
            out[d] = ss.day_block((r for r in rows if a <= r["ts"] < b), mode=mode,
                                 has_import=bool(m["import"]), import_price=imp[d], export_price=exp[d])
    valued = [d for d in days if (out[d] or {}).get("value") is not None]
    for d, currency in (await _currencies(hass, coordinator, valued, tz) if valued else {}).items():
        out[d] = {**(out[d] or {}), **ss.priced_in(currency)}
    if (m != meters(hass, coordinator) or mode != mode_of(coordinator)
            or signature != _valuation_signature(hass, coordinator)):
        return dict.fromkeys(days)
    return out


async def _ledger_currencies(hass: HomeAssistant, coordinator: Any, days: Sequence[str]) -> dict[str, str]:
    """Days whose import price the cost ledger proved. The export price must come from the same
    provider entry, which has one currency (#1877)."""
    signature = _valuation_signature(hass, coordinator)
    _, entries, _, currency, _ = signature
    providers = {e.config_entry_id if e is not None else None for e in entries}
    if (not days or None in providers or len(providers) != 1
            or any(e is not None and e.disabled for e in entries)):
        return {}
    stored = await coordinator.db.async_get_model_state(price_cost_tracker.STATE_KEY)
    if signature != _valuation_signature(hass, coordinator):
        return {}
    ledger = (stored.get("days") or {}) if isinstance(stored, dict) else {}
    return {d: currency for d in days if currency and (ledger.get(d) or {}).get("currency") == currency}


async def _prove_values(hass: HomeAssistant, coordinator: Any, old: Mapping[str, Any],
                        tz: dt.tzinfo) -> dict[str, dict[str, Any]]:
    """Add the currency to recent stored values the recorder or the cost ledger can prove; the value itself never changes."""
    todo = [d for d in sorted(old)[-RECENT_DAYS:] if old[d].get("value") and not old[d].get("currency")]
    if not todo:
        return {}
    signature = _valuation_signature(hass, coordinator)
    proven = await _currencies(hass, coordinator, todo, tz)
    imp, exp = await _prices(hass, coordinator, todo, tz) if proven else ({}, {})
    ledger = await _ledger_currencies(hass, coordinator, [d for d in todo if d not in proven])
    if signature != _valuation_signature(hass, coordinator):
        return {}
    same = {d: currency for d, currency in proven.items()
            if (value := ss.value_of(old[d]["green_kwh"], old[d]["direct_kwh"], imp[d], exp[d])) is not None
            and math.isclose(value, old[d]["value"], abs_tol=0.011)}
    return {d: {**old[d], **ss.priced_in(currency)} for d, currency in {**same, **ledger}.items()}


async def day_blocks(hass: HomeAssistant, coordinator: Any, *, final: Sequence[str],
                     by_day: Mapping[str, Mapping[str, Mapping[str, Any]]], tz: dt.tzinfo) -> dict[str, Any]:
    """Retry unknown days and replace legacy estimates with verified blocks."""
    m = meters(hass, coordinator) if final else None
    if m is None or reason(m):
        return {}
    mode, sources = mode_of(coordinator), _sources(m)
    old = {d: ((by_day[d].get(pr.ALL) or {}).get("data") or {}).get("solar") for d in final}
    todo = [d for d, blk in old.items() if not isinstance(blk, dict)
            or not ss.complete(blk) or blk.get("mode") != mode or blk.get("sources") != sources]
    proven = await _prove_values(hass, coordinator, {d: b for d, b in old.items() if d not in todo}, tz)
    if not todo:
        return proven
    res = await blocks_for(hass, coordinator, todo, tz)
    # A legacy, unverifiable day must not fall through to its old false zero.
    # An unchanged pending marker retries without rewriting the report.
    updates = {d: {**(b or ss.unknown()), "mode": mode, "sources": sources}
               for d, b in res.items() if b is not None or old[d] is not None}
    return proven | {d: blk for d, blk in updates.items() if old[d] != blk}

def _has_boost(coordinator: Any) -> bool:
    """A Solar boost blueprint reports to the control tracker."""
    from .control import tracker_of  # pylint: disable=import-outside-toplevel
    tracker = tracker_of(coordinator)
    ctrls = (tracker.state.get("controllers") or {}) if tracker is not None else {}
    return any(c.get("role") == "solar_boost" for c in ctrls.values())


def _cap_kwh(coordinator: Any) -> float | None:
    """Electric kWh the house stores at 1 K (the solar plan's store / COP)."""
    plan = getattr(coordinator, "solar_plan", None) or {}
    vals = [v for v in (plan.get("store_kwh_k"), plan.get("cop"))
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0]
    return float(vals[0]) / float(vals[1]) if len(vals) == 2 else None


def _missed_30d(stored: Mapping[str, Mapping[str, Any]], today: dt.date, cap_kwh: float | None) -> dict[str, Any] | None:
    """#1921: the exported solar the heat pump could have used in the last 30 days."""
    first = (today - dt.timedelta(days=30)).isoformat()
    days = [b for d, b in stored.items() if first <= d < today.isoformat() and ss.complete(b)]
    return {"days": len(days), "solar_kwh": round(sum((ss.missed(b, cap_kwh=cap_kwh) or {}).get("could_kwh", 0.0) for b in days), 1)
            } if days else None


async def async_refresh(hass: HomeAssistant, coordinator: Any, *, now: float | None = None) -> dict[str, Any]:
    """Today so far and the periods for the ``solar`` sensor."""
    now = time.time() if now is None else now
    tz = dt_util.get_default_time_zone()
    today = dt.datetime.fromtimestamp(now, tz).date()
    m = meters(hass, coordinator)
    why = reason(m)
    ssm = pr.season_start_month(getattr(coordinator, "options", None))
    out: dict[str, Any] = {"state": None, "reason": why, "mode": mode_of(coordinator),
                           "meters": m, "ts": round(now)}
    if why is None:
        t = today.isoformat()
        y = (today - dt.timedelta(days=1)).isoformat()
        pending = [(today - dt.timedelta(days=i)).isoformat() for i in reversed(range(rb.FINALISE_AFTER_DAYS + 1))]
        live = await blocks_for(hass, coordinator, pending, tz, end=now)
        coordinator.solar_pending = {"ts": now, "days": live}    # for the reports: these days are not stored yet
        blk = live[t]
        first = min(pr.period_bounds(p, pr.period_key(p, t, ssm), ssm)[0] for p in ("season", "year"))
        rows = await rp.fetch_days(coordinator.db._require(), first, t, pr.ALL)  # pylint: disable=protected-access
        sources = _sources(m)
        stored = {r["day"]: b if b.get("sources") == sources and b.get("mode") == out["mode"] else ss.unknown()
                  for r in rows if isinstance(b := (r.get("data") or {}).get("solar"), dict)}
        for day, live_block in live.items():
            if live_block is not None and (day not in stored or not ss.complete(stored[day])):
                stored[day] = live_block
        out["today"] = blk
        recorded = {r["day"] for r in rows} | stored.keys()
        for p in PERIODS:
            a, b = pr.period_bounds(p, pr.period_key(p, t, ssm), ssm)
            out[p] = ss.aggregate(({**v, "day": d} for d, v in stored.items() if a <= d <= b),
                                  expected_days=sum(a <= d <= b for d in recorded))
        out["days"] = [{"day": d, **{k: v.get(k) for k in ("green_kwh", "hp_kwh", "green_pct", "value",
                                                              "currency", "currency_status")}}
                       for d, v in sorted(stored.items())[-RECENT_DAYS:]]
        out["state"] = out["month"].get("green_pct") if ss.complete(out["month"] or {}) else None
        if not _has_boost(coordinator):        # #641 PR 5: advice without the blueprint
            yb = stored.get(y) or live[y]
            out["missed"] = ss.missed({**yb, "day": y} if yb else None, cap_kwh=_cap_kwh(coordinator))
        out["missed_30d"] = _missed_30d(stored, today, _cap_kwh(coordinator))
        out["reason"] = (None if any(ss.complete(b) for b in stored.values())
                         else "incomplete" if stored else "no_days")
    coordinator.solar = out
    return out


async def async_setup_solar(hass: HomeAssistant, coordinator: Any) -> Callable[[], None]:
    from . import solar_planner  # pylint: disable=import-outside-toplevel

    async def _tick(_now: Any = None) -> None:
        await async_refresh(hass, coordinator)
        await solar_planner.async_refresh(hass, coordinator)        # #641 PR 3
        coordinator.async_update_listeners()
    await _tick()
    return async_track_time_interval(hass, _tick, EVERY, cancel_on_shutdown=True)


async def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    res = getattr(coordinator, "solar", None)
    if not isinstance(res, dict):
        return None
    return {k: v for k, v in res.items() if k != "days"} | {"n_days": len(res.get("days") or [])}
