"""Resolve main-zone HA channels and planner windows. No authorization from entity names."""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from typing import Any

from homeassistant.components.water_heater import WaterHeaterEntityFeature
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import dhw_reserve, emhass_loop, native_schedule, native_space, native_tank_curve, solar_now
from .const import DOMAIN
from .engine import dhw_advice, dhw_boost, dhw_comfort, dhw_move
from .engine.dhw_tank import may_heat_to
from .engine.native_feature_advice import Opportunity
from .engine.native_feature_inventory import FeatureCopy
from .engine.native_heat_plan import Frame, room_target
from .engine.p1p2_writes import supports_native
from .engine.room_pause import Learned
from .native_actions import Conditions, stop_prefs
from .native_decisions import (
    defrost_delay,
    degraded_signal,
    finite,
    fits_limit,
    forecast,
    idle_room,
    rolling_priority,
    water_frame,
)
from .native_journal import digest, encode
from .native_liveness import current
from .native_ownership import shared_device
from .native_prediction import defer
from .native_profiles import (
    BACKENDS,
    CURVE,
    GUARD,
    HOT,
    MILD,
    PRICE,
    ROOM,
    SCHEDULE,
    SUN,
    automatic,
    curve_channels,
    identity,
    ranked,
)
from .native_provider import Blocked, require
from .native_quiet import local_minute
from .native_room_plan import room_planned
from .native_suitability import quiet
from .native_unit import same_source
from .temperature_sensor import celsius_temperature_action

ASK_AHEAD_S = 3600          # a planned window is prepared, and asked about, this long before it starts (#1847)
MOVE_AHEAD_S = 3 * 3600      # a hot-water reheat is moved at most this long before it runs


@dataclass(frozen=True)
class Route:
    backend: str
    role: str
    targets: tuple[str, ...]
    sensors: tuple[str, ...]
    budget: str
    binding: str
    reviewed: bool = False
    receipt_binding: str = ""
    # The fingerprint this route had when it still contained the sensors of that moment.
    former: str = field(default="", compare=False)


def _fingerprint(item: FeatureCopy, stable: list[Any], former: list[Any]) -> tuple[str, str]:
    """A native consent names the unit, not the sensors that happen to answer now.

    Every live sensor is still checked against that unit on each scan. An imported
    blueprint keeps its original fingerprint."""
    old = digest(encode(former))
    return (digest(encode(stable)), old) if item.instance.startswith("native.") else (old, "")


def _pinned(hass: HomeAssistant, route: Route | None, pinned: str) -> Route | None:
    """The route when it is exactly the one that was consented to, under its consented name."""
    if not route or not pinned or route.binding == pinned:
        return route if route and pinned else None
    if not route.former:
        return None
    # An older consent is recognised once with all its sensors, then a silent sensor no longer drops it.
    known = hass.data.setdefault(DOMAIN + "_route_consents", {})
    if route.former == pinned:
        known[pinned] = route.binding
    return replace(route, binding=pinned) if known.get(pinned) == route.binding else None


_HEAT_WRITES = frozenset({("onecta", "offset", "number"), ("onecta", "room", "climate"),
                          ("p1p2", "offset", "climate")})
# Functions that may use an operator-reviewed connection of another controller.
_ALTERNATES = (SUN, PRICE, HOT, ROOM)
_FALLBACK_ERRORS = frozenset({"ambiguous_target", "missing_target", "device_mismatch", "missing_or_ambiguous_feedback", "missing_budget"})


def _implemented(feature: str, backend: str, role: str, entity: str) -> bool:
    """Only equivalents of the requested operation may be candidates."""
    domain = entity.partition(".")[0]
    if feature == ROOM:
        return role == domain == "climate"
    if feature in (MILD, SCHEDULE):
        return backend == "p1p2" and role == "quiet_mode" and domain == "select"
    return (backend, role, domain) in _HEAT_WRITES


def channels(item: FeatureCopy, cycle: State, coordinator: Any) -> tuple[str, str, tuple[str, ...]]:
    p, name = dict(item.inputs), item.feature
    controls = cycle.attributes["controls"]
    if name == GUARD:
        return "ha", "pause", tuple(p["automations"])
    if name == CURVE:
        extra = ((controls.get("p1p2") or {}).get("lwt_offset", ""),) if p["reset_offset"] else ()
        return "p1p2", "curve", curve_channels(cycle) + extra
    if name == HOT:
        if p["strategy"] == "move":
            schedules = dhw_move.entity_schedules(coordinator.dhw_tank.schedule_raw)
            require(schedules, "schedule_unavailable")
            assert schedules
            require(p.get("backend", "auto") in ("auto", "onecta")
                    and p.get("control_entity", "") in ("", schedules[0]), "ambiguous_target")
            return "onecta", "schedule", (schedules[0],)
        choices = [(backend, method, (entity,)) for backend, method, key in (
            ("p1p2", "switch", "dhw_boost"), ("espaltherma_v2", "target", "dhw_target"),
            ("onecta", "performance", "dhw"))
            if p["method"] in ("auto", method) and p.get("backend", "auto") in ("auto", backend)
            and (entity := (controls.get(backend) or {}).get(key))
            and p.get("control_entity", "") in ("", entity)
            and entity.partition(".")[0] == {"switch": "switch", "target": "number",
                                               "performance": "water_heater"}[method]]
        # The legacy Auto path can already own an ESP boost switch. There
        # is no equivalent native port for that switch; do not silently
        # migrate that schedule onto Onecta.
        require(len(choices) == 1 and not (p["method"] == "auto" and not p.get("control_entity")
                and choices[0][1] == "performance" and (controls.get("espaltherma_v2") or {}).get("dhw_boost")),
                "ambiguous_target")
        return choices[0]
    roles = {"offset": "lwt_offset", "room": "room_climate"}
    if name == ROOM:
        # Stock mode_altherma_on is global power, never a room actuator.
        roles = {"climate": "room_climate"}
    if name in (MILD, SCHEDULE):
        roles = {"quiet_mode": "quiet_mode"}
    method = p.get("control_mode", p.get("method"))
    choices = [(backend, role, (mapping[key],)) for backend, mapping in controls.items()
               if backend in ("onecta", "p1p2", "espaltherma_v2") and isinstance(mapping, dict)
               for role, key in roles.items() if mapping.get(key) and method in ("auto", role)
               and p.get("backend", "auto") in ("auto", backend)
               and p.get(role+"_entity", "") in ("", mapping[key])
               and p.get("control_entity", "") in ("", mapping[key])
               and _implemented(name, backend, role, mapping[key])]
    require(choices or name != ROOM, "missing_target")
    require(len(choices) == 1, "ambiguous_target")
    return choices[0]


