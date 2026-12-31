"""Native service plans for seven roles. No YAML rendering and no implicit device access."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from homeassistant.core import valid_entity_id

from .engine import dhw_move
from .engine.native_feature_advice import Opportunity, comparison, learning_changes
from .engine.native_feature_inventory import FeatureCopy
from .engine.native_heat_plan import Frame, _fresh, curve_difference, pause_stop, room_advice
from .native_decisions import finite, forecast
from .native_profiles import CURVE, GUARD, HOT, MILD, PRICE, ROOM, SCHEDULE, SUN
from .native_quiet import quiet_start

LEGACY_ORDER = (GUARD, HOT, ROOM, MILD, SUN, PRICE, CURVE)
ORDER = (*LEGACY_ORDER, SCHEDULE)
RESTORE = "native.restore_curve"      # resolved to the restore button when it is sent
CURVE_FIELDS = ("low_amb", "high_amb", "low_amb_lwt", "high_amb_lwt")


@dataclass(frozen=True)
class Conditions:
    """Validated inputs supplied by a role adapter. Missing optional evidence closes its route."""
    frame: Frame
    backend: str
    role: str
    targets: tuple[str, ...]
    readings: tuple[Any, ...]
    slot: Opportunity | None = None
    battery_soc: float = 0
    reserve_clear: bool = False
    disinfection_clear: bool = False
    curve_request: str = ""
    split_hybrid: bool = False
    days_since_sync: float = 0
    settled: bool = False
    veto: str = ""
    day: dict[str, Any] = field(default_factory=dict)
    move: dict[str, Any] = field(default_factory=dict)
    sun_missing: bool = False  # #1982: the meters do not show the solar power that a boost needs
    tank_request: str = ""
    boost_limit_c: float | None = None
    restore_schedule: bool = False
    regret: bool = False
    tank_own_c: float | None = None  # what the unit aims for while DCM may hold a target over its curve
    tank_held_c: float | None = None  # the bridge's trusted actual RAM intent, separately from unit confirmation
    stop_only: bool = False  # reviewed room route: DCM ends its own stops, never someone else's


@dataclass(frozen=True)
class Change:
    entity: str
    before: Any
    after: Any
    operation: str
    attribute: str = ""
    undo: str = ""          # returning is an action of its own, not the old value

    def service(self, returning: bool) -> tuple[str, dict[str, Any]]:
        if returning and self.undo:
            return self.undo, {"entity_id": self.entity}
        value = self.before if returning else self.after
        payload: dict[str, Any] = {"entity_id": self.entity}
        if self.attribute:
            payload[self.attribute] = value
            return self.operation, payload
        return self.operation + ".turn_" + value, payload


def tank_change(target: str, wanted: float) -> Change:
    """ESPAltherma holds the target over the unit's curve; its restore gives the curve back (#1581)."""
    return Change(target, -1.0, wanted, "number.set_value", "value", RESTORE)


def stop_prefs(item: FeatureCopy) -> dict[str, Any]:
    """The mild-weather guard stops heating under the same limits as Room start/stop (#1561)."""
    p = dict(item.inputs)
    if item.feature != MILD:
        return p
    return dict(setpoint=p["target_temp"], hysteresis=p["hysteresis"], only_above_turnover=True,
                turnover_fallback=p["turnover_fallback"], min_on_minutes=p["min_hold_minutes"],
                min_off_minutes=p["min_hold_minutes"], frost_guard=min(2, p["turnover_fallback"]))


def _room_method(item: FeatureCopy, state: Conditions) -> str:
    """Only a connection the operator reviewed may use the bridge switch (#1535)."""
    return state.role if state.stop_only and item.instance.startswith("native.") else str(dict(item.inputs)["control_mode"])


