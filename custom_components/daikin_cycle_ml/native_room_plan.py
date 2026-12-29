"""DCM's own plan for Room start/stop: the inputs, the moment it is made and what it asks now (#1912)."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from homeassistant.core import HomeAssistant

from . import emhass_loop
from .engine import room_compare, room_day, room_night, room_plan
from .engine.day_plan import step_mean
from .engine.heat_dp import carnot_cop
from .engine.native_feature_inventory import FeatureCopy
from .native_profiles import ROOM
from .native_quiet import local_minute

DAY_S = 86400.0
NO_PRICE = 0.25              # without a price DCM still plans fewer starts, a good COP and spare solar power
RULES = ("follow_room_setpoint", "setpoint", "hysteresis", "min_on_minutes", "min_off_minutes", "only_above_turnover",
         "turnover_fallback", "frost_guard", room_night.HOURS.name, room_night.SETPOINT.name, room_day.TARGETS.name)


def room_planned(coordinator: Any, items: tuple[FeatureCopy, ...], now: float) -> str | None:
    """What the plan asks of Room start/stop now, within its own shortest run and rest: the one of EMHASS
    (#1893), else the one of DCM when the user wants it (#1912)."""
    room = next((dict(i.inputs) for i in items if i.feature == ROOM and i.enabled), None)
    if room is None:
        return None
    follows = room.get(room_plan.FOLLOW.name) is True and not room["house_settings"]
    rules = {key: room[key] for key in RULES if key in room} if follows else None
    coordinator.room_rules = rules
    run_s, rest_s = room["min_on_minutes"] * 60, room["min_off_minutes"] * 60
    if asked := emhass_loop.room_plan(coordinator, now, run_s, rest_s):
        return asked
    own = getattr(coordinator, "room_plan", None)
    return room_plan.asks(own, now, run_s, rest_s) if own and own["rules"] == rules else None


def shown(coordinator: Any, now: float, run_s: float, rest_s: float) -> dict[str, Any]:
    """For the card: the plan is DCM's own, and until when this block lasts."""
    if emhass_loop.room_plan(coordinator, now, run_s, rest_s):
        return {}
    return {"own_plan": True, "until": next(b["end"] for b in coordinator.room_plan["blocks"] if b["start"] <= now < b["end"])}


def _since(coordinator: Any, now: float) -> tuple[bool, float]:
    """Whether the heat pump heats the rooms now, and for how many minutes it has or has not."""
    from .coordinator import _open_cycle_from_detector  # pylint: disable=import-outside-toplevel

    cycle = _open_cycle_from_detector(getattr(coordinator, "detector", None))
    if cycle is not None:
        return cycle["mode"] == "heating", (now - cycle["start_ts"]) / 60
    last = getattr(getattr(coordinator, "data", None), "last_record", None) or {}
    end = last.get("end_ts")
    return False, (now - end) / 60 if isinstance(end, (int, float)) else DAY_S / 60


async def async_update(hass: HomeAssistant, coordinator: Any, *, now: float, civil_end: float, house: Mapping[str, Any],
                       prices: Sequence[tuple[float, float | None]], kind: str | None,
                       listed: Sequence[tuple[float, float | None]], export_price: float | None,
                       forecast: Callable[[float, float], float | None], spare: Mapping[float, float]) -> None:
    """Every 15 minutes with the day plan: the own plan while Room start/stop follows it, and what several targets
    a day bring against one target."""
    follows, targets = getattr(coordinator, "room_rules", None), getattr(coordinator, "room_targets", None)
    coordinator.room_plan = coordinator.room_compare = None
    rules = follows or targets
    if not rules:
        return
    until = now + DAY_S
    if kind is None:
        prices = [(now, NO_PRICE)]
    elif kind == "entity" and listed:
        prices = listed
    elif kind == "entity":
        until = min(until, civil_end)        # the price of now says nothing about tomorrow
    running, held = _since(coordinator, now)
    supply, measured = house.get("supply_c"), house.get("cop_at")
    base = house.get("target_c") if rules.get("follow_room_setpoint") else rules["setpoint"]

    def target(at: float, outdoor: float) -> float | None:
        minute = local_minute(at)
        wanted = base if room_day.at(rules, minute) is None else 0.0
        return None if wanted is None else room_night.lowered(rules, float(wanted), minute, outdoor)

    def cop(outdoor: float) -> float:
        found = measured(outdoor) if measured else 0.0
        return min(8.0, max(1.0, found or carnot_cop(supply(outdoor) if supply else 35.0, outdoor)))

    def price_at(a: float, b: float) -> float | None:
        return step_mean(prices, a, b, complete=True)

    def spare_at(at: float) -> float:
        return max(((ts, kw) for ts, kw in spare.items() if ts <= at < ts + 3600.0), default=(0.0, 0.0))[1]

    def compared() -> dict[str, Any] | None:
        fit, stored = house["fit"], house["cooldown"]
        if base is None or not fit.get("published") or not stored.get("published"):
            return None
        slots = []
        for at in (now + k * room_plan.STEP_S for k in range(room_compare.DAY)):
            outside = forecast(at, at + room_plan.STEP_S)
            wanted = None if outside is None else target(at, outside)
            if outside is None or wanted is None:
                return None
            if room_plan.stays_on(rules, outside):
                wanted = float(base)         # heating does not stop now, so a lower target changes nothing
            price = price_at(at, at + room_plan.STEP_S) if kind and at + room_plan.STEP_S <= until else None
            slots.append(room_compare.Slot(outside, wanted, cop(outside), price, spare_at(at)))
        return room_compare.compare(slots, float(base), ua_kw_k=fit["ua_w_k"] / 1000.0, capacity_kwh_k=stored["capacity_kwh_k"],
                                    gains_kw=float(fit.get("gains_w") or 0.0) / 1000.0, max_kw=float(house["hp_max_kw"]), export=export_price)

    def made() -> dict[str, Any] | None:
        return room_plan.build(
            now=now, room_c=house.get("room_c"), target_at=target, fit=house["fit"], cooldown=house["cooldown"],
            price_at=price_at, outdoor_at=forecast, spare_at=spare_at,
            export_price=export_price, cop_at=cop, hp_max_kw=float(house["hp_max_kw"]),
            room={**rules, "running": running, "held_min": held}, until=until)

    if targets:
        coordinator.room_compare = await hass.async_add_executor_job(compared)
    found = await hass.async_add_executor_job(made) if follows else None
    coordinator.room_plan = {**found, "rules": rules} if found else None