def bind(hass: HomeAssistant, entry: Any, cycle: State, item: FeatureCopy, scope: str,
         coordinator: Any, local: set[str], *, pinned: str = "", allow_alternate: bool = True) -> Route:
    """Choose a route before enrollment; an issued mandate must keep its exact binding."""
    if _stops_heating(entry, item, cycle):
        return _heating_stop(hass, entry, cycle, item, scope, coordinator, pinned)
    if not item.instance.startswith("native.") or item.feature not in _ALTERNATES or not allow_alternate:
        only = _bind(hass, entry, cycle, item, scope, coordinator, local)
        if not pinned:
            return only
        kept = _pinned(hass, only, pinned)
        require(kept, "binding_changed")
        assert kept
        return kept
    primary: Route | None = None
    failure: Blocked | None = None
    try:
        primary = _bind(hass, entry, cycle, item, scope, coordinator, local)
    except Blocked as error:
        if pinned and (direct := _direct(hass, entry, cycle, item, scope, coordinator, local, pinned)):
            return direct  # a broken P1/P2 review never moves an existing mandate (#1464)
        # Only missing/unsupported routes may be replaced; ownership and source failures are not bypassed.
        if str(error) not in _FALLBACK_ERRORS:
            raise
        failure = error
    if kept := _pinned(hass, primary, pinned):
        return kept
    if pinned and primary is not None and primary.reviewed:
        # A mandate issued before the P1/P2 review keeps its original
        # installation-scoped route; the review must not re-route it (#1464).
        if direct := _direct(hass, entry, cycle, item, scope, coordinator, local, pinned):
            return direct
    candidates = [primary] if primary and not pinned and available(hass, primary, item) else []
    # Discovery can contain more than one backend. Restrict each probe to
    # one adapter and repeat the same ownership, identity and feedback checks.
    for direct in scoped_choices(hass, entry, cycle, item, scope, coordinator, local):
        if kept := _pinned(hass, direct, pinned):
            return kept
        if not pinned and available(hass, direct, item):
            candidates.append(direct)
    for backend, operation, role in alternate_choices(item):
        try:
            # A pinned mandate needs the same route, not a fresh readback:
            # a stale Onecta poll must not read as binding_changed (#1464).
            alternate = _alternate(hass, entry, cycle, item, scope, coordinator, backend, operation, role,
                                   live=not pinned)
        except Blocked as error:
            if item.feature == ROOM:
                failure = error         # the saved connection explains more than "no control"
            continue
        if kept := _pinned(hass, alternate, pinned):
            return kept
        if alternate and not pinned and available(hass, alternate, item):
            candidates.append(alternate)
        elif alternate and item.feature == ROOM:
            failure = Blocked(route_reason(hass, alternate, item) or "binding_changed")
    if candidates:
        return min(candidates, key=lambda route: rank(item, route.backend, route.role))
    require(not pinned, "binding_changed")
    if primary:
        return primary  # expose the actual blocker; never erase the original discovery
    assert failure
    if str(failure) == "device_mismatch" and _connectable(hass, entry, item):
        raise Blocked("review_required")    # nothing changed: it was never connected
    if str(failure) == "device_mismatch" and item.feature == HOT and dict(item.inputs).get("strategy") == "move":
        raise Blocked("schedule_unconfirmed")   # no sensor here reports the Onecta schedule back
    raise failure


def rank(item: FeatureCopy, backend: str, role: str) -> tuple[int, int]:
    """Which route comes first. Automatic hot water prefers a temperature: a boost can use the backup heater."""
    prefs = dict(item.inputs)
    boost = item.feature == HOT and role in ("switch", "performance") and automatic(prefs)
    return int(boost), ranked(item.feature, prefs).index(backend)


def _stops_heating(entry: Any, item: FeatureCopy, cycle: State) -> bool:
    """The mild-weather guard of a unit without a usable quiet mode turns space heating off and on (#1561)."""
    return (item.feature == MILD and item.instance.startswith("native.")
            and "quiet_hours" not in dict(item.inputs)
            # A hybrid that is only connected through Onecta has no quiet mode control either.
            and not (quiet(entry) and (cycle.attributes["controls"].get("p1p2") or {}).get("quiet_mode")))


def _heating_stop(hass: HomeAssistant, entry: Any, cycle: State, item: FeatureCopy, scope: str,
                  coordinator: Any, pinned: str) -> Route:
    """The best saved heating on/off connection. Quiet mode is never tried on this unit."""
    failure, found = Blocked("missing_target"), []
    for backend, operation, role in alternate_choices(item):
        try:
            route = _alternate(hass, entry, cycle, item, scope, coordinator, backend, operation, role, live=not pinned)
        except Blocked as error:
            failure = error
            continue
        if kept := _pinned(hass, route, pinned):
            return kept
        if route and not pinned:
            if reason := route_reason(hass, route, item):
                failure = Blocked(reason)
            else:
                found.append(route)
    if found:
        return found[0]
    require(not pinned, "binding_changed")
    if str(failure) == "missing_target" and _connectable(hass, entry, item):
        raise Blocked("review_required")
    raise failure


def _connectable(hass: HomeAssistant, entry: Any, item: FeatureCopy) -> bool:
    """Does this heat pump have a control for the function that only needs connecting?"""
    from .native_pairing import review_candidates

    choices = [(backend, operation) for backend, operation, _ in alternate_choices(item)]
    if item.feature in (SUN, PRICE) and dict(item.inputs).get("backend", "auto") in ("auto", "p1p2"):
        choices.append(("p1p2", "heating_offset"))
    return any(row["selectable"] for backend, operation in choices
               for row in review_candidates(hass, entry, f"{backend}-{operation}"))


def scoped_choices(hass: HomeAssistant, entry: Any, cycle: State, item: FeatureCopy, scope: str,
                   coordinator: Any, local: set[str]) -> list[Route]:
    prefs = dict(item.inputs)
    if prefs.get("backend", "auto") != "auto" or prefs.get("strategy") == "move":
        return []
    controls = cycle.attributes["controls"]
    routes = []
    for adapter in ranked(item.feature, prefs):
        if not controls.get(adapter):
            continue
        narrowed = replace(item, inputs=tuple({**prefs, "backend": adapter}.items()))
        try:
            routes.append(_bind(hass, entry, cycle, narrowed, scope, coordinator, local, reviewed=False))
        except Blocked as error:
            if str(error) not in _FALLBACK_ERRORS:
                raise
    return routes


def _direct(hass: HomeAssistant, entry: Any, cycle: State, item: FeatureCopy, scope: str,
            coordinator: Any, local: set[str], pinned: str) -> Route | None:
    """The installation-scoped route, only when it is exactly the pinned one."""
    try:
        direct = _bind(hass, entry, cycle, item, scope, coordinator, local, reviewed=False)
    except Blocked:
        return None
    return _pinned(hass, direct, pinned)


