"""#641 PR 3: the solar plan for the rest of today, and its learning.

Runs with the ``solar`` sensor's hourly refresh (and on start):

1. remembers the solar forecast (Energy dashboard forecast entries, read
   by ``plan_builder.solar``) of the hours still ahead, and teaches the
   forecast bias per local hour from the solar meter's hours that are
   over (``engine/solar_plan.py``; model state ``solar_learning``);
2. learns the base load per hour and weekday kind from the recent weeks
   of the meters (house without the heat pump), the battery's charge
   power and capacity (SOC statistics), and the heat pump's ramp-up from
   the compressor runs' power samples;
3. plans today's boost: spare solar after the house, the heat pump's
   normal use (today's house plan, or its learned use per hour) and the
   battery, sized by what the house can store (learned heat per K, #655,
   else the floor from the home profile) and the heat pump's headroom;
4. scores the Solar boost blueprint's finished boosts (#641 PR 4: green
   share during the boost, evening payback) and shrinks the next boosts
   when they ran on the grid (``size_factor``).

The result is ``coordinator.solar_plan`` (the ``solar`` sensor's ``plan``
attribute, the Planner timeline). Reads only: nothing is switched.
"""
from __future__ import annotations

import datetime as dt
import math
import time
from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import plan_builder, solar_tracker
from .const import (
    CONF_FLOOR_AREA_M2,
    CONF_FLOOR_HEATING_AREA_M2,
    CONF_HEATING_SYSTEM,
    CONF_SCREED_CM,
)
from .engine import day_plan as dp
from .engine import solar_boost as sb
from .engine import solar_plan as sp
from .engine import solar_share as ss
from .engine import thermal_battery as tb

STATE_KEY = "solar_learning"
HISTORY_DAYS = 28
HP_DAYS = 7
RAMP_DAYS = 14
RAMP_MIN_RUN_S = 1800.0
COP_DAYS = 7
DEFAULT_COP = 3.0
TARGET_SOC = 100.0
CONF_BATTERY_TARGET_SOC = "battery_target_soc"     # Configure -> Energy: the charge the plan leaves for the battery
CONF_BATTERY_TARGET_HOUR = "battery_target_hour"   # ... reached by this local hour (empty: as early as possible)
BATTERY_UNVERIFIED = "battery_unverified"
BATTERY_SOC_FRESH_S = 15 * 60  # a bank can materially charge/discharge during an old report


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def _local(ts: float, tz: dt.tzinfo) -> dt.datetime:
    return dt.datetime.fromtimestamp(ts, tz)


async def _state(coordinator: Any) -> dict[str, Any]:
    st = getattr(coordinator, "_solar_learning", None)
    if st is None:
        st = sp.restore(await coordinator.db.async_get_model_state(STATE_KEY))
        coordinator._solar_learning = st                 # pylint: disable=protected-access
    return st


async def _soc(hass: HomeAssistant, entity: Any) -> dict[float, float]:
    if not isinstance(entity, str):
        return {}
    from .coordinator import _room_statistics  # pylint: disable=import-outside-toplevel
    return {float(r["start"]): float(r["mean"]) for r in await _room_statistics(hass, entity, HISTORY_DAYS)
            if isinstance(r.get("mean"), (int, float)) and not isinstance(r["mean"], bool)
            and 0 <= r["mean"] <= 100}


def _soc_enabled(hass: HomeAssistant, entity: str) -> bool:
    reg = er.async_get(hass).async_get(entity)
    return reg is None or not reg.disabled


def _fleet_soc_sample(hass: HomeAssistant, entity: str, now: float) -> float | None:
    """A bank member needs a recent, explicitly percent-valued observation."""
    state = hass.states.get(entity)
    if (state is None or not _soc_enabled(hass, entity) or state.attributes.get("unit_of_measurement") != "%"
            or any(state.attributes.get(k) for k in ("restored", "retained", "assumed_state"))
            or not 0 <= now - state.last_reported.timestamp() <= BATTERY_SOC_FRESH_S):
        return None
    value = _num(state.state)
    return value if value is not None and 0 <= value <= 100 else None


