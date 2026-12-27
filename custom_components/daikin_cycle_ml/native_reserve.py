"""P1/P2 as a reserve for heating on/off when the first connection is gone (#1823).

The permission of a function names exactly one connection. An extra permission may
name a second one to the same heat pump. A takeover moves that permission and an
open change together, in one transaction: a change never has two connections, and
its times keep counting. Nothing is sent here.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from .native_actions import Change
from .native_fleet import PREFIX, State, bound
from .native_journal import CONSENT_S, Journal, digest, encode
from .native_profiles import _profile_snapshot, store_profiles
from .native_provider import Blocked, require
from .native_routes import Route, _alternate, _pinned, alternate_choices, observe, route_reason

if TYPE_CHECKING:
    from .native_enrollment import NativeAdapter

_LOGGER = logging.getLogger(__name__)
OFFLINE_S = 600         # the connection in use must be gone this long
STABLE_S = 1800         # the first connection must answer this long before DCM goes back to it
_ERRORS = (Blocked, ValueError, KeyError, TypeError, AttributeError, OverflowError)


def _route(adapter: NativeAdapter, backend: str, binding: str = "") -> Route | None:
    runtime = adapter.runtime
    choice = next((c for c in alternate_choices(adapter.item) if c[0] == backend), None)
    route = _alternate(adapter.hass, runtime.entry, adapter.cycle, adapter.item, adapter.route_scope,
                       runtime.tracker.coordinator, *choice, live=False) if choice else None
    return _pinned(adapter.hass, route, binding) if binding else route


def _link(route: Route) -> dict[str, str]:
    return dict(binding=route.binding, backend=route.backend, role=route.role, target=route.targets[0])


def active(permit: dict[str, Any]) -> bool:
    return bool(permit.get("reserve")) and permit["binding"] == permit["reserve"]["spare"]["binding"]


def offer(adapter: NativeAdapter, revision: int) -> dict[str, Any] | None:
    """What the card shows and may ask. None when a reserve does not exist for this function."""
    permit = adapter.permit
    assert permit
    if permit["stopping"]:
        return None
    if permit.get("reserve"):
        return {"state": "active" if active(permit) else "on"}
    try:
        first, spare = _route(adapter, "onecta", permit["binding"]), _route(adapter, "p1p2")
        if first is None or spare is None:
            return None
        if reason := route_reason(adapter.hass, spare, adapter.item):
            return {"state": "off", "reason": reason}
    except _ERRORS:
        return None
    links = dict(main=_link(first), spare=_link(spare))
    # Kept outside the review of one scan: a source that is silent for a moment does not end the question.
    asked = adapter.runtime.reserve_offers
    old = asked.get(adapter.name) or {}
    if not (old.get("links") == links and old["revision"] == revision and time.monotonic() < old["until"]):
        asked[adapter.name] = dict(links=links, revision=revision, ticket=uuid4().hex, until=time.monotonic() + CONSENT_S)
    return {"state": "off", "ticket": asked[adapter.name]["ticket"]}


def grant(runtime: Any, msg: dict[str, Any]) -> dict[str, Any]:
    review = runtime.reserve_offers.get(msg["feature"], {})
    require(msg.get("same_physical_pump") is True, "review_required")
    require(review.get("ticket") and msg.get("ticket") == review["ticket"] and review["revision"] == msg["revision"]
            and time.monotonic() < review["until"] and runtime.current(), "stale_proposal")
    runtime.reserve_clock.pop(msg["feature"], None)
    return dict(review["links"])


def _step(link: dict[str, str], step: dict[str, Any]) -> dict[str, Any]:
    require(step["after"] == "off", "unsupported_operation")
    if link["role"] == "climate":
        return asdict(Change(link["target"], "heat", "off", "climate.set_hvac_mode", "hvac_mode"))
    return asdict(Change(link["target"], "on", "off", "switch"))


def move(db: sqlite3.Connection, entry: str, name: str, record: dict[str, Any], link: dict[str, str],
         reading: str = "") -> None:
    """Give the permission and an open change to the other connection, inside the caller's transaction."""
    row = db.execute("SELECT value_json FROM model_state WHERE key=?", (PREFIX + name,)).fetchone()
    if row:
        checksum, raw = json.loads(row[0])
        require(checksum == digest(raw), "journal_changed")
        state = State(**json.loads(raw))
        state.changes = [_step(link, step) for step in state.changes]
        if state.phase == "standalone" and state.pending > 0 and reading in ("heat", "on"):
            # The command was lost with its connection: heating never went off.
            state.changes, state.count, state.pending, state.until = [], 0, 0, 0
        state.binding = bound(name, entry, link["binding"], record["scope"], (link["target"],), link["role"], link["backend"])
        state.revision += 1
        raw = encode(asdict(state))
        db.execute("UPDATE model_state SET value_json=?,updated_ts=? WHERE key=?",
                   (encode([digest(raw), raw]), time.time(), PREFIX + name))
    record["permit"]["binding"] = link["binding"]


