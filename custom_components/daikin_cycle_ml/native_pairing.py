"""Private, read-only review of explicitly selected alternate equipment routes."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, cast
from uuid import uuid4

import voluptuous as vol

from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import (
    async_response,
    require_admin,
    websocket_command,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from . import native_p1p2, native_schedule, native_tank_curve
from .blueprint_support import (
    _ESP_DHW,
    _ESP_LWT,
    _setpoint_of,
    installation_entity_identity,
    installation_source_identity,
)
from .const import DOMAIN
from .native_autoconnect import OFF
from .native_journal import digest, encode
from .native_liveness import is_current, reported
from .native_ownership import shared_device
from .native_profiles import identity
from .native_provider import Blocked, require
from .native_routes import Route, fresh, observe
from .native_space import BOOST_LABEL, SPACE_BIT, SPACE_LABEL, has_value, is_combined, is_reading, preferred
from .native_unit import BOOST, answers, is_heating, space_answers

COMMAND = f"{DOMAIN}/native_pairing"
KEY = f"{DOMAIN}.native_pairing"
_OPERATIONS = {
    ("p1p2", "heating_offset"): ("mqtt", "climate", "offset"),
    ("p1p2", "space_heating"): ("mqtt", "switch", "switch"),
    ("p1p2", "hot_water_target"): ("mqtt", "climate", "target"),
    ("p1p2", "hot_water_boost"): ("mqtt", "switch", "switch"),
    ("onecta", "heating_offset"): ("daikin_onecta", "number", "offset"),
    ("onecta", "space_heating"): ("daikin_onecta", "climate", "climate"),
    ("onecta", "hot_water_schedule"): ("daikin_onecta", "water_heater", "schedule"),
    ("onecta", "hot_water_boost"): ("daikin_onecta", "water_heater", "performance"),
    ("espaltherma_v2", "heating_target"): ("mqtt", "number", "target"),
    ("espaltherma_v2", "hot_water_target"): ("mqtt", "number", "target"),
}
# ESPAltherma reads these bits from the unit itself, apart from Onecta and P1/P2.
_ESP_BITS = {"hot_water_boost": "espaltherma_powerful_dhw_operation_onoff",
             "space_heating": SPACE_BIT}
_ONECTA_CLIMATES = ("room_temperature", "leaving_water_temperature", "leaving_water_offset")
CHOICES = tuple(f"{backend}-{operation}" for backend, operation in _OPERATIONS)


@dataclass
class Review:
    """A saved link is an operator review, not commissioning or write authority."""

    store: Store[dict[str, Any]]
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending: dict[str, tuple[str, str, float, str]] = field(default_factory=dict)
    saved: dict[str, Any] | None = None


def _review(hass: HomeAssistant) -> Review:
    if KEY not in hass.data:
        hass.data[KEY] = Review(Store(hass, 1, KEY, private=True, atomic_writes=True))
    return cast(Review, hass.data[KEY])


def _candidates(hass: HomeAssistant, row: er.RegistryEntry, backend: str, operation: str, *,
                chosen: str = "", entry_id: str = "") -> list[str]:
    """Only independent siblings with an operation-specific registry identity.

    chosen: a connection stays the same while its sensor has no values yet, just after a start."""
    platform, domain, role = _OPERATIONS[backend, operation]
    scope = installation_entity_identity(hass, row.entity_id, platform)
    if not scope or row.domain != domain:
        return []
    registry = er.async_get(hass)
    entry = hass.config_entries.async_get_entry(entry_id) if entry_id else None
    if backend == "p1p2" and role == "target":
        expected = row.unique_id.removesuffix("_S0_DHW_Setpoint_0") + "_S1_DHW_Setpoint_1"
        return [r.entity_id for r in er.async_entries_for_device(registry, scope[0])
                if r.domain == "sensor" and r.unique_id == expected
                and installation_entity_identity(hass, r.entity_id, "mqtt") == scope]
    siblings = [r.entity_id for r in er.async_entries_for_device(registry, scope[0])
            if r.domain == "sensor" and installation_entity_identity(hass, r.entity_id, platform) == scope
            and (native_p1p2.celsius_delta(hass, row.entity_id, r.entity_id) if backend == "p1p2" and role == "offset" else
                 r.unique_id == row.unique_id + "_feedback" or
                 (role == "offset" and r.translation_key == "leaving_water_offset_feedback"))]

    if operation == "space_heating":
        siblings = []           # only the unit itself can confirm that heating stopped
    if not siblings and (backend, operation) == ("onecta", "heating_offset"):
        # Onecta has no readback of its own. The bridge reads the same offset from the bus (#1553).
        # ESPAltherma's water setpoint is no proof: the weather moves it as well (#1651).
        return [r.entity_id for r in registry.entities.values() if native_p1p2.own_deviation(hass, entry, r)
                and (not entry_id or not shared_device(hass, entry_id, r.device_id or ""))]
    if not siblings and operation == "hot_water_schedule":
        return native_schedule.readback(hass, row)
    if not siblings and (backend, operation) == ("espaltherma_v2", "hot_water_target"):
        return native_tank_curve.reading(hass, row.entity_id)
    if siblings or operation not in _ESP_BITS:
        return siblings
    # A separate ESP Powerful DHW bit is evidence of boost, never tank
    # temperature, demand or power. A review must identify the same pump.
    # Without ESPAltherma the heat pump's own answer on the P1/P2 bus counts (#1561).
    own = space_answers(hass, row, entry) if operation == "space_heating" else answers(hass, BOOST, "Mode", row, entry)
    ids = {r.entity_id for r in own}
    labels = (SPACE_LABEL,) if operation == "space_heating" else (BOOST_LABEL,)
    readings = [r for r in registry.entities.values()
                if (is_reading(r) if operation == "space_heating"
                    else r.domain == "binary_sensor" and r.unique_id == _ESP_BITS[operation] or is_combined(r))
                and (not is_combined(r) or (operation == "space_heating" or backend == "onecta")   # the bus answers its own boost
                     and (r.entity_id == chosen or has_value(hass, r, *labels)))
                and r.entity_id not in ids and not is_heating(r)
                and r.device_id != scope[0]]
    # Reject unusable or separately owned devices before preferring split
    # sensors. A disabled/foreign split bit must not hide this unit's own
    # combined report (nor its independently reviewed bus answer).
    def usable(r: er.RegistryEntry) -> bool:
        identity = installation_entity_identity(hass, r.entity_id, "mqtt")
        return bool(identity and (not entry_id or not shared_device(hass, entry_id, identity[0])))

    readings = [r for r in readings if usable(r)]
    readings = [r for r in readings if not is_combined(r)] or readings
    return [r.entity_id for r in preferred(readings) or [r for r in own if usable(r)]]


def feedback_for(hass: HomeAssistant, backend: str, operation: str, target: str, *, entry_id: str = "") -> str:
    row = er.async_get(hass).async_get(target)
    candidates = _candidates(hass, row, backend, operation, entry_id=entry_id) if row else []
    require(len(candidates) == 1, "independent_feedback_required")
    return candidates[0]


def _snapshot(hass: HomeAssistant, entry: Any, pick: dict[str, str], *, live: bool = True,
              aged: bool = False) -> dict[str, Any]:
    """Revalidate a review. live=False checks identity only: a slow-polling
    cloud readback (Onecta) must not turn an unchanged route into a changed
    one; the provider checks readback age on every read (#1464).

    aged=True reviews a connection from its last report, however old: a boost
    bit or tank target reports only when it changes, so a 120 s limit made
    those connections impossible to select (#1527). Its origin and value are
    still checked, and selecting a route for control needs live=True."""
    backend, operation = pick["backend"], pick["operation"]
    target, sensor = pick["target"], pick["feedback"]
    rule = _OPERATIONS.get((backend, operation))
    require(rule and target != sensor, "unsupported_operation")
    assert rule
    if backend == "p1p2" and operation == "heating_offset":
        pair = native_p1p2.resolve(hass, entry, target, sensor)
        # Review identity separately from live readiness. A stale report
        # can never qualify a write, but need not prevent pairing the pump.
        return {**pick, "zone": "main", "binding": pair.binding, "device": (
            installation_entity_identity(hass, target, "mqtt") or ("", ""))[0],
            "origin": list(pair.origin), "devices": list(pair.devices), "budget": pair.budget,
            "diagnostic": native_p1p2.diagnostic(hass, pair),
            "status": "needs_physical_confirmation", "can_write": False}
    platform, domain, role = rule
    origin = installation_source_identity(hass, entry)
    destination = installation_entity_identity(hass, target, platform)
    bus = (backend, operation) == ("onecta", "heating_offset") and native_p1p2.is_deviation(
        hass, er.async_get(hass).async_get(sensor))
    cross = bus or operation == "space_heating" or operation in _ESP_BITS and (
        sensor.startswith("binary_sensor.") or is_combined(er.async_get(hass).async_get(sensor)))
    report = installation_entity_identity(hass, sensor, "mqtt" if cross else platform)
    require(origin and destination and origin != destination and report
            and (cross or report == destination), "inconsistent_registry")
    assert origin and destination and report
    require(not shared_device(hass, entry.entry_id, origin[0])
            and not shared_device(hass, entry.entry_id, destination[0]), "another_installation_uses_route")
    registry = er.async_get(hass)
    siblings = [row for row in er.async_entries_for_device(registry, destination[0])
                if installation_entity_identity(hass, row.entity_id, platform) == destination]
    row = registry.async_get(target)
    readback = registry.async_get(sensor)
    require(row and row.domain == domain and readback and (is_reading(readback) if operation == "space_heating"
                      else is_combined(readback) and operation in _ESP_BITS or readback.domain == ("binary_sensor" if cross and not bus else "select"
                                               if operation == "hot_water_schedule" and sensor.startswith("select.") else "sensor")),
            "unsupported_operation")
    assert row and readback
    refs = [identity(hass, target), identity(hass, sensor)]
    now = time.time()
    details: dict[str, Any] = {}
    if cross:
        require(not shared_device(hass, entry.entry_id, report[0]), "another_installation_uses_route")
        details["devices"] = sorted({destination[0], report[0]})
    if backend == "p1p2":
        require(_matches(row, backend, operation), "unsupported_operation")
        tank = (native_p1p2.space_pair(hass, entry, target, sensor) if operation == "space_heating"
                else native_p1p2.tank_pair(hass, entry, target, sensor, role))
        details.update(budget=tank.budget, devices=sorted({*tank.devices, report[0]}))
        refs.append(identity(hass, tank.budget))
    elif backend == "onecta":
        zone_offsets = [r for r in siblings if r.domain == "number" and r.translation_key == "leaving_water_offset"]
        if role == "offset":
            modes = [r.entity_id for r in siblings if r.domain == "sensor" and r.translation_key == "setpointmode"]
            require(zone_offsets == [row] and len(modes) == 1, "unverified_main_zone")
            mode = fresh(hass, modes[0], now) if live and not aged else _trusted(hass, modes[0])
            require(_setpoint_of(mode.state) == "weather_dependent", "unverified_main_zone")
            refs.append(identity(hass, modes[0]))
        elif operation == "space_heating":
            require(_matches(row, backend, operation), "unverified_main_zone")
        else:
            require([r for r in siblings if r.domain == "water_heater"] == [row], "ambiguous_tank")
    else:
        pattern = _ESP_LWT if operation == "heating_target" else _ESP_DHW
        candidates = [r for r in siblings if r.domain == "number" and pattern.search(r.entity_id)
                      and not any(word in (r.entity_id + " " + r.unique_id).lower()
                                  for word in ("additional", "zone_2", "zone2", "_add_"))]
        require(candidates == [row], "ambiguous_ram_target")
    require(_candidates(hass, row, backend, operation, chosen=sensor, entry_id=entry.entry_id) == [sensor], "independent_feedback_required")
    # This proves that the requested adapter exposes a distinct live readback, not
    # that the adapter is wired to the same pump or that a subsequent write is safe.
    if live:
        latest = hass.states.get(sensor)
        # Onecta reports the schedule choice just before the tank. Judge both from the later one (#1581).
        polled = [latest, hass.states.get(target)] if role == "schedule" else [latest]
        as_of = min(now, max((s.last_reported.timestamp() for s in polled if s), default=now)) if aged else now
        observe(hass, Route(backend, role, (target,), (sensor,), "", "", cross), as_of)
    fingerprint = digest(encode([entry.entry_id, "main", origin, destination, operation, refs]))
    return {**pick, **details, "zone": "main", "binding": fingerprint, "device": destination[0],
            "origin": list(origin), "status": "needs_physical_confirmation", "can_write": False}


def _matches(row: er.RegistryEntry, backend: str, operation: str) -> bool:
    """Filter the registry by the operation before displaying any choices."""
    platform, domain, role = _OPERATIONS[backend, operation]
    if row.disabled_by or row.platform != platform or row.domain != domain:
        return False
    if backend == "p1p2":
        if role == "offset":
            return bool(native_p1p2._TARGET.fullmatch(row.unique_id))
        if operation == "space_heating":
            return bool(native_p1p2.SPACE.fullmatch(row.unique_id))
        match = native_p1p2.TANK.fullmatch(row.unique_id)
        return bool(match and match[2] == ("Boost" if role == "switch" else "Setpoint"))
    if backend == "onecta":
        if operation == "space_heating":
            return row.translation_key in _ONECTA_CLIMATES and "climatecontrolmainzone" in row.unique_id.lower()
        return role in ("performance", "schedule") or row.translation_key == "leaving_water_offset"
    pattern = _ESP_LWT if operation == "heating_target" else _ESP_DHW
    return bool(pattern.search(row.entity_id))


def _age(hass: HomeAssistant, state: Any) -> float | None:
    """Seconds since the value was last known to be true, not since it was last sent."""
    now = time.time()
    return now - reported(hass, state, now) if state else None


def _preview_reason(reason: str, state: Any, age: float | None) -> str:
    """Only refine evidence failures. A different failure keeps its own cause."""
    if reason in ("untrusted_feedback", "feedback_stale_or_untrusted"):
        if not state or state.state in ("unknown", "unavailable"):
            return "unavailable"
        if age is not None and age > 120:
            return "stale"
        return "untrusted"
    if reason in ("unverified_main_zone", "ambiguous_ram_target", "ambiguous_tank", "bridge_mapping"):
        return "zone"
    if reason in ("another_installation_uses_route", "competing_owner"):
        return "owner"
    if "budget" in reason:
        return "budget"
    return {"feedback_disagrees": "mismatch", "target_offline": "unavailable",
            "unsupported_operation": "unsupported", "tank_weather_dependent": "weather", "missing": "missing", "ambiguous": "ambiguous",
            # Onecta's schedule: DCM reads it after a start, or asks Daikin for it again (#1671).
            "schedule_unavailable": "waiting", "cloud_check": "waiting", "waiting_readback": "waiting",
            "": "review"}.get(reason, "unverified")


def _check_owner(hass: HomeAssistant, entry: Any, route: dict[str, Any], data: dict[str, Any]) -> None:
    """Preview uses cached reviews. Confirmation repeats the check under lock."""
    # A removed DCM installation no longer owns a read-only review.
    # Keep disabled/reconfigured entries reserved until explicitly unlinked.
    installations = {other.entry_id for other in hass.config_entries.async_entries(DOMAIN)}
    require(not any(
        bool(_devices(choice) & _devices(route))
        for other, choices in data.items() if other != entry.entry_id and other in installations
        for choice in choices.values()), "another_installation_uses_route")


def review_candidates(hass: HomeAssistant, entry: Any, route: str) -> list[dict[str, Any]]:
    """Read-only admin preview. No tokens, claims, consent or persistent state."""
    backend, operation = route.split("-", 1)
    rows = []
    for row in er.async_get(hass).entities.values():
        if not _matches(row, backend, operation):
            continue
        target = row.entity_id
        siblings = _candidates(hass, row, backend, operation, entry_id=entry.entry_id)
        sensor = siblings[0] if len(siblings) == 1 else ""
        state = hass.states.get(sensor) if sensor else None
        age = _age(hass, state)
        reason = "ambiguous" if siblings else "missing"
        selectable = False
        if sensor:
            try:
                pair = _snapshot(hass, entry, dict(backend=backend, operation=operation,
                                                   target=target, feedback=sensor), aged=True)
                _check_owner(hass, entry, pair, _review(hass).saved or {})
                # Identity may be reviewed while waiting for fresh independent reports.
                diag = pair.get("diagnostic", {})
                age = diag.get("feedback_age_s", age)
                reason = next(iter(diag.get("blockers", ())), "" if "diagnostic" in pair or not state or is_current(hass, state, time.time())
                              else "feedback_stale_or_untrusted")
                selectable = True
                if operation == "hot_water_target" and backend == "p1p2" and native_p1p2.tank_on_curve(hass, entry, target):
                    reason, selectable = "tank_weather_dependent", False
            except (ValueError, KeyError, TypeError, OverflowError) as err:
                reason = str(err)
        rows.append(dict(target=target, feedback=sensor, age=age, selectable=selectable,
                         reason=_preview_reason(reason, state, age)))
    return sorted(rows, key=lambda item: item["target"])


def _confirmed_auto(hass: HomeAssistant, entry: Any, choice: dict[str, Any]) -> bool:
    from .native_autoconnect import auto_confirmed

    return auto_confirmed(hass, entry, choice, (_review(hass).saved or {}).get(entry.entry_id, {}))


def connection_reason(hass: HomeAssistant, entry: Any, choice: dict[str, Any]) -> str:
    """"" for an intact saved connection, else why it needs another review."""
    if not _confirmed_auto(hass, entry, choice):
        return "review"
    state = hass.states.get(choice["feedback"])
    age = _age(hass, state)
    try:
        return "" if _snapshot(hass, entry, choice, aged=True)["binding"] == choice["binding"] else "changed"
    except (ValueError, KeyError, TypeError, OverflowError) as err:
        return _preview_reason(str(err), state, age)


def _trusted(hass: HomeAssistant, entity: str) -> Any:
    from .native_p1p2_receipts import trusted_state

    return trusted_state(hass, entity)


def _devices(choice: dict[str, Any]) -> set[str]:
    return set(choice.get("devices") or (choice["device"],))


async def load_reviews(hass: HomeAssistant) -> None:
    """Load the private confirmed routes before the first NCO scan."""
    review = _review(hass)
    async with review.lock:
        if review.saved is None:
            data = await review.store.async_load()
            review.saved = data if isinstance(data, dict) else {}


def reviewed_p1p2(hass: HomeAssistant, entry: Any) -> native_p1p2.OffsetPair | None:
    """A confirmed selection is a discovery constraint, NOT write authority."""
    review = hass.data.get(KEY)
    if not isinstance(review, Review) or review.saved is None:
        return None
    choice = review.saved.get(entry.entry_id, {}).get("p1p2:heating_offset")
    if choice is None or not _confirmed_auto(hass, entry, choice):
        return None
    pair = native_p1p2.resolve(hass, entry, choice["target"], choice["feedback"])
    require(choice["binding"] == pair.binding and choice["budget"] == pair.budget, "review_required")
    installations = {other.entry_id for other in hass.config_entries.async_entries(DOMAIN)}
    require(not any(set(pair.devices) & _devices(peer)
                    for other, choices in review.saved.items() if other != entry.entry_id and other in installations
                    for peer in choices.values()), "another_installation_uses_route")
    return pair


def reviewed_alternate(hass: HomeAssistant, entry: Any, backend: str,
                       operation: str, *, live: bool = True) -> dict[str, Any] | None:
    """Revalidate an alternate review; a stored entity or matching value is not authority."""
    review = hass.data.get(KEY)
    if not isinstance(review, Review) or review.saved is None:
        return None
    choice = review.saved.get(entry.entry_id, {}).get(f"{backend}:{operation}")
    if choice is None or not _confirmed_auto(hass, entry, choice):
        return None
    route = _snapshot(hass, entry, choice, live=live)
    require(choice["binding"] == route["binding"], "review_required")
    installations = {other.entry_id for other in hass.config_entries.async_entries(DOMAIN)}
    require(not any(_devices(route) & _devices(peer)
                    for other, choices in review.saved.items() if other != entry.entry_id and other in installations
                    for peer in choices.values()), "another_installation_uses_route")
    return route


def display_connections(hass: HomeAssistant, entry: Any, rows: dict[str, Any]) -> dict[str, list[str]]:
    """Describe reviewed connection identities, not readiness or write authority."""
    from . import native_profiles as profiles

    operations = {profiles.TRIM: {"heating_offset", "heating_target"},
                  profiles.SUN: {"heating_offset"},
                  profiles.PRICE: {"heating_offset"},
                  profiles.ROOM: {"space_heating"},
                  profiles.HOT: {"hot_water_target", "hot_water_boost"}}
    result: dict[str, list[str]] = {}
    # A connection may support several functions. Validate each identity once per scan.
    reviewed: dict[tuple[str, str], bool] = {}
    for name, row in rows.items():
        if name == profiles.GUARD:
            result[name] = ["ha"]
            continue
        supported = operations.get(name, set())
        if name == profiles.HOT and row["values"].get("strategy") in ("move", "learned_timing"):
            supported = {"hot_water_schedule"}
        for backend, operation in _OPERATIONS:
            if operation not in supported:
                continue
            identity_key = backend, operation
            if identity_key not in reviewed:
                try:
                    reviewed[identity_key] = reviewed_alternate(hass, entry, backend, operation, live=False) is not None
                except Blocked:
                    reviewed[identity_key] = False
            if reviewed[identity_key] and backend not in result.get(name, []):
                result.setdefault(name, []).append(backend)
    return result


def readiness_controls(hass: HomeAssistant, entry: Any, controls: dict[str, Any]) -> dict[str, Any]:
    """NCO-only checklist; never expose reviewed routes to legacy automation discovery."""
    pair = reviewed_p1p2(hass, entry)
    if pair is None:
        return controls
    return {**controls, "p1p2": {"lwt_offset": pair.target, "write_budget": pair.budget}}


def _runtime(entry: Any) -> Any:
    return getattr(getattr(getattr(entry, "runtime_data", None), "control", None), "native", None)


def _claimed(runtime: Any) -> bool:
    return bool(runtime.provider is not None or runtime.transfer is not None or runtime.reserved or runtime.live.field.pins)


async def _in_use(entry: Any) -> bool:
    """Native control still holds or returns a value, or a function is enrolled.

    Conservative: any active obligation of the installation blocks removing or
    replacing a review, because the return path re-resolves its route through
    that review (#1464). Stop native control first, then edit the review.
    """
    runtime = _runtime(entry)
    if runtime is None:
        return False
    if _claimed(runtime):
        return True
    row = await runtime.journal.read()
    # While the journal read awaited disk, a new owner or load may have appeared.
    return _runtime(entry) is not runtime or _claimed(runtime) or bool(row and (row.autonomy or row.command))


async def administer(hass: HomeAssistant, entry: Any, user: str, request: dict[str, Any]) -> dict[str, Any]:
    # Native scans hold the entry lock before the global review lock. Use the
    # same order for writes, so authorization cannot interleave with removing
    # a reviewed return route while its store is committing.
    runtime = _runtime(entry)
    lock = getattr(runtime, "lock", None) if request["action"] in ("remove", "confirm") else None
    if lock is not None:
        async with lock:
            require(_runtime(entry) is runtime, "route_in_use")
            return await _administer(hass, entry, user, request)
    return await _administer(hass, entry, user, request)


async def _administer(hass: HomeAssistant, entry: Any, user: str, request: dict[str, Any]) -> dict[str, Any]:
    review = _review(hass)
    action = request["action"]
    async with review.lock:
        data = await review.store.async_load() or {}
        review.saved = data
        saved = dict(data.get(entry.entry_id, {}))
        now = time.monotonic()
        review.pending = {actor: value for actor, value in review.pending.items() if value[2] >= now}
        if action == "list":
            routes = []
            for choice in saved.values():
                try:
                    current = _snapshot(hass, entry, choice, aged=True)
                    good = current["binding"] == choice["binding"] and _confirmed_auto(hass, entry, choice)
                except (ValueError, KeyError, TypeError, OverflowError):
                    good = False
                result = {**choice, "status": "needs_commissioning" if good else "review_required"}
                result.pop("diagnostic", None)
                if good and "diagnostic" in current:
                    result["diagnostic"] = current["diagnostic"]
                routes.append(result)
            return {"routes": routes}
        key = request["backend"] + ":" + request["operation"]
        require((request["backend"], request["operation"]) in _OPERATIONS, "unsupported_operation")
        if action in ("remove", "confirm") and key in saved:
            require(not await _in_use(entry), "route_in_use")
        # DCM may connect by itself, but never what the user removed (#1561).
        refused = set(data.get(OFF, {}).get(entry.entry_id, ()))
        if action == "remove":
            saved.pop(key, None)
            refused.add(key)
        else:
            pick = {field: request[field] for field in ("backend", "operation", "target", "feedback")}
            route = _snapshot(hass, entry, pick, aged=True)
            _check_owner(hass, entry, route, data)
            if action == "review":
                token = uuid4().hex
                review.pending[user] = (entry.entry_id, route["binding"], now + 300, token)
                return {**route, "review_token": token}
            expected = review.pending.pop(user, None)
            require(expected and expected[:2] == (entry.entry_id, route["binding"])
                    and expected[3] == request.get("review_token") and request.get("same_physical_pump") is True,
                    "review_required")
            saved[key] = {**route, "status": "needs_commissioning"}
            saved[key].pop("diagnostic", None)
            refused.discard(key)
        updated = {**data, entry.entry_id: saved,
                   OFF: {**data.get(OFF, {}), entry.entry_id: sorted(refused)}}
        await review.store.async_save(updated)
        review.saved = updated
        # Another administrator may have removed or replaced the reviewed
        # destination while a confirmation dialog was still open.
        review.pending = {actor: value for actor, value in review.pending.items()
                          if value[0] != entry.entry_id}
        return {"routes": list(saved.values())}


@websocket_command({
    vol.Required("type"): COMMAND,
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("action"): vol.In(("list", "review", "confirm", "remove")),
    vol.Optional("backend"): vol.In(("onecta", "espaltherma_v2", "p1p2")),
    vol.Optional("operation"): vol.In(tuple(operation for _, operation in _OPERATIONS)),
    vol.Optional("target"): cv.entity_id,
    vol.Optional("feedback"): cv.entity_id,
    vol.Optional("review_token"): vol.All(str, vol.Length(min=32, max=32)),
    vol.Optional("same_physical_pump"): bool,
})
@require_admin
@async_response
async def pairing(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        entry = hass.config_entries.async_get_entry(msg["entry_id"])
        require(entry and entry.domain == DOMAIN and not entry.disabled_by
                and connection.user.is_active, "unknown_installation")
        result = await administer(hass, entry, connection.user.id, msg)
    except Blocked as exc:
        connection.send_error(msg["id"], "pairing_blocked", str(exc))
    except (ValueError, KeyError, TypeError, OSError, OverflowError):
        connection.send_error(msg["id"], "pairing_blocked", "incomplete_evidence")
    else:
        connection.send_result(msg["id"], result)


def paired_targets(hass: HomeAssistant, entry: Any) -> list[str]:
    """The controls of the connections the user confirmed as the same heat pump, still unchanged (#1614)."""
    review = hass.data.get(KEY)
    if not isinstance(review, Review) or not review.saved:
        return []
    found = []
    for choice in review.saved.get(entry.entry_id, {}).values():
        try:
            route = reviewed_p1p2(hass, entry) if (choice["backend"], choice["operation"]) == ("p1p2", "heating_offset") else (
                reviewed_alternate(hass, entry, choice["backend"], choice["operation"], live=False))
        except (ValueError, KeyError, TypeError):
            continue
        if route is not None:
            found.append(str(choice["target"]))
    return found