def alternate_choices(item: FeatureCopy) -> tuple[tuple[str, str, str], ...]:
    """The same equivalent operation candidates used by selection and diagnostics."""
    prefs = dict(item.inputs)
    choices: tuple[tuple[str, str, str], ...]
    if item.feature in (SUN, PRICE):
        choices = (("onecta", "heating_offset", "offset"),)
    elif item.feature in (ROOM, MILD):
        choices = (("onecta", "space_heating", "climate"), ("p1p2", "space_heating", "switch"))
    elif item.feature == HOT and prefs.get("strategy") == "move":
        choices = (("onecta", "hot_water_schedule", "schedule"),)
    elif item.feature == HOT and prefs.get("strategy") == "extra":
        choices = (("p1p2", "hot_water_target", "target"), ("p1p2", "hot_water_boost", "switch"),
                   ("onecta", "hot_water_boost", "performance"), ("espaltherma_v2", "hot_water_target", "target"))
    else:
        return ()
    return tuple((backend, operation, role) for backend, operation, role in choices
                 if prefs.get("backend", "auto") in ("auto", backend)
                 and prefs.get("method", "auto") in ("auto", role))


def route_options(hass: HomeAssistant, entry: Any, cycle: State, item: FeatureCopy, scope: str,
                  coordinator: Any, local: set[str], *, pinned: bool) -> list[dict[str, str]]:
    """Read-only commissioning diagnostics: candidate readiness is not write authority."""
    stops = _stops_heating(entry, item, cycle)
    if not item.instance.startswith("native.") or (item.feature not in _ALTERNATES and not stops):
        return []
    rows = []
    try:
        require(not stops, "missing_target")
        primary = _bind(hass, entry, cycle, item, scope, coordinator, local)
        rows.append(dict(backend=primary.backend, operation=primary.role, reason=route_reason(hass, primary, item)))
    except Blocked as error:
        rows.append(dict(backend=str(dict(item.inputs).get("backend", "auto")), operation="primary", reason=str(error)))
        if str(error) not in _FALLBACK_ERRORS:
            return rows  # mirror selection: do not advertise a bypass of ownership/source failures
    for direct in () if stops else scoped_choices(hass, entry, cycle, item, scope, coordinator, local):
        candidate = dict(backend=direct.backend, operation=direct.role, reason=route_reason(hass, direct, item))
        if candidate not in rows:
            rows.append(candidate)
    for backend, operation, role in alternate_choices(item):
        try:
            alternate = _alternate(hass, entry, cycle, item, scope, coordinator, backend, operation, role)
            reason = ("binding_pinned" if pinned else route_reason(hass, alternate, item)) if alternate else "review_required"
        except Blocked as error:
            reason = str(error)
        rows.append(dict(backend=backend, operation=role, reason=reason))
    return sorted(rows, key=lambda row: rank(item, row["backend"], row["operation"])
                  if row["backend"] in BACKENDS else (-1, -1))


def _alternate(hass: HomeAssistant, entry: Any, cycle: State, item: FeatureCopy, scope: str,
               coordinator: Any, backend: str, operation: str, role: str, *, live: bool = True) -> Route | None:
    from .native_pairing import reviewed_alternate

    pair = reviewed_alternate(hass, entry, backend, operation, live=live)
    if pair is None:
        return None
    prefs = dict(item.inputs)
    target, sensor = pair["target"], pair["feedback"]
    if role == "schedule":
        require(channels(item, cycle, coordinator)[2] == (target,), "schedule_unavailable")
    require(prefs.get("control_entity", "") in ("", target)
            and prefs.get(role + "_entity", "") in ("", target), "ambiguous_target")
    require(item.entry == entry.entry_id == cycle.attributes["configured_entry_id"]
            and item.zone == "main" and prefs["dcm_sensor"] == cycle.entity_id, "cycle_mismatch")
    linked = [identity(hass, ref) for ref in sorted(getattr(coordinator.data, "source_entity_ids", ()) or ())]
    require(all(same_source(hass, entry, row, tuple(pair["origin"])) for row in linked), "ambiguous_source")
    refs = [identity(hass, ref) for ref in (cycle.entity_id, *(v for _, v in item.references))]
    require(all(refs), "unverified_reference")
    head = [entry.entry_id, item.zone, scope, item.instance, pair["binding"]]
    binding, former = _fingerprint(item, [*head, refs], [*head, linked, refs])
    return Route(backend, role, (target,), (sensor,), pair.get("budget", ""), binding, True, former=former)


def route_reason(hass: HomeAssistant, route: Route, item: FeatureCopy) -> str:
    """Discovery blocker only: independent qualification and enrollment still follow."""
    try:
        now = time.time()
        observe(hass, route, now)
        if route.role == "target" and route.backend == "espaltherma_v2":
            target = hass.states.get(route.targets[0])
            if native_tank_curve.holds(hass, route):
                require(not (why := native_tank_curve.reason(target)), why)
            require(target and target.attributes.get("ram_only") is True, "ram_target_unverified")
        if route.role == "target" and route.backend == "p1p2":
            from .native_p1p2 import tank_on_curve

            entry = hass.config_entries.async_get_entry(item.entry)
            require(not (entry and tank_on_curve(hass, entry, route.targets[0])), "tank_weather_dependent")
        if route.budget:
            budget = float(route_budget(hass, route, now))
            require(budget.is_integer() and 0 <= budget <= 100 and
                    budget >= 2 * len(route.targets) + int(dict(item.inputs).get("min_write_budget", 0)), "not_ready")
    except Blocked as error:
        return str(error)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return "incomplete_evidence"
    return ""


def available(hass: HomeAssistant, route: Route, item: FeatureCopy) -> bool:
    return not route_reason(hass, route, item)