def plan(item: FeatureCopy, state: Conditions, now: float) -> tuple[Change, ...]:
    """Resolve the same bounded decisions used by advice into reversible, typed service calls."""
    p = dict(item.inputs)
    f, name = state.frame, item.feature
    targets, values = state.targets, state.readings
    if name == ROOM and state.stop_only and f.paused:
        f = replace(f, protections_clear=True)      # settled heating needs a running compressor (#1644)
    if (state.veto or item.entry != f.entry or f.zone != item.zone or not item.enabled or not targets
            or len(set(targets)) != len(targets) or len(targets) != len(values)
            or not _fresh(replace(f, learning=False) if name == GUARD else f, now)):
        return ()
    if name == GUARD:
        running = frozenset(t for t, v in zip(targets, values, strict=True) if v == "on")
        pause = learning_changes(f, item, now, running=running, paused_here=frozenset(), settled=False)
        return tuple(Change(t, "on", "off", "automation") for t in pause)
    if name == CURVE:
        if (state.backend != "p1p2" or not state.curve_request or not state.split_hybrid
                or not finite(state.days_since_sync) or state.days_since_sync < 7 or not all(t.startswith("number.") for t in targets[:4])):
            return ()
        differences = curve_difference(item, f, now, measured=values[:4], verified=True)
        if not differences:
            return ()
        # Apply the widening bound first, keeping a valid curve at every intermediate point.
        order = [1, 0] if p["low_amb"] >= values[1] else [0, 1]
        order += [3, 2] if p["low_amb_lwt"] < values[3] else [2, 3]
        points = tuple(Change(targets[i], values[i], p[CURVE_FIELDS[i]], "number.set_value", "value")
                     for i in order if CURVE_FIELDS[i] in differences)
        if p["reset_offset"] and values[4] != 0:
            return (*points, Change(targets[4], values[4], 0, "climate.set_temperature", "temperature"))
        return points
    if len(targets) != 1:
        return ()
    target, old = targets[0], values[0]
    if state.tank_own_c is not None and old != -1:
        return ()               # someone already holds a target over the unit's curve
    domain = target.split(".")[0]
    if name == ROOM:
        decision = room_advice(f, (item,), now)
        if decision == "keep_native" and state.stop_only and old in ("heat", "on") and pause_stop(f, p):
            decision = "consider_stop"
        if decision not in ("consider_start", "consider_stop"):
            return ()
        start = decision == "consider_start"
        if start and state.stop_only:
            return ()               # never turn on what DCM did not turn off itself (#1535)
        method = _room_method(item, state)
        if method == "climate" and domain == "climate" and old == ("off" if start else "heat"):
            return (Change(target, old, "heat" if start else "off", "climate.set_hvac_mode", "hvac_mode"),)
        if method == "switch" and domain == "switch" and old == ("off" if start else "on"):
            return (Change(target, old, "on" if start else "off", domain),)
        return ()
    if name in (MILD, SCHEDULE):
        enabled = quiet_start(p, f, now) if "quiet_hours" in p else room_advice(f, (item,), now) == "turnover_risk"
        if enabled and state.stop_only and domain == state.role:
            if domain == "climate" and old == "heat":
                return (Change(target, old, "off", "climate.set_hvac_mode", "hvac_mode"),)
            return (Change(target, old, "off", domain),) if domain == "switch" and old == "on" else ()
        if (enabled and domain == "select"
                and p["method"] in ("quiet_mode", "auto") and old == p["quiet_off_option"]
                and p["quiet_on_option"] != old):
            return (Change(target, old, p["quiet_on_option"], "select.select_option", "option"),)
        return ()
    if name == HOT:
        if not state.reserve_clear or not state.disinfection_clear:
            return ()
        aims = old if state.tank_own_c is None else state.tank_own_c
        if p.get("learned_water"):
            chance = state.slot
            if (not supported(item, state) or not state.tank_request.startswith("tank:learned:")
                    or not chance or not chance.verified or not chance.peak_clear
                    or not chance.start <= now <= min(chance.start + 120, chance.end - 60)
                    or not 45 <= chance.maximum <= 60 or chance.tank_c is None
                    or not 0 <= chance.tank_c < chance.maximum):
                return ()
            if state.role == "target":
                if (not chance.ram_only or chance.current != aims
                        or not 0 < abs(chance.maximum - aims) <= p["boost_k"]):
                    return ()
                if state.tank_own_c is not None:
                    return (tank_change(target, chance.maximum),)
                if domain == "climate":
                    return (Change(target, old, chance.maximum, "climate.set_temperature", "temperature"),)
                return (Change(target, old, chance.maximum, "number.set_value", "value"),)
        if state.tank_request.startswith("tank:oneoff:") and state.role == "target":
            chance = state.slot
            if (not supported(item, state) or not chance or not chance.ram_only or not chance.verified
                    or not chance.peak_clear or chance.current != aims or not chance.start <= now <= chance.end-60
                    or not 0 < chance.maximum-aims <= p["boost_k"] or not 45 <= chance.maximum <= 60
                    or chance.tank_c is None or not 0 <= chance.tank_c < chance.maximum):
                return ()
            if state.tank_own_c is not None:
                return (tank_change(target, chance.maximum),)
            return (Change(target, old, chance.maximum, "number.set_value", "value"),)
        if state.role in ("switch", "performance"):
            chance = state.slot
            if (not supported(item, state) or not state.tank_request or not chance
                    or not chance.verified or not chance.peak_clear or chance.kind != "boost"
                    or (chance.backend, chance.role) != (state.backend, state.role)
                    or not chance.start <= now <= chance.end - 60 or chance.maximum != state.boost_limit_c):
                return ()
            if state.role == "switch" and old == "off":
                return (Change(target, old, "on", "switch"),)
            if state.role == "performance" and old == "heat_pump":
                return (Change(target, old, "performance", "water_heater.set_operation_mode", "operation_mode"),)
            return ()
        if p["strategy"] == "move":
            if state.backend != "onecta" or domain not in ("water_heater", "climate") or not state.move:
                return ()
            result = dhw_move.decide(now=now, **state.move)
            if result.get("want") == "move" and result["entity"] == target and result["move"]["schedules"] == old:
                return (Change(target, old, result["schedules"], "daikin_onecta.set_schedule_data", "schedules"),)
            return ()
    slot = state.slot
    held = name == HOT and state.tank_own_c is not None
    if (not slot or slot.backend != state.backend or slot.role != state.role
            or slot.current != (state.tank_own_c if held else old)
            or (name == SUN and (not finite(state.battery_soc) or state.battery_soc < p["battery_first_soc"]))
            or (name == PRICE and state.day.get("delayed_heat_advice") and not forecast(state.day, now, p))):
        return ()
    at = max(now, slot.start) if name in (SUN, PRICE) else now      # window() decides how early that may be
    requested = comparison(f, item, slot, now, target, at)
    if requested is None:
        return ()
    if held:
        return (tank_change(target, requested),)
    if domain == "number" and slot.role in ("offset", "target"):
        return (Change(target, old, requested, "number.set_value", "value"),)
    if domain == "climate" and (slot.role == "room" or slot.backend == "p1p2"):
        return (Change(target, old, requested, "climate.set_temperature", "temperature"),)
    return ()