async def _battery_observations(hass: HomeAssistant, line: Mapping[str, Any], now: float
                                ) -> tuple[dict[float, float], float | None]:
    """The bank's capacity-weighted SoC, including only complete matched hours."""
    if "units" not in line:
        # Keep the existing single-battery/manual sensor contract.
        entity = line.get("soc")
        if not isinstance(entity, str) or not _soc_enabled(hass, entity):
            return {}, None
        history = await _soc(hass, entity)
        if not _soc_enabled(hass, entity):
            return {}, None
        current = hass.states.get(entity)
        return history, _num(current.state) if current is not None else None
    mode = line.get("soc_aggregation")
    if mode == "user":
        entity = line["soc"]
        if _fleet_soc_sample(hass, entity, now) is None:
            return {}, None
        history = await _soc(hass, entity)
        value = _fleet_soc_sample(hass, entity, now)
        return (history, value) if value is not None else ({}, None)
    if mode != "capacity_weighted":
        return {}, None
    units = line["units"]
    values = [_fleet_soc_sample(hass, unit["soc"], now) for unit in units]
    if any(v is None for v in values):
        return {}, None
    histories = [await _soc(hass, unit["soc"]) for unit in units]
    values = [_fleet_soc_sample(hass, unit["soc"], now) for unit in units]
    if any(v is None for v in values):
        return {}, None
    weights = [unit["capacity_kwh"] / line["capacity_kwh"] for unit in units]
    current_soc = sum(weight * (value or 0.) for weight, value in zip(weights, values, strict=True))
    hours = set.intersection(*(set(series) for series in histories))
    hourly = {hour: sum(weight * series[hour] for weight, series in zip(weights, histories, strict=True))
              for hour in hours if all(0 <= series[hour] <= 100 for series in histories)}
    return hourly, current_soc


async def _ramp(conn: Any, now: float) -> float | None:
    async with conn.execute("SELECT start_ts, end_ts FROM cycles WHERE end_ts IS NOT NULL AND start_ts >= ? "
                            "AND end_ts - start_ts >= ? ORDER BY start_ts",
                            (now - RAMP_DAYS * 86400.0, RAMP_MIN_RUN_S)) as cur:
        runs = await cur.fetchall()
    out = []
    for s, e in runs:
        async with conn.execute("SELECT ts, power_w FROM cop_samples WHERE ts >= ? AND ts <= ? "
                                "AND power_w IS NOT NULL ORDER BY ts", (s, e)) as cur:
            out.append([(float(t) - float(s), float(p)) for t, p in await cur.fetchall()])
    return sp.ramp_minutes(out)


