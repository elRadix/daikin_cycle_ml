"""DCM's own plan for Room start/stop: the inputs, the moment it is made and what it asks now (#1912)."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from math import inf
from typing import Any, NamedTuple

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import emhass_energy, emhass_loop, plan_tariff_evidence
from .control_ledger import price_source
from .engine import room_compare, room_day, room_night, room_plan
from .engine.day_plan import H, step_mean
from .engine.emhass_plan_compare import _finite
from .engine.heat_dp import carnot_cop
from .engine.native_feature_inventory import FeatureCopy
from .native_profiles import ROOM
from .native_quiet import local_minute

DAY_S = 86400.0
NO_PRICE = 0.25              # without a price DCM still plans fewer starts, a good COP and spare solar power
RULES = ("follow_room_setpoint", "setpoint", "hysteresis", "min_on_minutes", "min_off_minutes", "only_above_turnover",
         "turnover_fallback", "frost_guard", room_night.HOURS.name, room_night.SETPOINT.name, room_night.READY.name, room_day.TARGETS.name)


class Candidate(NamedTuple):
    plan: dict[str, Any] | None
    compared: dict[str, Any] | None
    rules: Mapping[str, Any] | None
    targets: Mapping[str, Any] | None


def source_receipt(hass: HomeAssistant, coordinator: Any, now: float) -> tuple[Any, ...]:
    """Bind the plan to the actual independent price, PV and shared inputs."""
    lines = (getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}
    source = price_source(coordinator)
    export = lines.get("export_price") or {}
    solar = lines.get("solar") or {}
    imp_entity = (source or {}).get("entity")
    # Keep explicit invalid sources invalid rather than letting a shared
    # source silently replace them.
    shares = (source is None or not (export.get("entity") or "number" in export)
              or not solar.get("forecast_entries"))
    return (hass.config.currency, hass.config.time_zone, deepcopy(source), deepcopy(export), deepcopy(solar),
            plan_tariff_evidence.snapshot(hass, imp_entity),
            plan_tariff_evidence.snapshot(hass, export.get("entity")),
            emhass_energy.read(coordinator, now) if shares else None)


def _clear_comparison(coordinator: Any) -> None:
    coordinator.room_compare = None
    coordinator._room_compare_source_receipt = None
    coordinator._room_compare_targets = None
    coordinator._room_compare_as_of = None


def comparison(coordinator: Any, now: float) -> dict[str, Any] | None:
    """No old comparison may be displayed after its settings or source changes."""
    found = getattr(coordinator, "room_compare", None)
    receipt = getattr(coordinator, "_room_compare_source_receipt", None)
    stamp = getattr(coordinator, "_room_compare_as_of", None)
    if found is not None and receipt is not None and (
            stamp is None or not 0 <= now - stamp <= room_plan.MAX_AGE_S
            or receipt != source_receipt(coordinator.hass, coordinator, now)
            or getattr(coordinator, "_room_compare_targets", None) != getattr(coordinator, "room_targets", None)):
        _clear_comparison(coordinator)
        return None
    return found


def commit(coordinator: Any, candidate: Candidate | None, receipt: tuple[Any, ...],
           hass: HomeAssistant, now: float, rolling: Mapping[str, Any]) -> None:
    """Publish only after all async input readers and optimizers have finished."""
    coordinator.room_plan = None
    _clear_comparison(coordinator)
    if candidate is None or receipt != source_receipt(hass, coordinator, now):
        return
    if candidate.plan is not None and candidate.rules == getattr(coordinator, "room_rules", None):
        coordinator.room_plan = {**candidate.plan, "source_receipt": receipt}
    if candidate.compared is not None and candidate.targets == getattr(coordinator, "room_targets", None):
        proof = rolling.get("price_evidence") or {}
        expected = {now + i * H for i in range(24)}
        safe = (proof.get("status") == "confirmed" and proof.get("currency") == hass.config.currency
                and proof.get("cost_status") == "confirmed" and expected <= set(proof.get("verified_price_ts") or ()))
        coordinator.room_compare = {**candidate.compared, "cost": candidate.compared["cost"] if safe else None}
        coordinator._room_compare_source_receipt = receipt
        coordinator._room_compare_targets = candidate.targets
        coordinator._room_compare_as_of = now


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
    if own and "source_receipt" in own and own["source_receipt"] != source_receipt(coordinator.hass, coordinator, now):
        coordinator.room_plan = None
        return None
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
                       forecast: Callable[[float, float], float | None], spare: Mapping[float, float],
                       spare_step: float = H, publish: bool = True) -> Candidate | None:
    """Every 15 minutes with the day plan: the own plan while Room start/stop follows it, and what several targets
    a day bring against one target."""
    follows = deepcopy(getattr(coordinator, "room_rules", None))
    targets = deepcopy(getattr(coordinator, "room_targets", None))
    if not (follows or targets):
        if publish:
            coordinator.room_plan = None
            _clear_comparison(coordinator)
        return None
    until = now + DAY_S
    if kind is None:
        prices = [(now, NO_PRICE)]
    elif kind == "entity" and listed:
        prices = listed
    elif kind == "entity":
        until = min(until, civil_end)        # the price of now says nothing about tomorrow
    running, held = _since(coordinator, now)
    supply, measured = house.get("supply_c"), house.get("cop_at")
    def base_for(rules: Mapping[str, Any]) -> float | None:
        return house.get("target_c") if rules.get("follow_room_setpoint") else rules["setpoint"]

    cold_from: dict[str, float] = {}

    def cold_at(rules: Mapping[str, Any], at: float) -> bool:
        """A night that was or will be too cold stays so until the morning, as in the live control (#1977)."""
        from .native_room_night import cold_scope, cold_since  # pylint: disable=import-outside-toplevel
        scope = cold_scope(dict(rules), at)
        window = room_night.civil_night(rules, at, dt_util.get_default_time_zone())
        if scope is None or window is None:
            return False
        if scope not in cold_from:
            tracker, first = getattr(coordinator, "control", None), max(now, window.start)
            steps = (first + k * room_plan.STEP_S for k in range(int((window.end - first) // room_plan.STEP_S) + 1))
            cold_from[scope] = now if tracker is not None and cold_since(tracker, scope) == 0 else next(
                (step for step in steps if room_night.cold(rules, forecast(step, step + room_plan.STEP_S))), inf)
        return at >= cold_from[scope]

    def target_for(rules: Mapping[str, Any], at: float, outdoor: float) -> float | None:
        minute = local_minute(at)
        wanted = base_for(rules) if room_day.at(rules, minute) is None else 0.0
        from .native_room_night import active_at  # pylint: disable=import-outside-toplevel
        lead = getattr(coordinator, "room_night_lead", 0)
        tracker = getattr(coordinator, "control", None)
        if tracker is not None:
            active = active_at(tracker, dict(rules), at, lead)
        else:
            window = room_night.civil_night(rules, at, dt_util.get_default_time_zone())
            active = window is not None and (rules.get(room_night.READY.name) is not True or at < window.release(lead))
        return None if wanted is None else room_night.lowered(
            rules, float(wanted), minute, outdoor, lead=lead, active=active and not cold_at(rules, at))

    def cop(outdoor: float) -> float:
        found = measured(outdoor) if measured else 0.0
        return min(8.0, max(1.0, found or carnot_cop(supply(outdoor) if supply else 35.0, outdoor)))

    def price_at(a: float, b: float) -> float | None:
        return step_mean(prices, a, b, complete=True)

    spare_points: dict[float, float | None] = {}
    for ts, kw in sorted(spare.items()):
        spare_points[ts] = kw
        spare_points[ts + spare_step] = None
    spare_steps = sorted(spare_points.items())

    def spare_at(at: float) -> float:
        return step_mean(spare_steps, at, at + room_plan.STEP_S, complete=True) or 0.0

    def compared() -> dict[str, Any] | None:
        fit, stored = house["fit"], house["cooldown"]
        assert targets is not None
        base = base_for(targets)
        ua, capacity = fit.get("ua_w_k"), stored.get("capacity_kwh_k")
        gains, maximum = fit.get("gains_w", 0.0), house.get("hp_max_kw")
        if (base is None or not fit.get("published") or not stored.get("published")
                or not _finite(ua) or not _finite(capacity) or not _finite(gains) or not _finite(maximum)):
            return None
        slots = []
        for at in (now + k * room_plan.STEP_S for k in range(room_compare.DAY)):
            outside = forecast(at, at + room_plan.STEP_S)
            wanted = None if outside is None else target_for(targets, at, outside)
            if outside is None or wanted is None:
                return None
            if room_plan.stays_on(targets, outside):
                wanted = float(base)         # heating does not stop now, so a lower target changes nothing
            price = price_at(at, at + room_plan.STEP_S) if kind and at + room_plan.STEP_S <= until else None
            slots.append(room_compare.Slot(outside, wanted, cop(outside), price, spare_at(at)))
        return room_compare.compare(slots, float(base), ua_kw_k=ua / 1000.0, capacity_kwh_k=capacity,
                                    gains_kw=gains / 1000.0, max_kw=maximum, export=export_price)

    def made() -> dict[str, Any] | None:
        assert follows is not None
        return room_plan.build(
            now=now, room_c=house.get("room_c"), target_at=lambda at, outside: target_for(follows, at, outside), fit=house["fit"], cooldown=house["cooldown"],
            price_at=price_at, outdoor_at=forecast, spare_at=spare_at,
            export_price=export_price, cop_at=cop, hp_max_kw=float(house["hp_max_kw"]),
            room={**follows, "running": running, "held_min": held}, until=until)

    result = await hass.async_add_executor_job(compared) if targets else None
    found = await hass.async_add_executor_job(made) if follows else None
    candidate = Candidate({**found, "rules": follows} if found else None, result, follows, targets)
    if publish:
        coordinator.room_plan = candidate.plan
        _clear_comparison(coordinator)
        coordinator.room_compare = result
    return candidate
