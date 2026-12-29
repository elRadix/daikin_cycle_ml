"""The heat pump confirms what a controller changed (#1538, #1553, #1561).

ESPAltherma reads heating on/off on the service port. It never comes from Onecta
or P1/P2, so it can prove what those controllers did. P1/P2 reads the leaving
water offset from the bus, so it can prove what Onecta did. What P1/P2 changed
itself is proven by the heat pump's own answer on that bus, see native_unit. This
replaces the signed report. Review, readiness and enrollment stay.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, cast

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from . import native_schedule, native_tank_curve
from .native_actions import Change
from .native_fleet import PREFIX, RECOVERY_TARGET, SLOW, State, announcer
from .native_journal import Journal, digest, encode
from .native_p1p2 import is_deviation
from .native_profiles import HOT, MILD, PRICE, ROOM, SUN, identity
from .native_provider import Blocked, require
from .native_routes import Route
from .native_space import is_reading
from .native_p1p2_receipts import proven, registered
from .native_witness import WITNESS

if TYPE_CHECKING:
    from .native_live import Adapter, Qualification

_LOGGER = logging.getLogger(__name__)
# Without usable evidence for this long, a change of DCM may not stay.
LOST_S = 1800
STOPS = (ROOM, MILD)     # they turn space heating off
FUNCTIONS = (*STOPS, SUN, PRICE)


def confirms(adapter: Adapter, route: Route | None) -> bool:
    """Only a reviewed route of the native function, and only without a signing gateway."""
    name = adapter.name
    if (route is None or name not in (*FUNCTIONS, HOT) or not adapter.standalone
            or len(route.sensors) != 1 or name in adapter.owner.field.sources or name in adapter.owner.field.pins):
        return False
    if name == HOT and native_tank_curve.holds(adapter.hass, route):
        return True         # the unit's own setpoint, also when ESPAltherma is DCM's data source
    if not route.reviewed:
        return False
    row = er.async_get(adapter.hass).async_get(route.sensors[0])
    if name == HOT:
        # Onecta itself reads the changed schedule back from the Daikin cloud.
        return route.role == "schedule" and route.sensors == tuple(native_schedule.readback(
            adapter.hass, er.async_get(adapter.hass).async_get(route.targets[0])))
    if name in STOPS:
        return route.role in ("climate", "switch") and is_reading(row)
    if route.role != "offset" or not is_deviation(adapter.hass, row):
        return False
    if route.backend == "onecta":
        return True
    # The weather can move a bare setpoint by the requested step even if the
    # bridge's command had no effect. Only the reviewed raw S1 answer qualifies.
    receiver = registered(adapter.hass, route.receipt_binding)
    return bool(route.backend == "p1p2" and receiver and receiver.runtime is adapter.runtime
                and proven(adapter.runtime, route.targets[0]))


def proof(adapter: Adapter, route: Route, observed: float) -> Qualification:
    from .native_live import Qualification

    if route.role == "schedule":
        return Qualification(route.binding, observed + 120, independent=True, continuity=True, exclusive=True,
                             rollout=True, permitted=True, readiness=True,
                             reserve=native_schedule.reserve(adapter.hass, route.targets[0], observed),
                             disinfection_clear=native_schedule.hygiene(
                                 adapter.hass, route.targets[0], adapter.runtime.tracker.coordinator, observed))

    if route.role == "target":
        return Qualification(route.binding, observed + 120, independent=True, continuity=True, exclusive=True,
                             rollout=True, permitted=True, readiness=True, reserve=100, ram_only=True,
                             disinfection_clear=native_tank_curve.hygiene(
                                 adapter.runtime.tracker.coordinator, adapter.hass.states.get(route.targets[0]), observed))

    # Onecta has no write budget. For P1/P2 the measured budget replaces this value.
    return Qualification(route.binding, observed + 120, independent=True, continuity=True, exclusive=True,
                         rollout=True, permitted=True, reserve=100, readiness=True)


def feedback(hass: HomeAssistant, routes: dict[str, Route], changes: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Who confirms the change DCM sent, and how long that took. No entities, no values."""
    result = {}
    for name, change in changes.items():
        route = routes.get(name)
        row = er.async_get(hass).async_get(route.sensors[0]) if route and route.sensors else None
        if row is None or change["sent"] <= 0 or name not in (*FUNCTIONS, HOT):
            continue
        by = ("p1p2" if row.unique_id.startswith("P1P2MQTT_") else "onecta" if row.platform == "daikin_onecta"
              else "espaltherma" if row.unique_id.startswith("espaltherma") else "")
        if change["waiting"]:
            result[name] = dict(state="waiting", by=by, since=int(change["sent"]), returning=change["returning"],
                                rescue=name in FUNCTIONS)
        elif change["confirmed_at"] >= change["sent"]:
            result[name] = dict(state="confirmed", by=by, seconds=round(change["confirmed_at"] - change["sent"]))
    return result