async def _cop(conn: Any, now: float) -> float:
    async with conn.execute("SELECT SUM(cop_mean * n_samples), SUM(n_samples) FROM cop_hourly WHERE mode = 'heating' "
                            "AND ts_hour >= ? AND cop_mean IS NOT NULL", (int((now - COP_DAYS * 86400.0) // 3600),)) as cur:
        row = await cur.fetchone()
    tot, n = (row or (None, None))
    return float(tot) / float(n) if tot is not None and n else DEFAULT_COP


def battery_target(coordinator: Any, now: float, tz: dt.tzinfo) -> tuple[float, float | None]:
    """The battery's target charge (%) and when it is to be reached today (None: as early as possible)."""
    o = getattr(coordinator, "options", None) or {}
    soc = _num(o.get(CONF_BATTERY_TARGET_SOC))
    hour = _num(o.get(CONF_BATTERY_TARGET_HOUR))
    target = min(100.0, max(0.0, soc)) if soc is not None else TARGET_SOC
    if hour is None or not 0 <= hour <= 23:
        return target, None
    by = _local(now, tz).replace(hour=int(hour), minute=0, second=0, microsecond=0)
    return target, by.timestamp()


def _battery_need(line: Mapping[str, Any], model: Mapping[str, Any] | None,
                  soc: float | None, target: float) -> tuple[float | None, bool]:
    """Return kWh needed and whether it can be allocated without guessing."""
    if not line or line.get("status") == "not_used" or target <= 0:
        return 0.0, True
    if soc is None:
        return None, False
    if soc >= target:
        return 0.0, True
    cap = _num((model or {}).get("capacity_kwh", line.get("capacity_kwh")))
    if cap is None or not math.isfinite(cap) or cap <= 0:
        return None, False
    rate = _num((model or {}).get("max_charge_kw"))
    return (target - soc) / 100.0 * cap, rate is not None and math.isfinite(rate) and rate > 0


def store_kwh_k(coordinator: Any) -> tuple[float | None, str | None]:
    """The house's heat per K: learned (#655), else the floor (#570)."""
    house = getattr(coordinator, "house_cooldown", None) or {}
    if house.get("published") and isinstance(house.get("capacity_kwh_k"), (int, float)):
        return float(house["capacity_kwh_k"]), "learned"
    o = getattr(coordinator, "options", None) or {}
    cap = tb.capacity_kwh_per_k(o.get(CONF_HEATING_SYSTEM), o.get(CONF_FLOOR_AREA_M2), o.get(CONF_SCREED_CM),
                                o.get(CONF_FLOOR_HEATING_AREA_M2))
    return (cap, "floor") if cap else (None, None)


def _hp_profile(series_hp: Mapping[float, float], now: float, tz: dt.tzinfo) -> Callable[[float], float]:
    """The heat pump's mean use in a local hour over the last week."""
    by_hour: dict[int, float] = {}
    for ts, v in series_hp.items():
        if now - HP_DAYS * 86400.0 <= ts < now:
            hr = _local(ts, tz).hour
            by_hour[hr] = by_hour.get(hr, 0.0) + v / HP_DAYS
    return lambda h: by_hour.get(_local(h, tz).hour, 0.0)


def _hp_normal(coordinator: Any, series_hp: Mapping[float, float], hours: list[float], now: float,
               tz: dt.tzinfo) -> dict[float, float]:
    """Today's house plan where it has an hour, else the heat pump's mean
    use in that local hour over the last week."""
    planned = {float(r["ts"]): float(r["kw"]) for r in ((getattr(coordinator, "day_plan", None) or {}).get("hp_plan")
                                                        or []) if isinstance(r.get("kw"), (int, float))}
    prof = _hp_profile(series_hp, now, tz)
    return {h: planned[h] if h in planned else prof(h) for h in hours}


def score_boosts(coordinator: Any, state: dict[str, Any], rows: list[dict[str, float]],
                 series: Mapping[str, Mapping[float, float]], now: float, tz: dt.tzinfo) -> float:
    """#641 PR 4: score the Solar boost blueprint's finished boosts (its
    hold / release reports) and keep the week's export for its advice
    score; returns the size factor for the next boosts."""
    from .control import tracker_of  # pylint: disable=import-outside-toplevel
    boosts = state.setdefault("boosts", [])
    tracker = tracker_of(coordinator)
    if tracker is not None:
        acts = [a for ctrl in (tracker.state.get("controllers") or {}).values()
                if ctrl.get("role") == "solar_boost" for a in ctrl.get("actions") or []]
        by_ts = {float(r["ts"]): r for r in rows}
        prof = _hp_profile(series.get("hp") or {}, now, tz)
        for s, e in sb.windows(acts, now):
            if (res := sb.score(s, e, by_ts, prof)) is not None:
                sb.remember(boosts, res)
        tracker.state["solar_export"] = sb.keep_export(tracker.state.get("solar_export") or [],
                                                       series.get("export") or {}, now)
    return sb.size_factor(boosts)


async def async_refresh(hass: HomeAssistant, coordinator: Any, *, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    tz = dt_util.get_default_time_zone()

    def slot_of(ts: float) -> int:
        return _local(ts, tz).hour

    def key_of(ts: float) -> tuple[str, int]:
        loc = _local(ts, tz)
        return ("weekend" if loc.weekday() >= 5 else "workday", loc.hour)

    day = _local(now, tz).date()
    day_h = dp.day_hours(day, tz)
    fractional = bool(day_h and day_h[0] % dp.H)
    local: dict[float, float] = {}
    if fractional:
        # Never pass a cross-midnight partial hour to the full-hour optimizer.
        end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), tzinfo=tz).timestamp()
        day_h = [h for h in day_h if h + dp.H <= end]
        utc, local = await plan_builder.solar_grids(hass, coordinator, day_h)
    else:
        utc = await plan_builder.solar(hass, coordinator)
    # Recorder measurements and pending bias evidence remain on the UTC grid.
    forecast = {ts: wh / 1000.0 for ts, wh in utc.items()}
    has_forecast = bool(forecast or local)
    m = solar_tracker.meters(hass, coordinator)
    batt_line = ((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("battery") or {}
    complete_bank = "units" in batt_line
    options = getattr(coordinator, "options", None) or {}
    charge_advice = options.get("battery_reserve_soc") is not None and options.get("battery_charge_efficiency_pct") is not None
    charge_sources = deepcopy(solar_tracker.charge_source_receipt(hass, m, batt_line)) if charge_advice else None
    coordinator._charge_advice_sources = None  # pylint: disable=protected-access
    coordinator._charge_advice_observed = {}  # pylint: disable=protected-access
    out: dict[str, Any] = {"ts": round(now), "reason": solar_tracker.reason(m) or (None if has_forecast else "no_forecast")}
    if not has_forecast and not m["solar"]:
        # nothing to remember or learn: no database work (a house without solar)
        coordinator.solar_plan = out
        return out
    state = await _state(coordinator)
    sp.remember(state, forecast, now)
    learned = 0
    series: dict[str, dict[float, float]] = {}
    if m["solar"]:
        series = await solar_tracker._series(hass, m, now - HISTORY_DAYS * 86400.0, now,  # pylint: disable=protected-access
                                              complete_bank=complete_bank, complete_load=charge_advice)
        learned = sp.learn(state, series["solar"], now, slot_of)
    out["learning"] = {"skill": sp.skill(state), "slots": sum(1 for s in state["slots"].values()
                                                              if s["n"] >= sp.MIN_SAMPLES),
                       "pending": len(state["pending"]), "learned": learned,
                       "advice_right": sb.check_advice(state, series, now)}
    rows: list[dict[str, float]] = []
    if solar_tracker.reason(m) is None:
        hours = sorted({h for s in series.values() for h in s})
        if complete_bank:
            # Base-load reconstruction also uses battery flows; don't let
            # missing member hours appear as zero charge or discharge.
            hours = [h for h in hours if h in series["b_in"] and h in series["b_out"]]
        rows, _ = ss.allocate(hours, series, mode="proportional")
        out["size_factor"] = score_boosts(coordinator, state, rows, series, now, tz)
        out["boosts"] = state.get("boosts", [])[-5:]
    await coordinator.db.async_set_model_state(STATE_KEY, state)
    if out["reason"] is None:
        base = sp.base_load(rows, key_of) if series.get("import") else None
        if charge_advice and charge_sources == solar_tracker.charge_source_receipt(
                hass, solar_tracker.meters(hass, coordinator),
                ((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("battery") or {}):
            # Keep the new scenario's strict complete-meter profile separate
            # from the existing permissive Solar Boost learner.
            out["charge_base_load"] = sp.base_load(
                [{"ts": h, "house": v, "hp": 0.0} for h, v in series.get("complete_load", {}).items()], key_of)
            coordinator._charge_advice_sources = charge_sources  # pylint: disable=protected-access
            coordinator._charge_advice_observed = {  # pylint: disable=protected-access
                h: {"load": v + series["hp"][h], "pv": series["solar"][h]}
                for h, v in series.get("complete_load", {}).items()}
        soc_history, soc_now = await _battery_observations(hass, batt_line, now)
        batt = sp.battery_model(series["b_in"], series["b_out"], soc_history,
                                batt_line.get("capacity_kwh")) if m["b_in"] else None
        target, by = battery_target(coordinator, now, tz)
        if soc_now is not None and not 0 <= soc_now <= 100:
            soc_now = None
        need, allocatable = _battery_need(batt_line, batt, soc_now, target)
        conn = coordinator.db._require()                 # pylint: disable=protected-access
        ramp = await _ramp(conn, now)
        cop = await _cop(conn, now)
        cap, cap_src = store_kwh_k(coordinator)
        if fractional:
            # UTC statistics cannot calibrate a differently aligned hour.
            pv, used = {h: wh / 1000.0 for h, wh in local.items()}, False
        else:
            pv, used = sp.corrected({h: forecast[h] for h in day_h if h in forecast}, state, slot_of)
        # Do not publish unreserved PV as spare, including to tariff planning.
        res = sp.plan(hours=day_h, now=now, pv_kwh=pv if allocatable else {},
                      base_kw=lambda h: sp.base_at(base, *key_of(h)), hp_kw=_hp_normal(coordinator, series["hp"],
                                                                                        day_h, now, tz),
                      battery_need_kwh=need or 0.0, battery_max_kw=(batt or {}).get("max_charge_kw") or 0.0,
                      store_kwh_k=cap, cop=cop, hp_max_kw=plan_builder.DEFAULT_HP_KW, ramp_min=ramp, battery_by=by)
        if not allocatable and any(h + dp.H > now for h in pv):
            res.update({"reason": BATTERY_UNVERIFIED, "battery_short_kwh": None})
        if sb.follow_advice(state, res, now):
            await coordinator.db.async_set_model_state(STATE_KEY, state)
        out.update({"plan": res, "reason": res["reason"], "bias_used": used, "battery": batt,
                    "battery_need_kwh": round(need, 2) if need is not None else None,
                    "battery_target_soc": target, "soc": soc_now, "store_kwh_k": cap, "store_src": cap_src,
                    "cop": round(cop, 2), "ramp_min": ramp,
                    "base_load": base, "forecast_kwh": round(sum(pv.values()), 2) if pv else None,
                    "forecast_hours": len(pv), "day_hours": len(day_h)})
        if not fractional:
            # #1581: tonight already shows the best hour for tomorrow's hot water
            ahead = {h: forecast[h] for h in dp.day_hours(day + dt.timedelta(days=1), tz) if h in forecast}
            house = {h: sp.base_at(base, *key_of(h)) for h in ahead}
            out["tomorrow"] = [{"ts": h, "pv": round(v, 3), "base": round(b, 3)}
                               for h, v in sp.corrected(ahead, state, slot_of)[0].items()
                               if (b := house[h]) is not None]
    coordinator.solar_plan = out
    return out


def next_boost(res: Mapping[str, Any] | None) -> dict[str, Any] | None:
    p = (res or {}).get("plan") or {}
    if not p.get("ok"):
        return None
    return {k: p.get(k) for k in ("start", "end", "boost_kwh", "heat_kwh", "extra_k", "window_spare_kwh")}


def diagnostics(coordinator: Any) -> dict[str, Any] | None:
    res = getattr(coordinator, "solar_plan", None)
    if not isinstance(res, dict):
        return None
    p = res.get("plan") or {}
    return {k: v for k, v in res.items() if k not in ("plan", "base_load", "boosts", "charge_base_load")} | {
        "boosts": len(res.get("boosts") or []),
        "plan": {k: v for k, v in p.items() if k != "rows"} | {"hours": len(p.get("rows") or [])} if p else None,
        "base_hours": sum(1 for k in ("workday", "weekend") for v in (res.get("base_load") or {}).get(k) or []
                          if v is not None)}

