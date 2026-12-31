"""#652 phase 4: today's timeline for the Planner card (and the plan sensor).

Gathers what Home Assistant and our database know about the day (prices,
solar forecast, measured and forecast outdoor temperature, compressor
runs, tank samples, the hot-water schedule, the house model) and hands it
to ``engine.day_plan``. Runs every ``EVERY``; the result is
``coordinator.day_plan``. Reads only: nothing is switched.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import timedelta
from typing import Any

import aiosqlite

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from . import (
    defrost_learning_view,
    dhw_reserve,
    emhass_energy,
    onecta_heating,
    plan_input_watch,
    plan_tariff_evidence,
    planner_coast_tracker,
    pv_forecast_cache,
    steady_room_evidence,
    tariff_preview,
)
from .const import (
    ATTR_BUH_STEP1,
    ATTR_BUH_STEP2,
    ATTR_DEFROST_OPERATION,
    CONF_PLAN_COAST_K,
    CONF_PLAN_PREHEAT_K,
    CONF_WEATHER_ENTITY,
    MODE_COOLING,
    MODE_DHW,
    tolerant_on,
)
from .control_ledger import _points, fixed_number, price_source, tariff
from .engine import be_electricity_prices, zonneplan
from .engine import day_expect as de
from .engine import day_plan as dp
from .engine import dhw_comfort as dc
from .engine import dhw_schedule as dsch
from .engine import energy_detect as ed
from .engine import heat_model as hm
from .engine import price_shift as ps
from .engine import weather_forecast as wf
from .engine.trim_arrival_shadow import Snapshot as TrimArrivalSnapshot
from .storage import dhw_samples as ds

_LOGGER = logging.getLogger(__name__)
EVERY = timedelta(minutes=15)
SUPPLY_DAYS = 14
MIN_SUPPLY_HOURS = 12
DEFAULT_SUPPLY_C = 35.0
DEFAULT_HP_KW = 3.0
# #643: the capacity tariff is a hard limit. Option "capacity_limit_kw", else the month's peak
# so far from a P1 monthly-peak entity (never raise it); the Belgian tariff bills at least 2.5 kW.
CONF_CAPACITY_LIMIT_KW = "capacity_limit_kw"
CAPACITY_FLOOR_KW = 2.5
BASE_LOAD_KW = 0.5          # the rest of the house while the heat pump runs
FLAT_LIST_S = 23 * 3600.0   # a whole day, also when summer time starts
MIN_HP_KW = 0.5
MONTH_PEAK_KEYS = ed.MONTH_PEAK_KEYS


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def _be_import(hass: HomeAssistant, entity: str, now: float) -> list[be_electricity_prices.Quote]:
    """Only the chosen contract's live, all-in retail quote can seed a plan."""
    reg = er.async_get(hass).async_get(entity)
    state = hass.states.get(entity)
    if (hass.config.currency != "EUR" or plan_tariff_evidence.be_role(reg) != "import_price"
            or state is None):
        return []
    quotes = be_electricity_prices.import_quotes(state.attributes)
    return quotes if be_electricity_prices.current_matches(quotes, state.state, now) else []


def _quote_steps(quotes: list[be_electricity_prices.Quote]) -> dict[float, float | None]:
    """A missing interval ends coverage immediately (including the last slot)."""
    steps: dict[float, float | None] = {}
    for start, end, rate in quotes:
        steps[start] = rate
        steps[end] = None
    return steps


async def prices(hass: HomeAssistant, coordinator: Any, start: float) -> tuple[list[tuple[float, float | None]], str | None]:
    """The import price as a step series from ``start`` on, and its kind."""
    src = price_source(coordinator)
    if src is None:
        return [], None
    if src["kind"] == "fixed":
        return [(start, float(src["number"]))], "fixed"
    ent = str(src["entity"])
    past = await _points(hass, ent, start)
    if price_source(coordinator) != src:
        return [], None
    st = hass.states.get(ent)
    reg = er.async_get(hass).async_get(ent)
    if reg is not None and reg.disabled:
        return [], None
    if reg is not None and reg.platform == be_electricity_prices.DOMAIN:
        now = time.time()
        quotes = _be_import(hass, ent, now)
        if not quotes:
            # Even a numeric stale scalar cannot be used for future planning.
            return [], "dynamic"
        cutoff = min(quotes[0][0], now)
        # Recorder observations are display-only and never extend the provider
        # horizon. No generic price adder or factor on an all-in contract.
        paid = {t: value for t, value in past if t < cutoff}
        paid[cutoff] = None
        paid.update(_quote_steps(quotes))
        return sorted(paid.items()), "dynamic" if len({v for _, _, v in quotes}) > 1 else "entity"
    ahead = (ed.price_intervals(reg.platform, dict(st.attributes))
             if reg is not None and st is not None and st.state not in ("unavailable", "unknown") else [])
    if reg is not None and reg.platform == zonneplan.DOMAIN and st is not None:
        modern = zonneplan.modern_quotes(st.attributes)
        # A modern current quote must agree with the explicit inclusive interval.
        # Export/EPEX, malformed units and stale current values cannot seed a plan.
        if modern is not None and not zonneplan.current_matches(modern, st.state, time.time()):
            ahead = []
    # A known spot provider remains dynamic on a flat day. A generic
    # fixed-contract sensor can advertise a flat list, without implying
    # the quote expires after its last advertised interval.
    dynamic = (reg is not None and reg.platform in ed.PRICE_PLATFORMS) or len({v for _, _, v in ahead}) > 1
    # Unknown Recorder states end a quote until the next known reading.
    paid = {t: tariff(src, v) for t, v in past}
    if ahead and not dynamic:
        cutoff = ahead[0][0]
        paid = {t: value for t, value in paid.items() if t < cutoff}
        paid.update((t, tariff(src, v)) for t, _, v in ahead)
    elif not dynamic:
        now = time.time()
        current = _num(st.state) if st is not None else None
        if current is not None and math.isfinite(current):
            paid[now] = tariff(src, current)
        else:
            # Recorder points describe past observations, not a quote after the live
            # source fails. Keep history up to the start of the unavailable state.
            cutoff = min(now, st.last_changed.timestamp()) if st is not None else now
            paid = {t: value for t, value in paid.items() if t < cutoff}
            paid[cutoff] = None
    else:
        cutoff = min(ahead[0][0], time.time()) if ahead else time.time()
        paid = {t: value for t, value in paid.items() if t < cutoff}
        paid[cutoff] = None
        for start_at, end_at, value in ahead:
            paid[start_at] = tariff(src, value)
            paid[end_at] = None
    return sorted(paid.items()), "dynamic" if dynamic else "entity"