def _held(journal: Journal, name: str = ROOM) -> tuple[str, State] | None:
    """A change DCM sent through such a route and has not ended yet."""
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=ro", uri=True)) as db:
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (PREFIX+name,)).fetchone()
    if not row:
        return None
    checksum, raw = json.loads(row[0])
    require(checksum == digest(raw), "journal_changed")
    state = State(**json.loads(raw))
    mine = state.phase == "standalone" and len(state.changes) == 1 and (
        bool(state.changes[0].get("undo")) if name == HOT else state.last == SLOW)
    return (raw, state) if mine and (
        name not in STOPS or state.changes[0]["after"] == "off") else None


def _returning(journal: Journal, previous: str, state: State, now: float, name: str = ROOM,
               base: dict[str, tuple[float, float]] | None = None) -> None:
    confirmed = state.count == 1 and not state.pending
    state.count, state.pending, state.returning, state.sent = 1, -1, True, now
    state.revision += 1
    raw = encode(asdict(state))
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=rw", uri=True, timeout=5)) as db, db:
        done = db.execute("UPDATE model_state SET value_json=?,updated_ts=? WHERE key=? AND value_json=?",
                          (encode([digest(raw), raw]), now, PREFIX+name, encode([digest(previous), previous])))
        require(done.rowcount == 1, "stale_transition")
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (WITNESS+name,)).fetchone()
        sensor = json.loads(row[0])[0] if row else ""
        if confirmed and sensor in (base or {}) and base and base[sensor][0] == state.changes[0]["after"]:
            # It was confirmed, and the weather moved the setpoint since.
            db.execute("UPDATE model_state SET value_json=?,updated_ts=? WHERE key=?",
                       (json.dumps([sensor, *base[sensor]]), now, WITNESS+name))


def _pinned(journal: Journal, name: str, state: State) -> list[Any]:
    """The exact actuator snapshot stored atomically with the outward effect."""
    require(journal is not None, "recovery_binding_missing")
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=ro", uri=True)) as db:
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (RECOVERY_TARGET+name,)).fetchone()
    require(row, "recovery_binding_missing")
    assert row
    checksum, raw = json.loads(row[0])
    binding, targets = json.loads(raw)
    require(checksum == digest(raw) and binding == state.binding and isinstance(targets, list),
            "recovery_binding_changed")
    return cast(list[Any], targets)


def _same_target(runtime: Any, change: Change, targets: list[Any], target: Any, now: float) -> bool:
    from .native_ownership import shared_device

    found = identity(runtime.hass, change.entity)
    return bool(found and list(found) in targets and found[-1]
                and not shared_device(runtime.hass, runtime.entry.entry_id, found[-1])
                and target and target.state not in ("unknown", "unavailable")
                and not any(target.attributes.get(flag) for flag in ("retained", "assumed_state", "restored"))
                and target.last_reported.timestamp() <= now)


def _ours(name: str, target: Any, change: Change) -> bool:
    """An offset that someone changed since then is not DCM's to put back."""
    if name in STOPS:
        return bool(target.state == change.after and target.state != change.before)
    if change.undo:
        return bool(target.attributes.get("held") == change.after)
    # The bridge shows its offset as the temperature of a thermostat.
    value = target.attributes.get("temperature") if change.attribute == "temperature" else target.state
    try:
        return float(value) == float(change.after) != float(change.before)
    except (TypeError, ValueError):
        return False