def supported(item: FeatureCopy, c: Conditions) -> bool:
    """Reject partial mappings before touching a running original."""
    p = dict(item.inputs)
    targets = c.targets
    if (not targets or len(set(targets)) != len(targets) or len(targets) != len(c.readings)
            or any(t == item.instance or not valid_entity_id(t) for t in targets)):
        return False
    if item.feature == GUARD:
        return c.backend == "ha" and c.role == "pause" and tuple(p["automations"]) == targets
    if item.feature == CURVE:
        return (c.backend == "p1p2" and c.role == "curve" and c.split_hybrid
                and not p["force_unit_type"] and len(targets) == 4 + int(p["reset_offset"])
                and (not p["reset_offset"] or (targets[4].startswith("climate.") and finite(c.readings[4]))) and all(
                    t.startswith("number.") and p[f"fs_1_0{i}"] in ("", t) for i, t in enumerate(targets[:4])))
    target = targets[0]
    if len(targets) != 1 or c.backend not in ("p1p2", "espaltherma_v2", "onecta"):
        return False
    if item.feature == ROOM:
        return (not p["house_settings"] and not p["setpoint_entity"] and p["setpoint_unit"] != "fahrenheit"
                and c.role in ("climate", "switch") and c.role == _room_method(item, c) and target.startswith(c.role+".")
                and p[c.role+"_entity"] in ("", target))
    if item.feature in (MILD, SCHEDULE):
        if item.feature == SCHEDULE and (c.backend != "p1p2" or not c.split_hybrid):
            return False
        if item.feature == MILD and c.stop_only and "quiet_hours" not in p:
            return (not p["house_settings"] and not p["forecast_hold"] and c.role in ("climate", "switch")
                    and p["method"] in ("auto", c.role) and target.startswith(c.role+".")
                    and p["control_entity"] in ("", target))
        return (not p["house_settings"] and not p["forecast_hold"] and c.role == "quiet_mode"
                and p["method"] in ("auto", "quiet_mode") and target.startswith("select.")
                and p["control_entity"] in ("", target) and p["quiet_on_option"] != p["quiet_off_option"])
    if p["peak_limit_kw"] or any(key != "dcm_sensor" and (key, ref) != ("control_entity", target)
                                 for key, ref in item.references):
        return False
    if item.feature == HOT:
        if p["strategy"] == "move":
            return c.backend == "onecta" and c.role == "schedule" and target.startswith("water_heater.")
        return (item.version == "1.1.5" and p["strategy"] == "extra" and p["method"] in ("auto", c.role)
                and (c.backend, c.role, target.split(".")[0]) in {
                    ("p1p2", "target", "climate"),
                    ("espaltherma_v2", "target", "number"), ("p1p2", "switch", "switch"),
                    ("onecta", "performance", "water_heater")})
    return (p["method"] in ("auto", c.role) and (c.backend, c.role, target.split(".")[0]) in
            {("onecta", "offset", "number"), ("onecta", "room", "climate"), ("p1p2", "offset", "climate")})