def published_prices(hass: HomeAssistant, coordinator: Any) -> list[tuple[float, float | None]]:
    """What the price sensor itself lists, and nothing past its last row: the
    known hours of a contract whose price does not change either."""
    src = price_source(coordinator)
    if src is None or src["kind"] != "entity":
        return []
    ent = str(src["entity"])
    st, reg = hass.states.get(ent), er.async_get(hass).async_get(ent)
    if st is None or reg is None or reg.disabled or st.state in ("unavailable", "unknown"):
        return []
    if reg.platform == be_electricity_prices.DOMAIN:
        return sorted(_quote_steps(_be_import(hass, ent, time.time())).items())
    steps: dict[float, float | None] = {}
    for start, end, value in ed.price_intervals(reg.platform, dict(st.attributes)):
        steps[start] = tariff(src, value)
        steps[end] = None
    return sorted(steps.items())


def flat_price(steps: Sequence[tuple[float, float | None]], live: float | None, now: float) -> bool:
    """#1839: a price sensor that lists at least a whole day at one rate, the rate of now, is a fixed price.

    A sensor without a list, or with a gap in it, says nothing about the hours ahead."""
    if live is None or len(steps) < 2 or steps[-1][1] is not None:
        return False
    return (steps[0][0] <= now < steps[-1][0] and steps[-1][0] - steps[0][0] >= FLAT_LIST_S
            and all(v is not None and abs(v - live) < 1e-6 for _, v in steps[:-1]))


def _live_entity_price(hass: HomeAssistant, coordinator: Any, kind: str | None) -> float | None:
    """Display the current generic quote, separately from any forecast."""
    if kind != "entity":
        return None
    src = price_source(coordinator)
    if src is None or src["kind"] != "entity":
        return None
    entity = str(src["entity"])
    state = hass.states.get(entity)
    reg = er.async_get(hass).async_get(entity)
    if reg is not None and reg.disabled:
        return None
    if reg is not None and reg.platform == be_electricity_prices.DOMAIN:
        now = time.time()
        return next((v for a, b, v in _be_import(hass, entity, now) if a <= now < b), None)
    quote = _num(state.state) if state is not None else None
    if quote is None or not math.isfinite(quote):
        return None
    rate = tariff(src, quote)
    return rate if rate is not None and math.isfinite(rate) else None


def _estimated_zonneplan_export(hass: HomeAssistant, entity: Any) -> bool:
    """The provider's return compensation is a derived estimate, not a quoted tariff."""
    reg = er.async_get(hass).async_get(entity) if isinstance(entity, str) else None
    return bool(reg is not None and reg.platform == zonneplan.DOMAIN and
                zonneplan.ROLE_KEYS.get(str(reg.translation_key)) in ("export_estimate", "market_only"))


def _be_export_flat(hass: HomeAssistant, coordinator: Any, entity: str, now: float) -> float | None:
    """The current model accepts a scalar export opportunity cost, not a series.

    Only treat the paired injection contract as scalar if it independently
    confirms the same rate across the full rolling plan. A varying or missing
    injection curve is unknown, never today's rate repeated into the future.
    """
    src = price_source(coordinator)
    if src is None or src.get("kind") != "entity":
        return None
    import_entity = str(src["entity"])
    registry = er.async_get(hass)
    imp, exp = registry.async_get(import_entity), registry.async_get(entity)
    if (imp is None or exp is None or plan_tariff_evidence.be_role(exp) != "export_price"
            or imp.config_entry_id != exp.config_entry_id or imp.device_id != exp.device_id
            or not _be_import(hass, import_entity, now)):
        return None
    state = hass.states.get(entity)
    if state is None:
        return None
    quotes = be_electricity_prices.export_quotes(state.attributes)
    if not be_electricity_prices.current_matches(quotes, state.state, now):
        return None
    cursor = now
    rate = next(v for a, b, v in quotes if a <= now < b)
    for a, b, v in quotes:
        if b <= cursor:
            continue
        if a > cursor or v != rate:
            return None
        cursor = b
        if cursor >= now + 24 * dp.H:
            return rate
    return None


