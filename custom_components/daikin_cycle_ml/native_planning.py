"""Translate live, entry-scoped observations into advisory inputs only."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .engine import dhw_comfort as comfort, dhw_extra, dhw_stock, dhw_tank, weather_forecast
from .engine.joint_heat_advice import Space, Tank, TankOption, Window
from .engine.native_feature_advice import Opportunity
from .engine.native_feature_inventory import FeatureCopy
from .engine.native_heat_plan import Frame, Horizon


@dataclass(frozen=True)
class Delivery:
    """Optional independent delivery model, bound to this exact forecast."""

    frame: Frame
    options: tuple[TankOption, ...]
    space: Space | None
    rest_s: float
    min_run_s: float
    blocked_starts: frozenset[float]


def horizon(hass: HomeAssistant, coordinator: Any, frame: Frame, items: tuple[FeatureCopy, ...],
            now: float, delivery: Delivery | None) -> Horizon | None:
    from .plan_builder import export_price

    usage = coordinator.dhw_usage
    water = usage["comfort_plan"]
    stop = water["scheduled_reheat"]["start_ts"]
    litres, loss = usage.get("litres"), usage.get("standing_loss_k_per_h")
    if (not now < stop <= now + 86400 or litres is None or not 30 <= litres <= 1000
            or loss is None or not 0 <= loss <= 2):
        return None
    draws = comfort._draws(now, stop, dt_util.get_default_time_zone(), usage.get("profile") or {})
    if draws is None:
        return None
    capacity = dhw_tank.kwh(1., litres)
    stock = dhw_stock.of(litres, usage.get("stock"))
    tank = Tank(water["tank_sample_ts"], water["reserve_kwh"], loss*capacity, stock.per_k, stock.base_c,
                comfort.BUFFER_KWH, stop, tuple(draws[0]), True)
    day = getattr(coordinator, "day_plan", None) or {}
    weather = getattr(coordinator, "_weather", None) or {}
    stamp = comfort._num(weather.get("ok_ts"))
    fresh = (stamp is not None and 0 <= now-stamp <= weather_forecast.STALE_S
             and 0 <= now-day.get("now", 0) <= 1800
             and ((day.get("input_freshness") or {}).get("weather") or {}).get("status")
             not in ("cached", "partial", "unavailable"))
    lines = (getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}
    pv = dhw_extra.surplus(getattr(coordinator, "solar_plan", None) or {}, now,
                           battery_configured=bool(lines.get("battery")))
    rate = export_price(hass, coordinator)
    windows = tuple(Window(max(now, p["ts"]), min(stop, p["ts"]+3600),
                           pv.get(p["ts"], 0.) if now <= p["ts"] and p["ts"]+3600 <= stop else 0.,
                           p["v"], rate) for p in day.get("price", []) if now < p["ts"]+3600 and p["ts"] < stop)
    # No inferred actuator or delivery capability from a nominal tank size,
    # household COP, aggregate heat-loss fit or a planned temperature alone.
    model = delivery if delivery and delivery.frame == frame else Delivery(frame, (), None, 0, 0, frozenset())
    return Horizon(frame, items, windows, tank, model.options, model.space, False, fresh, bool(pv),
                   not (day.get("house") or {}).get("cap"), model.rest_s, model.min_run_s,
                   blocked_starts=model.blocked_starts)


def opportunities(hass: HomeAssistant, cycles: dict[str, State], cycle: State,
                  items: tuple[FeatureCopy, ...], *, battery_clear: bool, solar_clear: bool,
                  price_clear: bool) -> dict[str, Opportunity]:
    from .blueprint_support import _num
    from .native_decisions import finite
    from .planner_automation import _target, _TARGET_ROLES

    auto = cycle.attributes["automation"]
    controls = cycle.attributes.get("controls") or {}
    result = {}
    for item in items:
        if item.feature not in _TARGET_ROLES or not item.enabled:
            continue
        selected = _target(hass, cycles, cycle, item.feature)
        if selected is None:
            continue
        method, target = selected
        routes = [backend for role, backend, key, _ in _TARGET_ROLES[item.feature]
                  if role == method and (controls.get(backend) or {}).get(key) == target]
        state = hass.states.get(target)
        if len(routes) != 1 or state is None or method not in ("offset", "room"):
            continue
        room = method == "room"
        attrs = state.attributes
        if room and attrs.get("temperature_unit", auto.get("temperature_unit")) != "°C":
            continue
        current = _num(attrs.get("temperature") if room else state.state)
        lo, hi = (comfort._num(attrs.get(k)) for k in (("min_temp", "max_temp") if room else ("min", "max")))
        if current is None or lo is None or hi is None:
            continue
        solar = auto.get("solar_boost") or {}
        price = auto.get("price_shift") or {}
        sun = item.feature == "solar_boost"
        when = (solar.get("boost") if sun else price.get("window")) or {}
        if (not (solar.get("want") is True if sun else price.get("want") in ("preheat", "coast"))
                or not isinstance(when, dict) or not finite(when.get("start"), when.get("end"))
                or when["start"] >= when["end"]):
            continue
        budget_id = (controls.get("p1p2") or {}).get("write_budget")
        budget = hass.states.get(budget_id) if budget_id else None
        available = _num(budget.state) if budget else None
        result[item.instance] = Opportunity(
            routes[0], method, current, lo, hi, when["start"], when["end"],
            "solar" if sun else price["want"], True, solar_clear if sun else price_clear,
            battery_ready=battery_clear, spare_kwh=when.get("window_spare_kwh", 0),
            demand_kwh=when.get("boost_kwh", 0), heat_kwh=when.get("heat_kwh", 0), extra_k=when.get("extra_k", 0),
            bridge_budget=int(available) if available is not None and available.is_integer() else None,
            solar_active=solar.get("want") is True)
    return result