def change(db: sqlite3.Connection, entry: str, name: str, record: dict[str, Any], links: dict[str, Any] | None) -> None:
    """Store or withdraw the extra permission. Withdrawn: back to the first connection at once."""
    permit = record.get("permit")
    require(permit and not permit["stopping"] and bool(permit.get("reserve")) is (links is None), "not_enrolled")
    assert permit
    if links is not None:
        require(links["main"]["binding"] == permit["binding"], "binding_changed")
        permit["reserve"] = links
        return
    if active(permit):
        move(db, entry, name, record, permit["reserve"]["main"])
    del permit["reserve"]


def _switch(journal: Journal, name: str, revision: int, link: dict[str, str], reading: str) -> None:
    with closing(sqlite3.connect(journal.path.as_uri() + "?mode=rw", uri=True, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        data = _profile_snapshot(db, journal.entry)
        require(data["revision"] == revision, "stale_preferences")
        move(db, journal.entry, name, data["profiles"][name], link, reading)
        store_profiles(db, data)


def _ready(adapter: NativeAdapter, link: dict[str, str]) -> str:
    """The heating state both this connection and the heat pump report. "" when they do not."""
    try:
        route = _route(adapter, link["backend"], link["binding"])
        if route is None or route_reason(adapter.hass, route, adapter.item):
            return ""
        return str(observe(adapter.hass, route, time.time())[0][0])
    except _ERRORS:
        return ""


async def follow(adapter: NativeAdapter, revision: int) -> bool:
    """Take over, or go back, when that is due. True: the next scan starts from the other connection."""
    runtime, name, clock = adapter.runtime, adapter.name, adapter.runtime.reserve_clock
    permit = adapter.permit
    assert permit
    links = permit.get("reserve")
    if not links:
        return False
    now, tick, spare = time.time(), time.monotonic(), active(permit)
    used, other = (links["spare"], links["main"]) if spare else (links["main"], links["spare"])
    since = clock.setdefault(name, {})

    def lasted(what: str, true: bool) -> float:
        if not true:
            since.pop(what, None)
            return 0
        return float(tick - since.setdefault(what, tick))

    state = adapter.hass.states.get(used["target"])
    gone = lasted("gone", state is None or state.state in ("unavailable", "unknown")) >= OFFLINE_S
    reading = _ready(adapter, other)
    back = lasted("back", spare and bool(reading)) >= STABLE_S and not adapter.holding
    if not reading or not (gone or back):
        return False
    await adapter.hass.async_add_executor_job(_switch, runtime.journal, name, revision, other, reading)
    clock.pop(name, None)
    action = "reserve_off" if spare else "reserve_on"
    _LOGGER.warning("%s: heating on/off now goes through %s (%s)", name, other["backend"],
                    "the connection in use did not answer for 10 minutes" if gone else "the first connection is stable again")
    runtime.notifications.connection(name, action, other["backend"], now)
    return True