def export_price(hass: HomeAssistant, coordinator: Any, *, now: float | None = None) -> float | None:
    """The feed-in price: the Energy dashboard's number, or a sensor's state
    now (an entity there, or set in Configure -> Energy)."""
    line = (((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("export_price") or {})
    if isinstance(line.get("number"), (int, float)):
        return fixed_number(line["number"])
    entity = line.get("entity")
    if not entity:
        return None
    st = hass.states.get(str(entity))
    # Zonneplan derives estimated VAT-exclusive compensation per quarter;
    # neither that estimate nor EPEX is a fixed future export rate.
    if _estimated_zonneplan_export(hass, entity):
        return None
    reg = er.async_get(hass).async_get(entity)
    if reg is not None and reg.disabled:
        return None
    if reg is not None and reg.platform == be_electricity_prices.DOMAIN:
        return _be_export_flat(hass, coordinator, entity, time.time() if now is None else now)
    rate = _num(st.state) if st is not None else None
    return rate if rate is not None and math.isfinite(rate) else None


def _solar_sources(coordinator: Any) -> tuple[dict[str, Any], list[str]]:
    line = (((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("solar") or {})
    ids = list(dict.fromkeys(str(e) for e in line.get("forecast_entries") or []))
    return line, ids


async def solar(hass: HomeAssistant, coordinator: Any) -> dict[float, float]:
    line, ids = _solar_sources(coordinator)
    return await pv_forecast_cache.async_live_hourly(hass, ids, line) if ids else {}


async def solar_grids(hass: HomeAssistant, coordinator: Any,
                      hours: Sequence[float]) -> tuple[dict[float, float], dict[float, float]]:
    line, ids = _solar_sources(coordinator)
    return await pv_forecast_cache.async_live_grids(hass, ids, line, local_hours=hours)


async def _hourly_rows(conn: Any, start: float) -> list[tuple[float, str, float | None, float | None]]:
    async with conn.execute("SELECT ts_hour, mode, outdoor_mean, lwt_mean FROM cop_hourly WHERE ts_hour >= ? "
                            "ORDER BY ts_hour", (int(start // 3600),)) as cur:
        return [(float(h) * 3600.0, str(m), _num(o), _num(lw)) for h, m, o, lw in await cur.fetchall()]


async def _runs(conn: Any, start: float, end: float, now: float,
                open_cycle: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """The day's runs; a run is stored when it ends, so the one going on now
    comes from the detector."""
    async with conn.execute("SELECT start_ts, end_ts, mode, defrost_used, buh_used FROM cycles "
                            "WHERE start_ts < ? AND (end_ts IS NULL OR end_ts > ?) ORDER BY start_ts",
                            (end, start)) as cur:
        rows = await cur.fetchall()
    out = [{"start": float(s), "end": float(e) if e is not None else max(float(s), min(now, end)), "mode": m or "unknown",
            "defrost": bool(d), "buh": bool(b)} for s, e, m, d, b in rows]
    if open_cycle and open_cycle["start_ts"] < min(now, end) and not any(s == open_cycle["start_ts"] or e is None
                                                                         for s, e, *_ in rows):
        out.append({"start": open_cycle["start_ts"], "end": min(now, end), "mode": open_cycle["mode"],
                    "defrost": False, "buh": False})
    return out


def supply_fit(rows: list[tuple[float, str, float | None, float | None]]) -> Callable[[float], float]:
    """Leaving water temperature against outdoor from the heating hours
    (least squares); a flat ``DEFAULT_SUPPLY_C`` with too few hours."""
    pts = [(o, lw) for _h, m, o, lw in rows if m == "heating" and o is not None and lw is not None]
    if len(pts) < MIN_SUPPLY_HOURS:
        return lambda o: DEFAULT_SUPPLY_C
    mo = sum(p[0] for p in pts) / len(pts)
    ml = sum(p[1] for p in pts) / len(pts)
    den = sum((p[0] - mo) ** 2 for p in pts)
    b = min(0.0, sum((p[0] - mo) * (p[1] - ml) for p in pts) / den) if den > 0 else 0.0
    lo, hi = min(p[1] for p in pts), max(p[1] for p in pts)
    return lambda o: min(max(ml + b * (o - mo), lo), hi)


def band_k(opts: Mapping[str, Any]) -> tuple[float, float]:
    """#672: how far the house plan may let the room cool below the target
    (``plan_coast_k``) and preheat above it (``plan_preheat_k``)."""
    lo, hi = _num(opts.get(CONF_PLAN_COAST_K)), _num(opts.get(CONF_PLAN_PREHEAT_K))
    return (dp.BAND_LO_K if lo is None else min(max(lo, 0.0), 2.0),
            dp.BAND_HI_K if hi is None else min(max(hi, 0.0), 3.0))


def _room(hass: HomeAssistant, coordinator: Any) -> tuple[float | None, float | None]:
    from .coordinator import resolve_room_setpoint  # pylint: disable=import-outside-toplevel
    ent = getattr(coordinator, "indoor_temp_entity", None)
    st = hass.states.get(ent) if ent else None
    target, _src = resolve_room_setpoint(hass, getattr(coordinator, "options", None) or {}, None)
    return (_num(st.state) if st is not None else None), target


def capacity(hass: HomeAssistant, coordinator: Any) -> dict[str, Any] | None:
    """#643: the quarter-hour demand the plan may not exceed (kW) and where it comes from."""
    opt = _num((getattr(coordinator, "options", None) or {}).get(CONF_CAPACITY_LIMIT_KW))
    if opt is not None and math.isfinite(opt) and opt > 0:
        return {"limit_kw": opt, "source": "option"}
    line = (((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("p1_peak") or {})
    eid = str(line.get("entity") or "")
    reg = er.async_get(hass).async_get(eid)
    if reg is not None and reg.disabled:
        return None
    renamed_peak = (reg is not None and reg.translation_key in MONTH_PEAK_KEYS
                    and reg.translation_key in ed.PEAK_KEYS.get(reg.platform, ()))
    peak = renamed_peak or eid.split(".")[-1].endswith(MONTH_PEAK_KEYS)
    st = hass.states.get(eid) if peak else None
    v = _num(st.state) if st is not None else None
    if st is None or v is None or not math.isfinite(v) or v < 0:
        return None
    unit = st.attributes.get("unit_of_measurement") or "W"
    if unit not in ("W", "kW"):
        return None
    kw = v / 1000.0 if unit == "W" else v
    return {"limit_kw": max(kw, CAPACITY_FLOOR_KW), "source": "month_peak", "entity": eid}


def house_cop(coordinator: Any) -> Callable[[float], float] | None:
    """#643: the measured space-heating COP by outdoor temperature (the forecast's bands)."""
    bands = (getattr(coordinator, "_expect_models", None) or {}).get("cop") or {}
    if not bands:
        return None
    return lambda o: float(de.cop_at(bands, o) or 0.0)


def _reheat_top(coordinator: Any, use: Mapping[str, Any]) -> float | None:
    """Where a planned reheat stops: the tank setpoint. The highest reading
    of the week (a disinfection, a boost) only without one."""
    tank = getattr(coordinator, "dhw_tank", None)
    setpoint = _num(tank.setpoint()[0]) if tank is not None else None
    return setpoint if setpoint is not None else _num(use.get("hp_max_tank_c"))


def _best_time(sch: Mapping[str, Any]) -> dict[float, dict[str, Any]]:
    """#1581: the start the best-time comparison chose for a reheat, so every tab gives the same advice."""
    found = (sch.get("move_plan") or {}).get("compare")
    if not isinstance(found, Mapping):
        return {}
    at = {r["ts"]: r for r in found["starts"]}
    usual = at[found["usual_ts"]]
    best = usual if sch["move_plan"].get("wait") == "tank_low" else at[found["best_ts"]]
    cost = None if usual["cost"] is None or best["cost"] is None else round(usual["cost"] - best["cost"], 3)
    if found.get("by"):         # #1893: EMHASS chose the hour for the whole home, so this run alone may cost more
        return {usual["ts"]: {"start": best["ts"], "saving_cost": None, "saving_kwh": None}}
    return {usual["ts"]: {"start": best["ts"], "saving_cost": cost, "saving_kwh": round(usual["kwh"] - best["kwh"], 2)}}


def dhw_inputs(coordinator: Any, day_start: float) -> dict[str, Any]:
    sch = getattr(coordinator, "dhw_schedule", None) or {}
    use = getattr(coordinator, "dhw_usage", None) or {}
    model = sch.get("cop_model")
    tz = dt_util.get_default_time_zone()
    day = dt.datetime.fromtimestamp(day_start, tz).date()
    wd = dsch.WEEKDAYS[day.weekday()]
    times = sorted({int(it["time_s"]) for it in sch.get("reheats") or [] if it.get("weekday") in (wd, "daily")})
    litres = _num(use.get("litres"))
    loss_k = _num(use.get("standing_loss_k_per_h"))
    kwh = [float(r["kwh"]) for r in sch.get("next_day") or [] if r.get("kwh")]
    # A device schedule has times only: its heat is that of the measured runs.
    measured = _num(sch.get("heat_kwh"))
    # For a repeated local time choose its first occurrence; a nonexistent
    # time is not evidence that the actual thermostat will reheat later.
    reheats = []
    for seconds in times:
        if not 0 <= seconds < 86400:
            continue
        wall = dt.datetime.combine(day, dt.time()) + dt.timedelta(seconds=seconds)
        ts = wall.replace(tzinfo=tz, fold=0).timestamp()
        if dt.datetime.fromtimestamp(ts, tz).replace(tzinfo=None) == wall:
            reheats.append(ts)
    return {"reheats": reheats, "best_time": _best_time(sch),
            "native_reheats": (reheats if sch.get("source") == "schedule"
                               and (sch.get("current") or {}).get("enabled") is not False else []),
            "cop_at": (lambda t: dsch.cop_at(model, t)) if model else None,
            "heat_kwh": sum(kwh) / len(kwh) if kwh else measured or 2.0,
            "loss_kw": loss_k * hm.tank_capacity_kwh_k(litres) if loss_k is not None and litres else 0.0,
            "tank_c": _num(use.get("tank_c")), "loss_k_per_h": loss_k, "top_c": _reheat_top(coordinator, use)}


def _joint_heat_reason(coordinator: Any, now: float) -> str:
    """Describe why measured/learned data cannot yet prove a joint handoff."""
    snap = getattr(coordinator, "data", None)
    live = _num(getattr(snap, "last_success_ts", None))
    sampled = _num(getattr(snap, "last_sample_ts", None))
    if live is None or sampled is None or not (0 <= now - live <= dc.FRESH_S and 0 <= now - sampled <= dc.FRESH_S):
        return "telemetry_stale"
    attrs = getattr(snap, "attrs", None) or {}
    mode = getattr(snap, "mode", None)
    state = getattr(snap, "state", None)
    if (mode == MODE_COOLING or getattr(snap, "boiler_active", None) is True
            or any(tolerant_on(attrs.get(key)) for key in (ATTR_DEFROST_OPERATION, ATTR_BUH_STEP1, ATTR_BUH_STEP2))):
        return "heating_protection_active"
    if mode == MODE_DHW and state == "running":
        return "reheat_in_progress"
    usage = getattr(coordinator, "dhw_usage", None) or {}
    comfort = usage.get("comfort_plan") or {}
    tank_ts, reserve = _num(comfort.get("tank_sample_ts")), _num(comfort.get("reserve_kwh"))
    if tank_ts is None or reserve is None or not 0 <= now - tank_ts <= dc.FRESH_S or not 0 <= reserve <= 50:
        return "tank_reserve_unverified"
    schedule = getattr(coordinator, "dhw_schedule", None) or {}
    schedule_ts = _num(schedule.get("ts"))
    legionella = schedule.get("legionella") or {}
    if legionella.get("status") not in {"ok", "off"}:
        return "disinfection_not_cleared"
    # Only explain the immediate reserve priority. This never approves a joint handoff.
    timer = (legionella.get("scheduled") or {}).get("enabled")
    if timer not in (0, "0", "off") and not (
            legionella.get("status") == "ok" and comfort.get("status") == "low"
            and (comfort.get("next") or {}).get("reason") == "reserve"
            and dhw_reserve.clear(schedule, now, now + dc.HOUR_S)):
        return "disinfection_not_cleared"
    if (schedule.get("source") != "schedule" or schedule_ts is None
            or not 0 <= now - schedule_ts <= dc.SCHEDULE_FRESH_S
            or (schedule.get("current") or {}).get("enabled") is False
            or comfort.get("scheduled_reheat") is None):
        return "native_schedule_unverified"
    if (comfort.get("coverage") or {}).get("source") != "weekday_observed_draws":
        return "draw_profile_unverified"
    # Outdoor-only aggregate COP and observed maximum tank temperature do
    # not prove target-specific compressor delivery or actuator capability.
    # Room lag/headroom and equivalent displaced later load are incomplete too.
    return "joint_model_unverified"


def _joint_heat_status(coordinator: Any, now: float) -> dict[str, Any] | None:
    lines = (getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}
    solar_line = lines.get("solar") or {}
    if getattr(coordinator, "dhw_present", None) is not True or not (
        solar_line.get("forecast_entries") or solar_line.get("entities")
    ):
        return None
    return {
        "status": "withheld", "reason": _joint_heat_reason(coordinator, now),
        "next": None, "mode": "advice", "native_schedule_unchanged": True,
    }


async def _learned_solar(coordinator: Any, pv: pv_forecast_cache.Snapshot, hours: Sequence[float],
                         tz: dt.tzinfo) -> pv_forecast_cache.Snapshot:
    """The solar forecast with this house's learned hourly bias, as the solar
    plan uses it: only while it beats the provider's own forecast."""
    if not (pv.watt_hours or pv.outlook) or hours[0] % dp.H:   # learned on whole UTC hours
        return pv
    from . import solar_planner  # pylint: disable=import-outside-toplevel
    from .engine import solar_plan  # pylint: disable=import-outside-toplevel

    state = await solar_planner._state(coordinator)            # pylint: disable=protected-access

    def fix(rows: dict[float, float]) -> dict[float, float]:
        return solar_plan.corrected(rows, state, lambda ts: dt.datetime.fromtimestamp(ts, tz).hour)[0]
    return replace(pv, watt_hours=fix(pv.watt_hours), outlook=fix(pv.outlook))


async def async_refresh(hass: HomeAssistant, coordinator: Any, *, now: float | None = None,
                        _pv_unavailable: bool = False) -> dict[str, Any]:
    now = time.time() if now is None else now
    tz = dt_util.get_default_time_zone()
    day = dt.datetime.fromtimestamp(now, tz).date()
    hours = dp.day_hours(day, tz)
    _, civil_end = dp.day_bounds(day, tz)
    conn = coordinator.db._require()               # pylint: disable=protected-access
    rows = await _hourly_rows(conn, now - SUPPLY_DAYS * 86400.0)
    measured: dict[float, float] = {}
    for h, _m, o, _lw in rows:
        if o is not None and h >= hours[0]:
            measured.setdefault(h, o)
    weather = coordinator._weather_aligned(now, for_planning=True)   # pylint: disable=protected-access
    wrows = weather.get("rows") or []
    from . import native_room_plan  # pylint: disable=import-outside-toplevel
    room_receipt = native_room_plan.source_receipt(hass, coordinator, now)
    original_prices = dict((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {})
    original_source = price_source(coordinator)
    import_quote = plan_tariff_evidence.snapshot(hass, (original_source or {}).get("entity"))
    export_quote = plan_tariff_evidence.snapshot(hass, (original_prices.get("export_price") or {}).get("entity"))
    pr, kind = await prices(hass, coordinator, hours[0])
    shared = emhass_energy.read(coordinator, now)          # #1912: only where DCM has no source of its own
    if shared is not None and original_source is None:
        pr, kind = shared.prices, "dynamic"
    room, target = _room(hass, coordinator)
    room_evidence = steady_room_evidence.read(hass, coordinator, now)
    fit = getattr(coordinator, "_heat_loss", None) or {}
    house = {"fit": fit, "cooldown": getattr(coordinator, "house_cooldown", None) or {}, "room_c": room,
             "target_c": target, "supply_c": supply_fit(rows), "turnover_c": _num(fit.get("turnover_c")),
             "cop_at": house_cop(coordinator), "hp_max_kw": DEFAULT_HP_KW, "cap": None,
             "band_k": band_k(getattr(coordinator, "options", None) or {})}
    cap = capacity(hass, coordinator)
    if cap:
        house["cap"] = cap
        house["hp_max_kw"] = min(DEFAULT_HP_KW, max(MIN_HP_KW, float(cap["limit_kw"]) - BASE_LOAD_KW))
    def forecast_at(ts: float) -> float | None:
        # Match the displayed/optimized hour to real provider coverage.
        # The general point lookup interpolates across gaps up to two hours.
        span = wf.window(wrows, ts - dp.H / 2, ts + dp.H / 2, min_share=1.0)
        return float(span["t_mean"]) if span is not None else None

    def complete_forecast(start: float, end: float) -> float | None:
        # Unlike the standard advisory forecast, delayed-model evidence must
        # be live as well as covering the full slot.
        usable = [] if (weather.get("cache_status") or {}).get("status") in ("cached", "partial", "unavailable") else wrows
        span = wf.window(usable, start, end, min_share=1.0)
        return float(span["t_mean"]) if span is not None else None

    tomorrow = day + timedelta(days=1)
    outlook_hours = dp.day_hours(tomorrow, tz)
    outlook_start, outlook_end = dp.day_bounds(tomorrow, tz)
    pv_receipt = pv_forecast_cache.source_receipt(hass, coordinator)
    if _pv_unavailable:
        # A late source switch invalidated the entire prior calculation.
        # Rebuild once without PV or stale solar-dependent recommendations.
        pv = pv_forecast_cache.Snapshot({}, {"status": "unavailable"})
        if shared is not None:
            shared = shared._replace(spare={})
        solar_plan = None
    else:
        pv = await pv_forecast_cache.async_read(hass, coordinator, hours, now, outlook_hours=outlook_hours)
        pv = await _learned_solar(coordinator, pv, hours, tz)
        if shared is not None and _solar_sources(coordinator)[1]:
            shared = shared._replace(spare={})
        elif shared is not None:
            pv = pv_forecast_cache.Snapshot(shared.solar_wh(hours), None, shared.solar_wh(outlook_hours))
        solar_plan = (getattr(coordinator, "solar_plan", None) or {}).get("plan")
    from .coordinator import _open_cycle_from_detector  # pylint: disable=import-outside-toplevel
    listed = published_prices(hass, coordinator) if kind == "entity" else []
    original_export = original_prices.get("export_price") or {}
    use_own_export = bool(original_export.get("entity") or "number" in original_export)
    inp: dict[str, Any] = {"prices": pr, "price_kind": kind, "published": listed,
           "export_price": export_price(hass, coordinator, now=now) if use_own_export or not shared else shared.export,
           "solar_wh": pv.watt_hours, "measured_out": measured,
           "forecast_t": forecast_at,
           "runs": await _runs(conn, hours[0], civil_end, now,
                               _open_cycle_from_detector(getattr(coordinator, "detector", None))),
           "tank_samples": [(t, v) for t, v, _f in await ds.fetch(conn, hours[0])],
           "dhw": dhw_inputs(coordinator, hours[0]), "house": house,
           "solar_plan": solar_plan}   # #641 PR 3
    if _pv_unavailable:
        inp["dhw"]["best_time"] = {}  # old best-time move may have depended on the prior PV source
    snapshot = await onecta_heating.async_read(hass, coordinator, now)
    coordinator._heating_schedule = snapshot
    schedule = onecta_heating.live(coordinator, now)
    inp["heating_schedule"] = schedule
    from .engine import defrost_outlook, rolling_heat

    # Outlook is display-only, not a plan. Never roll today's generic entity
    # quote or recommended actions into tomorrow without a published horizon.
    outlook_rates = pr if kind in ("fixed", "dynamic") else listed

    def look_ahead(start: float) -> list[tuple[float, float, float]]:
        """#1839: the known hours after a plan, to the end of tomorrow. The first gap ends them."""
        rest = [start + k * dp.H for k in range(int((outlook_end - start) // dp.H))]
        known = []
        for row in dp.price_row(rest, outlook_rates, complete=True) if rest else ():
            outside = forecast_at(row["ts"])
            if row["v"] is None or outside is None:
                break
            known.append((row["ts"], row["v"], outside))
        return known
    inp["look_ahead"] = look_ahead
    ahead = [now+i*dp.H for i in range(24)]
    forecasts = dp.t_out_row(hours, now, measured, forecast_at) + dp.t_out_row(ahead, now, {}, forecast_at)
    risk = await defrost_outlook.read(conn, {"t_out": forecasts,
        "input_freshness": {"weather": weather.get("cache_status")}}, now)
    indexed = {point["ts"]: point for point in risk}
    inp["defrost_risk"] = {ts: point["cycle_fraction"] for ts, point in indexed.items()}
    res = dp.build(day=day, tz=tz, now=now, inp=inp)
    if kind == "entity" and flat_price(listed, _live_entity_price(hass, coordinator, kind), now):
        res["flat_price"] = True
    res["outlook"] = {"start": outlook_start, "end": outlook_end,
                      "day": tomorrow.isoformat(), "price": dp.price_row(outlook_hours, outlook_rates, complete=True),
                      "solar": dp.solar_row(outlook_hours, pv.outlook),
                      "t_out": dp.t_out_row(outlook_hours, now, {}, forecast_at)}
    if outlook_pv := pv.outlook_status(res["outlook"]["solar"], now):
        res["outlook"]["input_freshness"] = {"pv": outlook_pv}
    res["weather_entity"] = (getattr(coordinator, "options", None) or {}).get(CONF_WEATHER_ENTITY)
    if schedule is not None:
        res["heating_schedule"] = {**schedule.block(now), "expires": now + onecta_heating.MAX_AGE}
    if (solar_plan or {}).get("reason") == "battery_unverified":
        res["solar_plan_reason"] = "battery_unverified"
    if pv.status is not None:
        res.setdefault("input_freshness", {})["pv"] = pv.status
    if weather_status := weather.get("cache_status"):
        res.setdefault("input_freshness", {})["weather"] = weather_status
        # Only an all-cached horizon establishes provenance for individual
        # outlook points. A mixed horizon has no per-slot receipt metadata.
        if weather_status.get("status") == "cached" and any(row["v"] is not None for row in res["outlook"]["t_out"]):
            res["outlook"].setdefault("input_freshness", {})["weather"] = weather_status
    if joint_heat := _joint_heat_status(coordinator, now):
        res["joint_heat_advice"] = joint_heat
    from .heat_arrival_tracker import async_plan_start

    basis = getattr(coordinator, "_heat_arrival_basis", None)
    model_start = await async_plan_start(hass, coordinator, conn, now=now)
    coordinator._trim_arrival_snapshot = (
        TrimArrivalSnapshot(now, model_start.pending_kw, basis)
        if model_start is not None and basis is not None
        and basis is getattr(coordinator, "_heat_arrival_basis", None) else None
    )
    local_spare = {float(r["ts"]): float(r["spare"]) for r in (solar_plan or {}).get("rows") or []}
    native_candidate = await native_room_plan.async_update(
        hass, coordinator, now=now, civil_end=civil_end, house=house, prices=pr, kind=kind, listed=listed,
        export_price=inp["export_price"], forecast=complete_forecast,
        spare=local_spare or (shared.spare if shared else {}),
        spare_step=dp.H if local_spare or not shared else shared.step, publish=False)
    if model_start is not None and schedule is None:
        candidate = await hass.async_add_executor_job(lambda: dp.delayed_advice(
            now=now, hours=[*hours, *(ts for ts, _, _ in look_ahead(hours[-1] + dp.H))], prices=pr, forecast_window=complete_forecast,
            house=house, arrival={"room_c": model_start.room_c, "delay_h": model_start.delay_h,
                                  "pending_kw": model_start.pending_kw,
                                  "observed_peak_kw": model_start.observed_peak_kw},
        ))
        if candidate is not None:
            res["delayed_heat_advice"] = candidate
    preview = await tariff_preview.async_preview(hass, coordinator, now)
    if kind in ("entity", "dynamic"):
        preview = await tariff_preview.async_configured_preview(hass, coordinator, now)
    if preview:
        if freshness := preview.get("freshness"):
            res.setdefault("input_freshness", {})["price"] = freshness
        if preview.get("status"):
            res["tariff_preview"] = preview
    if (original_prices.get("import_price") or {}).get("provider_domain") == be_electricity_prices.DOMAIN:
        # A local installed contract is the chosen source. Show whether it has
        # a proven live quote and continuous coverage; no automatic API fallback.
        coverage = now
        if (import_quote is not None and original_source is not None and original_source == price_source(coordinator)
                and plan_tariff_evidence.unchanged(hass, import_quote)):
            for a, b, _ in sorted(plan_tariff_evidence.declared(import_quote, original_source, now)):
                if b <= coverage:
                    continue
                if a > coverage:
                    break
                coverage = b
        res.setdefault("input_freshness", {})["price"] = {
            "status": "fresh" if coverage > now else "unavailable",
            "updated_ts": import_quote.state.last_updated.timestamp() if import_quote is not None and coverage > now else None,
            "covered_until_ts": coverage if coverage > now else None,
        }
    res["defrost_outlook"] = [indexed[h] for h in hours if h in indexed]
    future_water = dhw_inputs(coordinator, outlook_start)
    if _pv_unavailable:
        future_water["best_time"] = {}
    rolling_input = dict(inp, forecast_t=lambda t: complete_forecast(t-dp.H/2, t+dp.H/2))
    rolling = await hass.async_add_executor_job(
        rolling_heat.build, day, tz, now, rolling_input, future_water, pv.outlook,
        [indexed[h] for h in ahead if h in indexed])
    rolling["price_now"] = _live_entity_price(hass, coordinator, kind)
    rolling["input_freshness"] = res.get("input_freshness")
    if pv.status is not None:
        rolling["input_freshness"] = {**res["input_freshness"], "pv": pv.rolling_status(rolling["solar"], now)}
    # The reversal projection runs an executor; complete it before validating
    # the input snapshot so tariff evidence cannot change in the final await.
    await defrost_learning_view.async_apply(hass, coordinator, res, rolling, weather, now)
    if not _pv_unavailable and pv_receipt != pv_forecast_cache.source_receipt(hass, coordinator):
        return await async_refresh(hass, coordinator, now=now, _pv_unavailable=True)
    lines = (getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}
    current = lines.get("import_price") or {}
    feed = lines.get("export_price") or {}
    export_status = "estimated" if _estimated_zonneplan_export(hass, feed.get("entity")) else None
    if feed.get("provider_domain") == be_electricity_prices.DOMAIN:
        export_status = "unconfirmed"
    if inp["export_price"] is not None:
        export_status = "unconfirmed"
        if feed != original_prices.get("export_price"):
            export_status = "source_changed"
        elif "number" in feed:
            exp = feed.get("price_evidence") or {}
            if (exp.get("status") == "confirmed" and exp.get("currency") == hass.config.currency
                    and exp.get("unit") == f"{hass.config.currency}/kWh"
                    and isinstance(exp.get("confirmed_ts"), (int, float))
                    and not isinstance(exp["confirmed_ts"], bool)
                    and 0 < exp["confirmed_ts"] <= now
                    and inp["export_price"] == feed.get("number")):
                export_status = "confirmed"
        elif export_quote is not None and plan_tariff_evidence.unchanged(hass, export_quote):
            if (export_quote.currency == hass.config.currency
                    and inp["export_price"] == _num(export_quote.state.state)
                    and (export_quote.platform != be_electricity_prices.DOMAIN
                         or (import_quote is not None and original_source == price_source(coordinator)
                             and plan_tariff_evidence.unchanged(hass, import_quote)))):
                export_status = "confirmed"
    if kind == "fixed":
        proof = dict(current.get("price_evidence") or {"status": "unconfirmed"})
        # The plan was built across awaits. Never attest a different rate.
        if not pr or pr[0][1] != current.get("number") or current != original_prices.get("import_price"):
            proof = {"status": "source_changed"}
        rate = pr[0][1] if pr else None
        # The scalar is a quote from the confirmed source now; it is not
        # a whole observation for the partially elapsed hour.
        res["price_now"] = rolling["price_now"] = rate
        for view in (res, rolling, res["outlook"]):
            view["price_evidence"] = plan_tariff_evidence.fixed_evidence(
                proof, hass.config.currency, rate, view, now, export_status)
    elif kind in ("entity", "dynamic"):
        for view in (res, rolling, res["outlook"]):
            if (import_quote is not None and original_source is not None
                    and original_source == price_source(coordinator)
                    and plan_tariff_evidence.unchanged(hass, import_quote)):
                view["price_evidence"] = plan_tariff_evidence.evidence(
                    import_quote, original_source, hass.config.currency, pr, view, now, export_status,
                    dynamic=(kind == "dynamic" or import_quote.platform == be_electricity_prices.DOMAIN)
                            and view is not res["outlook"])
                if (kind == "dynamic" or import_quote.platform == be_electricity_prices.DOMAIN) and view is not res["outlook"]:
                    view["price_now"] = view["price_evidence"].get("current_rate")
            else:
                view["price_evidence"] = {"status": "unconfirmed", "verified_price_ts": [],
                                          "cost_status": "unconfirmed", "current_status": "unconfirmed"}
    # Advisory demand does not use or become a compressor/room trajectory.
    from .engine import steady_heat

    bands = (getattr(coordinator, "_expect_models", None) or {}).get("cop") or {}
    receipt = steady_heat.number(weather.get("ok_ts"))
    freshness = (weather.get("cache_status") or {}).get("status")
    fresh_rows = []
    if receipt is not None and 0 <= now - receipt <= wf.STALE_S and freshness in (None, "fresh", "partial"):
        fresh_rows = [r for r in wrows if r.get("received_ts", receipt if freshness is None else None) == receipt]

    def steady_forecast(start: float, end: float) -> float | None:
        span = wf.window(fresh_rows, start, end, min_share=1.0)
        return float(span["t_mean"]) if span is not None else None

    live_room = steady_room_evidence.read(hass, coordinator, now)
    if (room_evidence is not None and live_room is not None and live_room.binding == room_evidence.binding
            and live_room.target_c == room_evidence.target_c):
        steady_house = {**house, "room_c": live_room.room_c, "target_c": live_room.target_c}
        for view in (res, rolling):
            demand = steady_heat.estimate(view, steady_house, bands, pr, now, steady_forecast)
            if demand is not None:
                view["house_demand"] = demand
    res["rolling"] = rolling
    res["ts"] = now
    from . import planner_health  # pylint: disable=import-outside-toplevel

    res["planner_health"] = planner_health.snapshot(
        hass, coordinator, house=house, weather=weather,
        source=original_source if original_source == price_source(coordinator) else None, now=now)

    from . import battery_advice_inputs  # pylint: disable=import-outside-toplevel

    charge = battery_advice_inputs.advise(hass, coordinator, rolling, now=now, tz=tz,
        capacity_limit=cap, export_rate=inp["export_price"], native_reheats=[
            *inp["dhw"].get("native_reheats", []), *future_water.get("native_reheats", [])])
    if charge is not None:
        res["battery_advice"] = charge
    native_room_plan.commit(coordinator, None if _pv_unavailable else native_candidate, room_receipt, hass, now, rolling)
    coordinator.day_plan = res
    if charge is not None:
        await battery_advice_inputs.async_journal(hass, coordinator, charge, now, tz)
    await planner_coast_tracker.async_update(hass, coordinator, conn, now=now,
                                             forecast_window=complete_forecast, weather=weather,
                                             start=model_start, basis=basis)
    validation = dict((getattr(coordinator, "_expect_models", None) or {}).get("forecast_validation") or {})
    if room_score := planner_coast_tracker.diagnostics(coordinator, now):
        validation["room"] = room_score
    if validation:
        res["forecast_validation"] = validation
    from .control import tracker_of  # pylint: disable=import-outside-toplevel
    tracker = tracker_of(coordinator)
    if tracker is not None:          # #884: fixed quotes cannot become dynamic price evidence
        dynamic_rows = res["price"] if kind == "dynamic" and original_source is not None else []
        if kept := ps.keep_prices(tracker.state.get("dynamic_price_hours") or [], dynamic_rows, now):
            tracker.state["dynamic_price_hours"] = kept
        else:
            tracker.state.pop("dynamic_price_hours", None)
    return res


async def async_setup_plan(hass: HomeAssistant, coordinator: Any) -> Callable[[], None] | None:
    db = getattr(coordinator, "db", None)
    if db is None or not isinstance(getattr(db, "_conn", None), aiosqlite.Connection):
        return None
    await async_refresh(hass, coordinator)

    async def _refresh_inputs() -> None:
        await async_refresh(hass, coordinator)
        if callable(notify := getattr(coordinator, "async_update_listeners", None)):
            notify()

    watch = plan_input_watch.async_watch_inputs(hass, coordinator, _refresh_inputs)
    coordinator.plan_hint = watch.async_hint

    async def _tick(_now: Any = None) -> None:
        await watch.async_refresh()

    stop_tick = async_track_time_interval(hass, _tick, EVERY, cancel_on_shutdown=True)

    @callback
    def _stop() -> None:
        coordinator.plan_hint = None
        watch.async_stop()
        stop_tick()

    return _stop


def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    res = getattr(coordinator, "day_plan", None)
    if not isinstance(res, dict):
        return None
    return {k: res.get(k) for k in ("day", "ts", "hours", "price_kind", "house", "house_waiting", "next", "saving_cost",
                                    "saving_kwh")} | {
        "defrost_outlook": res.get("defrost_outlook"),
        "coast_holdout": planner_coast_tracker.diagnostics(coordinator, time.time()),
        "house_demand": res.get("house_demand"), "forecast_validation": res.get("forecast_validation"),
        "price_hours": sum(1 for p in res.get("price") or [] if p.get("v") is not None),
        "solar_hours": sum(1 for s in res.get("solar") or [] if s.get("kw") is not None),
        "forecast_hours": sum(1 for t in res.get("t_out") or [] if t.get("src") == "forecast"),
        "runs": len(res.get("runs") or []), "tank_samples": len(res.get("tank") or []),
        "spare_hours": len(res.get("spare") or []),
        "actions": [{"kind": a["kind"], "start": a["start"], "end": a["end"]} for a in res.get("actions") or []]}
