"""Heating on/off confirmed by the heat pump itself through ESPAltherma (#1538).

ESPAltherma reads this bit on the service port. It never comes from Onecta or
P1/P2, so it can prove what those controllers did. This replaces the signed
report for Room start/stop only. Review, readiness and enrollment stay.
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
from .native_profiles import ROOM
from .native_provider import Blocked, require
from .native_routes import SPACE_BIT, Route

if TYPE_CHECKING:
    from .native_live import Adapter, Qualification

_LOGGER = logging.getLogger(__name__)
# Without usable evidence for this long, heating may not stay off.
LOST_S = 1800


def confirms(adapter: Adapter, route: Route | None) -> bool:
    """Only a reviewed on/off route of the native function, and only without a signing gateway."""
    if (route is None or adapter.name != ROOM or not adapter.standalone or not route.reviewed
            or route.role not in ("climate", "switch") or len(route.sensors) != 1
            or ROOM in adapter.owner.field.sources or ROOM in adapter.owner.field.pins):
        return False
    row = er.async_get(adapter.hass).async_get(route.sensors[0])
    return bool(row and row.domain == "binary_sensor" and row.unique_id == SPACE_BIT)


def proof(route: Route, observed: float) -> Qualification:
    from .native_live import Qualification

    # Onecta has no write budget. For P1/P2 the measured budget replaces this value.
    return Qualification(route.binding, observed + 120, independent=True, continuity=True, exclusive=True,
                         rollout=True, permitted=True, reserve=100, readiness=True)


def _held(journal: Journal) -> tuple[str, State] | None:
    """A stop DCM sent through such a route and has not ended yet."""
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=ro", uri=True)) as db:
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (PREFIX+ROOM,)).fetchone()
    if not row:
        return None
    checksum, raw = json.loads(row[0])
    require(checksum == digest(raw), "journal_changed")
    state = State(**json.loads(raw))
    mine = state.phase == "standalone" and state.last == SLOW and len(state.changes) == 1
    return (raw, state) if mine and state.changes[0]["after"] == "off" else None


def _returning(journal: Journal, previous: str, state: State, now: float) -> None:
    state.count, state.pending, state.returning, state.sent = 1, -1, True, now
    state.revision += 1
    raw = encode(asdict(state))
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=rw", uri=True, timeout=1)) as db, db:
        done = db.execute("UPDATE model_state SET value_json=?,updated_ts=? WHERE key=? AND value_json=?",
                          (encode([digest(raw), raw]), now, PREFIX+ROOM, encode([digest(previous), previous])))
        require(done.rowcount == 1, "stale_transition")


async def rescue(runtime: Any, outcome: str) -> bool:
    """Turn heating back on when a stop cannot be supervised any more.

    The room, the weather or the unit may all be unknown, so this uses only
    the stored stop. Heating on is the safe side: the unit's own thermostat
    and protections take over again."""
    now = time.time()
    if outcome in ("holding", "confirmed", "returning", "sending", "ask_pending"):
        runtime.supervised = now
        return False
    if now - runtime.supervised < LOST_S:
        return False
    try:
        found = await runtime.hass.async_add_executor_job(_held, runtime.journal)
        if found is None:
            runtime.supervised = now
            return False
        previous, state = found
        change = Change(**state.changes[0])
        target = runtime.hass.states.get(change.entity)
        if target is None or target.state in ("unavailable", "unknown", change.before):
            return False  # Nothing to send to, or already on. Try again at the next check.
        await runtime.hass.async_add_executor_job(_returning, runtime.journal, previous, state, now)
        service, payload = change.service(True)
        domain, action = service.split(".")
        await runtime.hass.services.async_call(domain, action, payload, blocking=True)
    except (Blocked, HomeAssistantError, sqlite3.Error, OSError, ValueError, KeyError, TypeError) as error:
        _LOGGER.warning("Could not turn heating back on after lost measurements (%s)", type(error).__name__)
        return False
    runtime.supervised = now
    _LOGGER.warning("Heating turned back on: no confirmation from the heat pump for %d minutes", LOST_S // 60)
    persistent_notification.async_create(
        runtime.hass, "Room start/stop could not check the heat pump for 30 minutes, so DCM turned heating back on. "
        "Check ESPAltherma and your controller.", title="Daikin Cycle ML · Room start/stop",
        notification_id=f"dcm_native_{runtime.entry.entry_id}_heating_restored")
    return True