async def rescue(runtime: Any, outcome: str, name: str = ROOM) -> bool:
    """Put the original setting back when a change cannot be supervised any more.

    The room, the weather or the unit may all be unknown, so this uses only
    the stored change. Heating on, or the user's own offset, is the safe side:
    the unit's own thermostat and protections take over again."""
    now = time.time()
    if outcome in ("holding", "confirmed", "returning", "sending", "ask_pending"):
        runtime.supervised[name] = now
        return False
    if now - runtime.supervised.setdefault(name, now) < LOST_S:
        return False
    try:
        found = await runtime.hass.async_add_executor_job(_held, runtime.journal, name)
        if found is None:
            runtime.supervised[name] = now
            return False
        previous, state = found
        change = Change(**state.changes[0])
        pinned = await runtime.hass.async_add_executor_job(_pinned, runtime.journal, name, state)
        target = runtime.hass.states.get(change.entity)
        if (not runtime.current() or not _same_target(runtime, change, pinned, target, time.time())
                or not _ours(name, target, change)):
            return False  # Nothing to send to, or already back. Try again at the next check.
        await runtime.hass.async_add_executor_job(_returning, runtime.journal, previous, state, now, name,
                                                  getattr(getattr(getattr(runtime, "live", None), "follow", None), "base", None))
        # The durable claim awaited disk I/O. It may now belong to an unloaded
        # entry, or the owner may have changed the setting. Keep the pending
        # reconciliation marker, but never send a stale restoration.
        target = runtime.hass.states.get(change.entity)
        if (not runtime.current() or not _same_target(runtime, change, pinned, target, time.time())
                or not _ours(name, target, change)):
            return False
        service, payload = change.service(True)
        if change.undo:
            service, payload = "button.press", native_tank_curve.restore_call(runtime.hass, change.entity)
        if tell := announcer(runtime):
            tell(service, payload)
        domain, action = service.split(".")
        await runtime.hass.services.async_call(domain, action, payload, blocking=True)
    except (Blocked, HomeAssistantError, sqlite3.Error, OSError, ValueError, KeyError, TypeError) as error:
        _LOGGER.warning("Could not restore the setting after lost measurements (%s)", type(error).__name__)
        return False
    # The command did leave, but a completed call from an old generation
    # cannot publish new status or notifications into the reloaded entry.
    if not runtime.current():
        return True
    runtime.supervised[name] = now
    if name == HOT:
        _LOGGER.warning("Hot-water curve return sent: no supervision for %d minutes", LOST_S // 60)
        persistent_notification.async_create(
            runtime.hass, "DCM could not check the tank target for 30 minutes, so it asked ESPAltherma to give your heat pump "
            "its own hot-water curve back. Check the hot-water target in ESPAltherma.", title="Daikin Cycle ML · Hot water",
            notification_id=f"dcm_native_{runtime.entry.entry_id}_tank_restored")
        return True
    if name not in STOPS:
        _LOGGER.warning("Heating offset return sent: no confirmation from P1/P2 for %d minutes", LOST_S // 60)
        persistent_notification.async_create(
            runtime.hass, "DCM could not check the heating offset through P1/P2 for 30 minutes, so it sent your own "
            f"setting back ({change.before:g}). It cannot see whether the heat pump took it over. Check P1/P2 and "
            "your controller.", title="Daikin Cycle ML · Heating offset",
            notification_id=f"dcm_native_{runtime.entry.entry_id}_offset_restored")
        return True
    title = "Room start/stop" if name == ROOM else "Mild-weather guard"
    _LOGGER.warning("Heating-on command sent: no confirmation from the heat pump for %d minutes", LOST_S // 60)
    persistent_notification.async_create(
        runtime.hass, f"{title} could not check the heat pump for 30 minutes, so DCM sent the command to turn heating "
        "back on. It cannot see whether the heat pump took it over. Check your heat pump and your controller.", title=f"Daikin Cycle ML · {title}",
        notification_id=f"dcm_native_{runtime.entry.entry_id}_heating_restored")
    return True