def _bind(hass: HomeAssistant, entry: Any, cycle: State, item: FeatureCopy, scope: str,
          coordinator: Any, local: set[str], *, reviewed: bool = True) -> Route:
    # Only independently configured native heating-offset functions may
    # use a confirmed alternative. Never broaden imported blueprint controls.
    if item.instance.startswith("native.") and item.feature in (SUN, PRICE):
        from .native_pairing import reviewed_p1p2

        prefs = dict(item.inputs)
        # A review only adds a candidate. A function configured for another
        # backend, method or entity keeps its own route (#1464).
        wanted = reviewed and prefs.get("backend", "auto") in ("auto", "p1p2") and prefs.get("method") in ("auto", "offset")
        pair = reviewed_p1p2(hass, entry) if wanted else None
        if pair is not None and (prefs.get("offset_entity", "") in ("", pair.target)
                                 and prefs.get("control_entity", "") in ("", pair.target)):
            require(item.entry == entry.entry_id == cycle.attributes["configured_entry_id"]
                    and item.zone == "main" and prefs["dcm_sensor"] == cycle.entity_id, "cycle_mismatch")
            sources = getattr(coordinator.data, "source_entity_ids", ()) or ()
            linked = [identity(hass, ref) for ref in sorted(sources)]
            require(all(same_source(hass, entry, row, pair.origin) for row in linked), "ambiguous_source")
            refs = [identity(hass, ref) for ref in (cycle.entity_id, *(v for _, v in item.references))]
            require(all(refs), "unverified_reference")
            head = [entry.entry_id, item.zone, scope, item.instance, pair.binding]
            binding, former = _fingerprint(item, [*head, refs], [*head, linked, refs])
            return Route("p1p2", "offset", (pair.target,), (pair.feedback,), pair.budget, binding, True, pair.binding, former)
    backend, role, targets = channels(item, cycle, coordinator)
    if backend == "p1p2" and role in ("curve", "quiet_mode"):
        capability = "field_settings" if role == "curve" else "quiet_mode"
        model = {**entry.data, **getattr(entry, "options", {})}.get("model")
        require(supports_native(model, capability), "p1p2_capability_unverified")
    require(dict(item.inputs)["dcm_sensor"] == cycle.entity_id, "cycle_mismatch")
    require(item.entry == entry.entry_id == cycle.attributes["configured_entry_id"] and item.zone == "main"
            and targets and all(targets) and len(set(targets)) == len(targets), "invalid_binding")
    bridge = cycle.attributes["controls"].get("p1p2") or {}
    budget = bridge.get("write_budget", "") if backend == "p1p2" else ""
    source = (entry.data.get("p1p2_map") or {}).get("lw_setpoint") or entry.data.get("source_sensor")
    sources = getattr(coordinator.data, "source_entity_ids", ()) or ()
    configured = bool(source)
    source = source or next(iter(sources), "")
    origin = identity(hass, source) if source else None
    require(origin and origin[4] and origin[5], "missing_source")
    assert origin
    require(not shared_device(hass, entry.entry_id, origin[5]), "competing_owner")
    linked = [identity(hass, ref) for ref in sorted(sources)]
    require(all(same_source(hass, entry, row, (origin[5], origin[4])) for row in linked), "ambiguous_source")
    registry = er.async_get(hass)
    sensors: list[str] = []
    if backend == "ha":
        require(set(targets) <= local and all(t.startswith("automation.") for t in targets), "foreign_automation")
        sensors.extend(targets)
    else:
        require(backend != "p1p2" or budget, "missing_budget")
        for target in targets:
            endpoint = identity(hass, target)
            require(endpoint and endpoint[3:] == origin[3:] and
                    endpoint[3] == ("daikin_onecta" if backend == "onecta" else "mqtt"), "device_mismatch")
            assert endpoint
            matches = [r.entity_id for r in er.async_entries_for_device(registry, endpoint[5])
                       if r.domain == "sensor" and r.config_entry_id == endpoint[4] and r.platform == endpoint[3]
                       and (r.unique_id == endpoint[2] + "_feedback" or
                            (backend == "p1p2" and item.feature not in (ROOM, HOT)
                             and r.entity_id == "sensor." + target.split(".")[1]) or
                            (backend == "onecta" and role == "offset" and
                             r.translation_key in ("leaving_water_offset", "leaving_water_offset_feedback")))]
            if not matches and item.feature == HOT and (backend, role) == ("espaltherma_v2", "target"):
                matches = native_tank_curve.reading(hass, target)
            require(len(matches) == 1 and matches[0] != source, "missing_or_ambiguous_feedback")
            sensors.append(matches[0])
    if budget:
        owner = identity(hass, budget)
        # The groups of one bridge: this control can be connected, but not without a review.
        require(not owner or owner[3:] == origin[3:] or not same_source(hass, entry, owner, (origin[5], origin[4])),
                "device_mismatch")
        require(owner and owner[3:] == origin[3:], "foreign_budget")
    refs = [identity(hass, t) for t in (cycle.entity_id, *targets, *sensors, *(v for _, v in item.references))]
    require(all(refs) and len(set(sensors)) == len(targets), "unverified_reference")
    head = [entry.entry_id, item.zone, scope, item.instance]
    tail = [backend, role, refs, identity(hass, budget) if budget else None]
    # Without a chosen source sensor the first live one stands in: its device counts, not its name.
    binding, former = _fingerprint(item, [*head, origin if configured else origin[3:], *tail],
                                   [*head, origin, linked, *tail])
    return Route(backend, role, targets, tuple(sensors), budget, binding, former=former)


def fresh(hass: HomeAssistant, entity: str, now: float) -> State:
    return current(hass, entity, now)[0]


def raw_observation(hass: HomeAssistant, route: Route, now: float) -> Any:
    """Only an explicitly reviewed main-zone offset may use the live receiver."""
    if route.receipt_binding:
        from .native_p1p2_receipts import observation

        require(route.reviewed and route.backend == "p1p2" and route.role == "offset"
                and len(route.targets) == len(route.sensors) == 1, "p1p2_receipt_binding_changed")
        raw = observation(hass, route.receipt_binding, route.targets[0], route.sensors[0], route.budget, now)
        require(raw is not None, "p1p2_receipt_unavailable")
        return raw
    return None


def route_budget(hass: HomeAssistant, route: Route, now: float) -> str | int:
    raw = raw_observation(hass, route, now)
    return raw.budget.value if raw is not None else fresh(hass, route.budget, now).state


