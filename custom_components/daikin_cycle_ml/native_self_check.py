"""A second controller confirms what the first one changed (#1538, #1553).

ESPAltherma reads heating on/off on the service port. It never comes from Onecta
or P1/P2, so it can prove what those controllers did. P1/P2 reads the leaving
water offset from the bus, so it can prove what Onecta did. This replaces the
signed report. Review, readiness and enrollment stay.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .native_actions import Change
from .native_fleet import PREFIX, SLOW, State
from .native_journal import Journal, digest, encode
from .native_p1p2 import is_deviation
from .native_profiles import PRICE, ROOM, SUN
from .native_provider import Blocked, require
from .native_routes import Route
from .native_space import is_reading

if TYPE_CHECKING:
    from .native_live import Adapter, Qualification

_LOGGER = logging.getLogger(__name__)
# Without usable evidence for this long, a change of DCM may not stay.
LOST_S = 1800
FUNCTIONS = (ROOM, SUN, PRICE)


def confirms(adapter: Adapter, route: Route | None) -> bool:
    """Only a reviewed route of the native function, and only without a signing gateway."""
    name = adapter.name
    if (route is None or name not in FUNCTIONS or not adapter.standalone or not route.reviewed
            or len(route.sensors) != 1 or name in adapter.owner.field.sources or name in adapter.owner.field.pins):
        return False
    row = er.async_get(adapter.hass).async_get(route.sensors[0])
    if name == ROOM:
        return route.role in ("climate", "switch") and is_reading(row)
    # The bridge cannot vouch for its own write.
    return route.backend == "onecta" and route.role == "offset" and is_deviation(adapter.hass, row)


def proof(route: Route, observed: float) -> Qualification:
    from .native_live import Qualification

    # Onecta has no write budget. For P1/P2 the measured budget replaces this value.
    return Qualification(route.binding, observed + 120, independent=True, continuity=True, exclusive=True,
                         rollout=True, permitted=True, reserve=100, readiness=True)


def _held(journal: Journal, name: str = ROOM) -> tuple[str, State] | None:
    """A change DCM sent through such a route and has not ended yet."""
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=ro", uri=True)) as db:
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (PREFIX+name,)).fetchone()
    if not row:
        return None
    checksum, raw = json.loads(row[0])
    require(checksum == digest(raw), "journal_changed")
    state = State(**json.loads(raw))
    mine = state.phase == "standalone" and state.last == SLOW and len(state.changes) == 1
    return (raw, state) if mine and (
        name != ROOM or state.changes[0]["after"] == "off") else None


def _returning(journal: Journal, previous: str, state: State, now: float, name: str = ROOM) -> None:
    state.count, state.pending, state.returning, state.sent = 1, -1, True, now
    state.revision += 1
    raw = encode(asdict(state))
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=rw", uri=True, timeout=1)) as db, db:
        done = db.execute("UPDATE model_state SET value_json=?,updated_ts=? WHERE key=? AND value_json=?",
                          (encode([digest(raw), raw]), now, PREFIX+name, encode([digest(previous), previous])))
        require(done.rowcount == 1, "stale_transition")


def _ours(name: str, value: str, change: Change) -> bool:
    """An offset that someone changed since then is not DCM's to put back."""
    if name == ROOM:
        return bool(value != change.before)
    try:
        return float(value) == float(change.after) != float(change.before)
    except ValueError:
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
        target = runtime.hass.states.get(change.entity)
        if target is None or target.state in ("unavailable", "unknown") or not _ours(name, target.state, change):
            return False  # Nothing to send to, or already back. Try again at the next check.
        await runtime.hass.async_add_executor_job(_returning, runtime.journal, previous, state, now, name)
        service, payload = change.service(True)
        domain, action = service.split(".")
        await runtime.hass.services.async_call(domain, action, payload, blocking=True)
    except (Blocked, HomeAssistantError, sqlite3.Error, OSError, ValueError, KeyError, TypeError) as error:
        _LOGGER.warning("Could not restore the setting after lost measurements (%s)", type(error).__name__)
        return False
    runtime.supervised[name] = now
    if name != ROOM:
        _LOGGER.warning("Heating offset restored: no confirmation from P1/P2 for %d minutes", LOST_S // 60)
        persistent_notification.async_create(
            runtime.hass, "DCM could not check the heating offset through P1/P2 for 30 minutes, so it put your own "
            f"setting back ({change.before}). Check P1/P2 and Onecta.", title="Daikin Cycle ML · Heating offset",
            notification_id=f"dcm_native_{runtime.entry.entry_id}_offset_restored")
        return True
    _LOGGER.warning("Heating turned back on: no confirmation from the heat pump for %d minutes", LOST_S // 60)
    persistent_notification.async_create(
        runtime.hass, "Room start/stop could not check the heat pump for 30 minutes, so DCM turned heating back on. "
        "Check ESPAltherma and your controller.", title="Daikin Cycle ML · Room start/stop",
        notification_id=f"dcm_native_{runtime.entry.entry_id}_heating_restored")
    return True