def observe(hass: HomeAssistant, route: Route, now: float) -> tuple[tuple[Any, ...], float]:
    if (raw := raw_observation(hass, route, now)) is not None:
        return (float(raw.offset.value),), raw.offset.measured
    if native_tank_curve.holds(hass, route):
        return native_tank_curve.observe(hass, route.targets[0], route.sensors[0], now)
    if route.role == "schedule" and route.sensors[0].startswith("select."):
        return native_schedule.observe(hass, route.targets[0], route.sensors[0], now)
    values: list[Any] = []
    times = []
    for target, sensor in zip(route.targets, route.sensors, strict=True):
        row = er.async_get(hass).async_get(sensor) if route.reviewed else None
        space = native_space.is_reading(row) and route.role in ("climate", "switch")
        feedback: State | None
        if route.role == "pause":
            feedback = hass.states.get(sensor)
            seen = feedback.last_reported.timestamp() if feedback else 0.0
        else:
            feedback, seen = current(hass, sensor, now)
        require(feedback and (route.role != "pause" or feedback.state in ("on", "off")), "invalid_readback")
        assert feedback
        state = hass.states.get(target)
        if route.reviewed and route.backend == "p1p2" and route.role == "offset":
            from .native_p1p2 import live_offset

            state = live_offset(hass, target)
        require(state and state.state not in ("unknown", "unavailable"), "target_offline")
        assert state
        times.append(seen)
        if route.backend == "p1p2" and route.role == "target":
            require(state.state == "heat" and state.attributes.get("target_temp_step") == 1
                    and state.attributes.get("ram_only") is not False
                    and celsius_temperature_action(hass, state)
                    and not state.attributes.get("assumed_state"), "unsupported_operation")
        if route.role == "performance":
            modes = state.attributes.get("operation_list")
            features = state.attributes.get("supported_features")
            require(isinstance(features, int) and features & WaterHeaterEntityFeature.OPERATION_MODE
                    and isinstance(modes, (list, tuple)) and "heat_pump" in modes
                    and "performance" in modes, "unsupported_operation")
        if route.role == "schedule":
            value: Any = feedback.attributes["schedules"]
            require(not route.reviewed or bool(value and value == state.attributes.get("schedules")), "feedback_disagrees")
        elif space:
            wanted = {"climate": {"heat": "on", "off": "off"}, "switch": {"on": "on", "off": "off"}}[route.role]
            require(state.state in wanted and not state.attributes.get("assumed_state"), "unsupported_operation")
            assert row
            require(wanted[state.state] == native_space.heating(hass, row, feedback, now), "feedback_disagrees")
            value = state.state
        elif route.role in ("switch", "performance") and (sensor.startswith("binary_sensor.") or native_space.is_combined(row)):
            value = native_space.bit(feedback, native_space.BOOST_LABEL) if native_space.is_combined(row) else feedback.state
            require(value in ("on", "off"), "invalid_readback")
            value = {"on": "performance", "off": "heat_pump"}[value] if route.role == "performance" else value
            require(value == state.state, "feedback_disagrees")
        elif route.role in ("offset", "room", "target", "curve"):
            offset = route.role == "offset" or (route.role == "curve" and target.startswith("climate."))
            unit = feedback.attributes.get("unit_of_measurement")
            value = float(feedback.state)
            actual = state.attributes["temperature"] if target.startswith("climate.") else state.state
            # P1P2MQTT labels its canonical deviation sensor °C. Only that
            # exact verified delta channel is equivalent to K; never accept an
            # arbitrary absolute-temperature sensor or alternate unit.
            delta_alias = False
            if offset and route.backend in ("p1p2", "onecta") and unit == "°C":
                from .native_p1p2 import celsius_delta, is_deviation

                delta_alias = (celsius_delta(hass, target, sensor) if route.backend == "p1p2" else
                               route.reviewed and is_deviation(hass, er.async_get(hass).async_get(sensor)))
            require((unit == ("K" if offset else "°C") or delta_alias)
                    and finite(value) and value == float(actual), "feedback_disagrees")
        else:
            value = feedback.state
            require(value == state.state, "feedback_disagrees")
        values.append(value)
    return tuple(values), min(times)


def tank_grid(target: State, *, number_step: int | None = None) -> tuple[Any, Any, Any]:
    """Only legacy numeric EMHASS targets may use an implicit one-degree step."""
    attrs = target.attributes
    if target.domain == "climate":
        return attrs.get("min_temp"), attrs.get("max_temp"), attrs.get("target_temp_step")
    return attrs.get("min"), attrs.get("max"), attrs.get("step", number_step if target.domain == "number" else None)


def _learned_window(item: FeatureCopy, c: Conditions, target: State, now: float, budget: int,
                    usage: dict[str, Any], peak: bool) -> Conditions:
    """Bind the recommendation to one native mandate and its actual device grid."""
    water = usage["comfort_plan"]
    slot = water.get("learned_window") or {}
    start: Any = slot.get("start_ts")
    end: Any = slot.get("end_ts")
    desired: Any = slot.get("target_c")
    temp: Any = water.get("tank_c")
    blocked = replace(c, veto="dhw_demand_unverified", reserve_clear=False, slot=None)
    if (item.instance != "native." + HOT or not c.disinfection_clear
            or not finite(start, end, desired, temp, slot.get("as_of"), slot.get("reheat_ts"), usage.get("hp_max_tank_c"))
            or not (0 <= now - slot["as_of"] <= 120 and start <= now < end <= start + 3600
                    and 0 <= temp < desired <= min(60, usage["hp_max_tank_c"]) and desired >= 45)
            or (usage.get("extra_boost") or {}).get("state") in ("scheduled", "active")):
        return blocked
    # Once the schedule rolls forward, "low" may refer to a draw AFTER
    # the current run. Preserve its identity only for verified readback.
    # reserve_clear remains false, so this cannot authorize a new action.
    held = {"target": desired, "switch": "on", "performance": "performance"}.get(c.role)
    if slot.get("hold_only") and c.readings != (held,):
        return blocked
    if not c.reserve_clear:
        sample = water.get("tank_sample_ts")
        until = water.get("until_ts")
        if (not peak or not finite(sample, until) or not 0 <= now - sample <= 120
                or water.get("heating") is not True or water.get("status") != "low"
                or until < end or c.readings != (held,)):
            return blocked
    if c.role == "target":
        low, high, step = tank_grid(target)
        current = c.readings[0]
        if c.tank_own_c is not None:
            current, high = c.tank_own_c, min(high, native_tank_curve.ceiling_c(target))
        if (not finite(low, high, step, current) or not may_heat_to(usage, desired, current)
                or not 0.1 <= step <= 5 or not low <= desired <= high or not low <= current <= min(high, 60)
                or abs(round((desired - low) / step) * step + low - desired) > 1e-6
                or abs(desired - current) > dict(item.inputs)["boost_k"]
                or (desired < current and start != slot["reheat_ts"])):
            return blocked
    else:
        # A switch cannot implement an arbitrary setpoint. Only an independently
        # attested, device-enforced limit exactly matching the plan is eligible.
        own = (water.get("scheduled_reheat") or {}).get("target_c") or 0.0
        if (c.boost_limit_c != desired or not may_heat_to(usage, desired, own)
                or (c.backend == "p1p2" and not 0 <= budget <= 100)):
            return blocked
        current, low = desired, 30
    key = f"tank:learned:{slot['reheat_ts']}:{start}:{end}:{desired}"
    opportunity = Opportunity(c.backend, c.role, current, low, desired, start, end,
                              "boost", True, peak, tank_c=temp, ram_only=c.role == "target", bridge_budget=budget)
    return replace(c, slot=opportunity, tank_request=key,
                   reserve_clear=c.reserve_clear and not slot.get("hold_only"))


def _native_mode_boost(item: FeatureCopy, c: Conditions, auto: dict[str, Any], now: float,
                       budget: int, coordinator: Any, usage: dict[str, Any], peak: bool) -> Conditions:
    """Native Extra: a mode switch cannot encode a target, so require exact unit proof."""
    blocked = replace(c, veto="dhw_demand_unverified", reserve_clear=False, slot=None)
    if ((auto.get("dhw_move") or {}).get("active") or
            (usage.get("extra_boost") or {}).get("state") in ("scheduled", "active")):
        return replace(blocked, veto="dhw_competing_plan")
    if not c.reserve_clear or not c.disinfection_clear:
        return replace(blocked, veto="dhw_reserve_required")
    schedule = getattr(coordinator, "dhw_schedule", None) or {}
    tank = getattr(coordinator, "dhw_tank", None)
    if (tank is None or schedule.get("source") != "schedule"
            or (schedule.get("current") or {}).get("enabled") is not True or not tank.schedule_current()
            or not finite(schedule.get("ts")) or not 0 <= now - schedule["ts"] <= dhw_comfort.SCHEDULE_FRESH_S):
        return replace(blocked, veto="dhw_schedule_unverified")
    signal = auto.get("dhw_boost") or {}
    slot = signal.get("boost") or {}
    if (signal.get("want") is not True or slot != (schedule.get("boost_plan") or {}).get("boost")
            or slot.get("kind") != "boost"):
        return blocked
    start: Any = slot.get("start_ts")
    end: Any = slot.get("end_ts")
    reheat: Any = slot.get("reheat_ts")
    desired: Any = slot.get("target_c")
    cap: Any = usage.get("hp_max_tank_c")
    temp: Any = (usage.get("comfort_plan") or {}).get("tank_c")
    setpoint, source = tank.fresh_setpoint(now)
    if (not finite(start, end, reheat, desired, cap, temp, setpoint) or source not in ("espaltherma", "onecta")
            or not start <= now < end <= min(start + 3600, reheat)
            or not 0 <= temp < desired - dhw_boost.HOT_MARGIN_K
            or desired > min(60, cap, setpoint + dict(item.inputs)["boost_k"]) or not may_heat_to(usage, desired, setpoint)
            or desired < max(45, setpoint) or c.boost_limit_c != desired
            or (c.backend == "p1p2" and not 0 <= budget <= 100)):
        return blocked
    if (usage.get("profile") or {}).get("ready"):
        learned = dhw_advice.boost_ceiling(usage, schedule, slot, now)
        if learned is None or desired > learned:
            return blocked
    request = f"tank:extra:{reheat}:{start}:{end}:{desired}"
    opportunity = Opportunity(c.backend, c.role, desired, 30, desired, start, end,
                              "boost", True, peak, tank_c=temp, bridge_budget=budget)
    return replace(c, slot=opportunity, tank_request=request)


def _native_manual_window(item: FeatureCopy, c: Conditions, target: State, now: float, budget: int,
                          coordinator: Any, auto: dict[str, Any], peak: bool,
                          manual: dict[str, Any], connection: tuple[str, str, int | None],
                          dhw_revision: str | None) -> Conditions:
    """The queued request is a plan only; all native transport gates still apply."""
    from .native_dhw_queue import request_key

    blocked = replace(c, veto="dhw_demand_unverified", reserve_clear=False, slot=None)
    prefs = dict(item.inputs)
    if (item.instance != "native." + HOT or prefs.get("strategy") != "extra" or prefs.get("learned_water")
            or dhw_revision is not None or (auto.get("dhw_move") or {}).get("active")
            or (manual.get("route_binding"), manual.get("scope"), manual.get("profile_revision")) != connection
            or manual.get("mode") != prefs.get("run_mode") or manual.get("method") != c.role
            or tuple(c.targets) != (manual.get("entity"),)):
        return replace(blocked, veto="dhw_competing_plan")
    if not c.reserve_clear or not c.disinfection_clear:
        return replace(blocked, veto="dhw_reserve_required")
    if (manual.get("want") is not True or not c.frame.protections_clear
            or (manual.get("state") == "scheduled" and c.frame.running)):
        return blocked
    start, end, desired, temp = (manual[k] for k in ("start_ts", "end_ts", "target_c", "tank_c"))
    usage = getattr(coordinator, "dhw_usage", None) or {}
    cap: Any = usage.get("hp_max_tank_c")
    tank = getattr(coordinator, "dhw_tank", None)
    schedule = getattr(coordinator, "dhw_schedule", None) or {}
    if (not tank or schedule.get("source") != "schedule" or (schedule.get("current") or {}).get("enabled") is not True
            or not tank.schedule_current() or not finite(schedule.get("ts"))
            or not 0 <= now-schedule["ts"] <= dhw_comfort.SCHEDULE_FRESH_S):
        return replace(blocked, veto="dhw_schedule_unverified")
    setpoint, source = tank.fresh_setpoint(now)
    if (not finite(start,end,desired,temp,cap,setpoint) or source not in ("espaltherma", "onecta")
            or not start <= now < end <= start+3600 or not 0 <= temp < desired <= min(60,cap,setpoint)
            or desired < 45):
        return blocked
    if c.role == "target":
        low, high, step = tank_grid(target)
        current = c.readings[0] if c.tank_own_c is None else c.tank_own_c
        if c.tank_own_c is not None and finite(high):
            high = min(high, native_tank_curve.ceiling_c(target))
        # A manual request cannot exceed the existing profile's adjustment bound.
        if (not finite(low,high,step,current) or not .1 <= step <= 5 or not low <= desired <= high
                or abs(round((desired-low)/step)*step+low-desired) > 1e-6
                or (manual["state"] == "scheduled" and not 0 < desired-current <= prefs["boost_k"])):
            return blocked
    elif c.role in ("switch", "performance"):
        if c.boost_limit_c != desired or (c.backend == "p1p2" and not 0 <= budget <= 100):
            return blocked
        current, low = desired, 30
    else:
        return blocked
    key = request_key(manual)
    chance = Opportunity(c.backend,c.role,current,low,desired,start,end,"boost",True,peak,
                         tank_c=temp,ram_only=c.role == "target",bridge_budget=budget)
    return replace(c, slot=chance, tank_request=key)


def window(item: FeatureCopy, c: Conditions, auto: dict[str, Any], target: State, now: float,
           budget: int, coordinator: Any, dhw_revision: str | None = None, *,
           manual: dict[str, Any] | None = None, connection: tuple[str, str, int | None] = ("", "", None)) -> Conditions:
    name = item.feature
    water = (getattr(coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
    # A shifted run, spare sun and a planned preheat can be sized. Extra hot water stays blocked by any limit.
    peak = (fits_limit(c.day, getattr(coordinator, "solar_plan", None), measured=name == PRICE)
            if name in (SUN, PRICE) or (name == HOT and c.role == "schedule")
            else not (c.day.get("house") or {}).get("cap"))
    if name == ROOM or (name == MILD and c.stop_only):
        prefs = stop_prefs(item)
        target_c = room_target(c.frame, prefs)
        # A heating pause of the unit itself: here too a stop is all that can follow (#1644).
        stopping = c.frame.running or (name == ROOM and c.stop_only and c.frame.paused and c.readings[0] in ("heat", "on"))
        if stopping:
            # Stopping space heating takes nothing from a cold tank: the heat pump is free sooner.
            water = {k: v for k, v in water.items() if k != "status"}
        veto = defer(c.day, water, now, prefs["setpoint"] if target_c is None else target_c, prefs["hysteresis"],
                     60 * prefs["min_on_minutes"], -1 if stopping else 1)
        if veto == "predicted_comfort_recovery" and stopping and not c.frame.running:
            veto = None         # the room cools because the unit rests: that starts the next short run (#1923)
        return replace(c, veto=veto or "")
    if name not in (HOT, SUN, PRICE):
        return c
    if name == HOT:
        usage = getattr(coordinator, "dhw_usage", None) or {}
        unit = getattr(coordinator, "dhw_tank", None)
        # #2030: read now, also on a holiday or without tank samples. A moved run would not start; what was moved returns in its own time.
        if unit is not None and unit.water_off(now):
            return replace(c, veto="dhw_off", reserve_clear=False)
        if usage.get("pause_reason"):
            return replace(c, veto="dhw_absent", reserve_clear=False, restore_schedule=True)
        if (usage.get("week_plan") or {}).get("once"):      # an extra run the user asked for: leave the schedule alone
            return replace(c, veto="dhw_competing_plan", reserve_clear=False)
        if not peak and c.role != "schedule":
            return replace(c, veto="peak_limit", reserve_clear=False)
        sample: Any = water.get("tank_sample_ts")
        c = replace(c, reserve_clear=peak and water.get("status") == "enough" and finite(sample)
                    and 0 <= now - sample <= 120)
        mode_boost = c.role in ("switch", "performance")
        if manual is not None:
            return _native_manual_window(item,c,target,now,budget,coordinator,auto,peak,manual,connection,dhw_revision)
        if dict(item.inputs).get("learned_timing"):
            if dhw_revision is not None:
                return replace(c, veto="dhw_competing_plan", reserve_clear=False, restore_schedule=True)
            if not c.reserve_clear or (usage.get("extra_boost") or {}).get("state") in ("scheduled", "active"):
                return replace(c, veto="dhw_reserve_required" if peak else "peak_limit", reserve_clear=False, restore_schedule=True)
        tank = getattr(coordinator, "dhw_tank", None)
        current_schedule = (getattr(coordinator, "dhw_schedule", None) or {}).get("current") or {}
        learned_extra = (usage.get("profile") or {}).get("ready") and dhw_revision is None and not mode_boost
        if c.role == "schedule" or dict(item.inputs).get("learned_water") or learned_extra:
            if c.role == "schedule" and current_schedule.get("read_only"):
                return replace(c, veto="schedule_locked", reserve_clear=False)
            if ((c.role == "schedule" and current_schedule.get("enabled") is not True)
                    or (tank is not None and not tank.schedule_current())):
                return replace(c, veto="dhw_schedule_unverified", reserve_clear=False)
        if dict(item.inputs).get("learned_water"):
            if dhw_revision is not None or (auto.get("dhw_move") or {}).get("active"):
                return replace(c, veto="dhw_competing_plan", reserve_clear=False)
            return _learned_window(item, c, target, now, budget, usage, peak)
        # A fresh native Extra profile can follow the native planner instead of
        # requiring EMHASS. Imported mode writers keep their original contract.
        if mode_boost and dhw_revision is None and item.instance == "native." + HOT:
            return _native_mode_boost(item, c, auto, now, budget, coordinator, usage, peak)
        if dhw_revision is not None or mode_boost:
            tank_slot = emhass_loop.tank_window(coordinator, item.entry, dhw_revision or "", now)
            temp = water.get("tank_c")
            if (not tank_slot or not (mode_boost or c.role == "target") or not c.reserve_clear
                    or temp is None or not finite(temp) or not 0 <= temp <= 70
                    or (auto.get("dhw_move") or {}).get("active")):
                return replace(c, veto="emhass_dhw_waiting")
            if mode_boost:
                # The device enforces this limit. A boolean boost command
                # cannot lower it to match a more conservative solver plan.
                limit = c.boost_limit_c
                if (limit is None or not finite(limit) or not 30 <= limit <= tank_slot.limit
                        or (c.backend == "p1p2" and not 0 <= budget <= 100)):
                    return replace(c, veto="emhass_dhw_limits")
                if temp >= limit - dhw_boost.HOT_MARGIN_K:
                    return replace(c, veto="emhass_dhw_satisfied")
                opportunity = Opportunity(c.backend, c.role, limit, 30, limit, tank_slot.start, tank_slot.end,
                                          "boost", True, peak, tank_c=temp, bridge_budget=budget)
                return replace(c, slot=opportunity, tank_request=f"{tank_slot.key}|{float(limit)}")
            low, high, step = map(float, tank_grid(target, number_step=1))
            ceiling = min(high, tank_slot.limit)
            # Round down to the actual RAM target grid, never above the
            # approved solver limit. Device minimum anchors the grid.
            if not finite(low, ceiling, step) or not 0.1 <= step <= 5:
                return replace(c, veto="emhass_dhw_limits")
            maximum = round(low + int((ceiling-low)/step)*step, 6)
            if c.tank_own_c is not None:
                ceiling = min(ceiling, native_tank_curve.ceiling_c(target))
                maximum = round(low + int((ceiling-low)/step)*step, 6)
            aims = c.readings[0] if c.tank_own_c is None else c.tank_own_c
            if water["tank_c"] >= maximum or aims > maximum:
                return replace(c, veto="emhass_dhw_satisfied")
            chance = Opportunity(c.backend, c.role, aims, low, maximum, tank_slot.start, tank_slot.end,
                                 "boost", True, peak, tank_c=water["tank_c"], ram_only=True)
            return replace(c, slot=chance, tank_request=tank_slot.key)
        if c.role == "schedule":
            sched = coordinator.dhw_schedule
            boost = (sched.get("move_plan") or {}).get("boost")
            inputs = dict(item.inputs)
            if (not boost and item.instance == "native." + HOT and c.backend == "onecta"
                    and inputs.get("strategy") == "move" and not inputs.get("learned_timing")
                    and peak and not (c.day.get("house") or {}).get("cap") and not inputs.get("peak_limit_kw")
                    and c.disinfection_clear and not (auto.get("dhw_move") or {}).get("active")):
                boost = dhw_reserve.earlier(coordinator, now, MOVE_AHEAD_S)
            if inputs.get("learned_timing"):
                learned = water.get("learned_window") or {}
                boost = learned.get("later_block")
                if (not boost or not finite(learned.get("as_of")) or not 0 <= now - learned["as_of"] <= 120
                        or not dhw_move.WRITE_BEFORE_S <= boost["reheat_ts"] - now <= 1800
                        or (auto.get("dhw_move") or {}).get("active")):
                    return replace(c, veto="dhw_demand_unverified", reserve_clear=False)
            elif boost and min(boost["start_ts"], boost["reheat_ts"]) - now > MOVE_AHEAD_S:
                boost = None        # the forecast still changes: decide shortly before the run
            elif boost and not peak:
                c = replace(c, veto="peak_limit")
            elif boost and finite(sample) and 0 <= now - sample <= 120 and (
                    boost["start_ts"] < boost["reheat_ts"]          # heating earlier cannot leave the tank short
                    or (water.get("status") == "low" and sched["move_plan"].get("quiet") is True)):    # #1612: nobody needs it
                c = replace(c, reserve_clear=True)
            day = None
            if boost:
                local = dt_util.as_local(dt_util.utc_from_timestamp(float(boost["reheat_ts"])))
                day = dt_util.start_of_local_day(local).timestamp()
            tank = coordinator.dhw_tank
            cur = sched.get("current") or {}
            return replace(c, move=dict(raw=tank.schedule_raw, read_ts=tank.schedule_ts, mode=cur.get("mode"),
                                        sched_id=cur.get("id"), boost=boost, day_start=day, held=None,
                                        zone=str(dt_util.get_default_time_zone())),
                           regret=native_schedule.regret(coordinator, now))
    if name == SUN:         # also without a window: the check needs an earlier reading
        c = replace(c, sun_missing=not solar_now.shines(coordinator, now))
    solar = auto.get("solar_boost") or {}
    signal = {HOT: auto.get("dhw_boost"), SUN: solar, PRICE: auto.get("price_shift")}[name] or {}
    slot = signal.get("window" if name == PRICE else "boost") or {}
    ahead = (name in (SUN, PRICE) and signal.get("reason") == "not_yet" and finite(slot.get("start"))
             and 0 < slot["start"] - now <= ASK_AHEAD_S)
    kind: Any = {HOT: "boost", SUN: "solar", PRICE: slot.get("kind") if ahead else signal.get("want")}[name]
    if not slot or (kind not in ("coast", "preheat") if name == PRICE else signal.get("want") is not True and not ahead):
        return c
    sunny = solar.get("want") is True
    if ahead:
        sun = solar.get("boost") or {}
        sunny = finite(sun.get("start"), sun.get("end")) and sun["start"] <= slot["start"] < sun["end"]
    temp = target.domain == "climate"
    limits = ("min_temp", "max_temp") if temp else ("min", "max")
    low, high = (float(target.attributes[key]) for key in limits)
    aims = c.readings[0] if c.tank_own_c is None else c.tank_own_c
    if c.tank_own_c is not None:
        high = min(high, native_tank_curve.ceiling_c(target))
    if name == HOT and (usage.get("profile") or {}).get("ready"):
        learned_limit = dhw_advice.boost_ceiling(usage, getattr(coordinator, "dhw_schedule", None) or {}, slot, now)
        if learned_limit is None or learned_limit <= aims:
            return replace(c, veto="dhw_demand_unverified", reserve_clear=False)
        high = min(high, learned_limit)
    start, end = ("start_ts", "end_ts") if name == HOT else ("start", "end")
    battery = ((getattr(coordinator, "energy_setup", None) or {}).get("lines") or {}).get("battery")
    soc: Any = solar.get("soc") if battery else 100
    chance = Opportunity(c.backend, c.role, aims, low, high, slot[start], slot[end], kind, True, peak,
                         finite(soc) and 0 <= soc <= 100, slot.get("window_spare_kwh", 0), slot.get("boost_kwh", 0),
                         slot.get("heat_kwh", 0), slot.get("extra_k", 0), water.get("tank_c"), name == HOT,
                         budget, sunny)
    veto = ""
    if name in (SUN, PRICE):
        veto = defer(c.day, water, now, dict(item.inputs)["max_room_c"], 0, chance.end-now, 1) or ""
        from . import onecta_heating

        schedule = onecta_heating.live(coordinator, now)
        if (target.attributes.get("preset_mode") in ("away", "vacation")
                or (schedule is not None and not schedule.permits(kind, max(now, chance.start), chance.end))):
            veto = "heating_schedule"
        if degraded_signal(c.day, name):
            veto = "unverified_prediction"
        if name == PRICE and c.day.get("delayed_heat_advice"):
            prediction = forecast(c.day, now, dict(item.inputs), max(now, chance.start))
            if not prediction or chance.end > prediction["agreed"]:
                veto = "unverified_prediction"
            elif (prediction["heat_kw"] > 0) != (kind == "preheat"):
                veto = "forecast_conflict"
        if kind in ("solar", "preheat") and defrost_delay(c.day, now):
            veto = "defrost_rescheduled"
        veto = rolling_priority(c.day, now, chance.end, name) or veto
        if (auto.get("dhw_boost") or {}).get("want") or (auto.get("dhw_move") or {}).get("active"):
            veto = "hot_water_priority"
        if not peak:
            veto = "peak_limit"
    return replace(c, slot=chance, battery_soc=soc, veto=veto)


def room_setpoint(auto: dict[str, Any]) -> float | None:
    """Only a real thermostat or setpoint entity. The home profile's reference is an assumption."""
    chosen = auto.get("room_setpoint_source") in ("entity", "controller") and not auto.get("room_setpoint_lost")
    value = auto.get("room_setpoint_c") if chosen else None
    return value if finite(value) else None


def room_learned(coordinator: Any) -> Learned:
    """What earlier heating pauses and runs showed about this home (#1606)."""
    found = getattr(getattr(getattr(coordinator, "dhw_tank", None), "room", None), "learned", None)
    return found if isinstance(found, Learned) else Learned()


def frame_for(tracker: Any, cycle: State, item: FeatureCopy, now: float) -> Frame:
    auto, snap = cycle.attributes["automation"], tracker.coordinator.data
    day = getattr(tracker.coordinator, "day_plan", None) or {}
    held = bool(tracker.state.get("held"))
    frame = Frame(item.entry, "main", int(cycle.last_updated.timestamp()*1000),
                  int(day.get("now") or cycle.last_updated.timestamp()), snap.last_sample_ts,
                  auto.get("room_c"), auto.get("outdoor_c"), auto.get("running"), auto.get("run_min"),
                  auto.get("defrost"), auto.get("curve_learning"),
                  any(now-change["ts"] <= 1800 for change in tracker.state["changes"]),
                  auto.get("safe_to_adjust") is True and not held, room_setpoint(auto),
                  room_learned(tracker.coordinator), local_minute(now), planned=room_planned(tracker.coordinator, (item,), now))
    if item.feature == HOT:
        return water_frame(frame, auto, held)
    if item.feature == ROOM:
        from .native_room_night import active_at, cold_latched, frame_lead

        values = dict(item.inputs)
        lead = frame_lead(tracker, values, frame, now)
        frame = replace(frame, night_cold=cold_latched(tracker, values, frame.outdoor_c, now),
                        night_lead=lead, night_active=active_at(tracker, values, now, lead))
        # Many units name no mode during their own pause. The last run says that it was heating.
        known = {**auto, "mode": "idle"} if auto.get("mode") == "unknown" else auto
        frame = replace(frame, paused=idle_room(frame, now, (item,), known, snap, held) is not None)
    if item.feature == ROOM and idle_room(frame, now, (item,), auto, snap, held) is not None:
        return replace(frame, protections_clear=True, elapsed_minutes=(snap.last_sample_ts-snap.last_record["end_ts"])/60)
    return frame
