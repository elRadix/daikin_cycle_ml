"""Automatic per-function migration and native execution behind a qualified installation port.

One observed transition per pass. The installation provides independent evidence,
never a caller-supplied HA service, target override or implicit permission.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from collections.abc import Awaitable, Callable
from contextlib import closing
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Protocol

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .engine.native_feature_inventory import FeatureCopy, inventory
from .engine.native_heat_plan import _fresh, room_advice, room_release
from .native_actions import ORDER, RESTORE, Change, Conditions, plan, stop_prefs, supported
from .native_archive import recover
from .native_ask_intent import APPROVED, starts
from .native_coordination import coupled
from .native_journal import Journal, digest, encode
from .native_pause import PAUSED
from .native_profiles import CATALOG, CURVE, GUARD, HOT, KEY, MILD, PRICE, ROOM, SCHEDULE, SUN
from .native_provider import Blocked, require
from .native_quiet import quiet_hold
from .native_tank_curve import OWN, UNSURE, restore_call

PREFIX = "native.runtime.functions.1."
RECOVERY_TARGET = "native.runtime.recovery_target.1."
# State.last of a stop that ESPAltherma confirms, and how long that may take (#1538).
SLOW = "espaltherma"
SLOW_S = 300
TANK_PAUSE_S = 6 * 3600        # after a tank target the unit did not follow, or that someone else ended
# Onecta reads a changed schedule back only after its own waiting time, and sometimes later.
CLOUD_S = 900
# A restart, or one lost report, is no broken sensor: a stop only ends when a reading stays away this long.
BLIND_S = 600
_BLIND: dict[tuple[str, str, float], float] = {}


@dataclass(frozen=True)
class Evidence:
    """Snapshot from the installation adapter. No field adapter is qualified by default."""
    entry: str
    scope: str
    device: str
    instance: str
    mode: str
    legacy: str
    conditions: Conditions
    references: tuple[tuple[str, str], ...] = ()
    qualified: bool = False
    rollout: bool = False
    continuity: bool = False
    exclusive: bool = False
    drained: bool = False
    independent: bool = False
    permitted: bool = False
    reserve: int = 0
    generation: int = 0
    approved: str = ""
    approved_at: float = 0
    return_due: bool = False
    paused: bool = False           # #1613: an administrator undid the change; restore it and wait
    rollback: bool = False
    stopping: bool = False
    cleanup: bool = False
    cleanup_reason: str = ""
    meter_pin: str = ""
    meter_at: float = 0
    editor_revision: str = ""
    approved_intent: str = ""
    held_intent: str = ""          # approved before the start of its plan (#1847)
    slow: bool = False
    witness: tuple[str, float, float] | None = None
    # False when a cloud schedule must be read again before DCM may change it.
    proven: bool = True
    recovery_targets: tuple[tuple[Any, ...] | None, ...] = ()


class Port(Protocol):
    def read(self) -> Evidence: ...
    def offer(self, ticket: str, change: Change, returning: bool) -> None: ...
    async def legacy(self, operation: str, original: dict[str, Any]) -> None: ...
    async def send(self, service: str, payload: dict[str, Any]) -> None: ...


@dataclass(frozen=True)
class Services:
    """HA transport. Only the trusted installation may supply a reader and a managed editor."""
    hass: HomeAssistant
    read: Callable[[], Evidence]
    edit: Callable[[str, dict[str, Any]], Awaitable[None]]
    offer: Callable[[str, Change, bool], None]
    notice_offer: Callable[[str, Change, bool], None] | None = None
    announce: Callable[[str, dict[str, Any]], None] | None = None

    async def legacy(self, operation: str, original: dict[str, Any]) -> None:
        entity = original["instance"]
        if operation in ("disable", "enable") and entity.startswith("automation."):
            action = "turn_off" if operation == "disable" else "turn_on"
            await self.send("automation." + action, {"entity_id": entity})
        else:
            # Scripts have no persistent turn_off. Only a supported editor can fence them.
            await self.edit(operation, original)

    async def send(self, service: str, payload: dict[str, Any]) -> None:
        if service == RESTORE:
            service, payload = "button.press", restore_call(self.hass, payload["entity_id"])
        domain, operation = service.split(".")
        if self.announce:
            self.announce(service, payload)
        async with asyncio.timeout(10):
            await self.hass.services.async_call(domain, operation, payload, blocking=True)


def announcer(runtime: Any) -> Callable[[str, dict[str, Any]], None] | None:
    """Where DCM notes its own commands, so that their result is not logged as someone else's."""
    return getattr(getattr(runtime, "tracker", None), "own_call", None)


@dataclass
class State:
    binding: str
    phase: str = "legacy"
    revision: int = 0
    changes: list[dict[str, Any]] = field(default_factory=list)
    count: int = 0
    pending: int = 0
    sent: float = 0
    generation: int = 0
    last: str = ""
    held_since: float = 0
    until: float = 0
    returning: bool = False


def bound(name: str, entry: str, device: str, scope: str, targets: tuple[str, ...], role: str, backend: str) -> str:
    """The one connection a function's record belongs to."""
    return digest(encode([name, entry, device, scope, targets, role, backend]))


def record(journal: Journal, name: str, live: Evidence) -> tuple[FeatureCopy, dict[str, Any], State]:
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=ro", uri=True)) as db:
        native = live.legacy == "standalone"
        data = {} if native else recover(db, journal.entry, live.scope)
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (KEY,)).fetchone()
        checksum, text = json.loads(row[0])
        profiles = json.loads(text)
        require(checksum == digest(text) and profiles["entry"] == journal.entry
                and profiles["profiles"][name]["scope"] == live.scope
                and (native or profiles["profiles"][name]["previous"] is None), "profile_changed")
        saved = db.execute("SELECT value_json FROM model_state WHERE key=?", (PREFIX+name,)).fetchone()
    if native:
        from .native_enrollment import build
        profile = profiles["profiles"][name]
        require(not profile["original"] and profile["permit"]["binding"] == live.device
                and (not profile["permit"]["stopping"] or live.rollback), "authority_changed")
        item: FeatureCopy | None = build(journal.entry, name, profile)
    else:
        use = data["original"]["use_blueprint"]
        item = inventory(journal.entry, data["instance"], use["path"], data["artifact"].encode(),
                         data["enabled"], use.get("input", {}))
    require(item and item.digest == CATALOG[name] and item.enabled and live.instance == item.instance,
            "original_changed")
    assert item
    item = item.associate(journal.entry, "main", frozenset(live.references))
    require(item is not None, "reference_changed")
    assert item
    inputs = dict(item.inputs)
    require(live.entry == journal.entry and live.mode == inputs["run_mode"] and live.device
            and live.mode in ("advise", "act", "ask"), "authority_changed")
    c = live.conditions
    binding = bound(name, live.entry, live.device, live.scope, c.targets, c.role, c.backend)
    require(supported(item, c), "unsupported_mapping")
    state = State(binding, phase="standalone" if native else "legacy")
    if saved:
        checksum, text = json.loads(saved[0])
        state = State(**json.loads(text))
        require(checksum == digest(text) and state.binding == binding, "route_changed")
    return item, data, state


def finish_stop(db: sqlite3.Connection, name: str) -> bool:
    """Never drop pending readback, rollback or uncertain ownership on Stop."""
    key = PREFIX + name
    row = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
    if row:
        checksum, raw = json.loads(row[0])
        state = State(**json.loads(raw))
        require(checksum == digest(raw), "journal_changed")
        if state.phase not in ("standalone", "recovery"):
            # A legacy handoff row is not native ownership. Leave it to its own lifecycle.
            return True
        if state.changes or state.pending or state.phase == "recovery":
            return False
        db.execute("DELETE FROM model_state WHERE key=?", (key,))
    return True


def clear_restored(db: sqlite3.Connection, name: str) -> bool:
    """Before native enrollment: drop a finished legacy handoff, refuse an open one."""
    key = PREFIX + name
    row = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
    if not row:
        return True
    checksum, raw = json.loads(row[0])
    state = State(**json.loads(raw))
    require(checksum == digest(raw), "journal_changed")
    if state.changes or state.pending:
        return False
    if state.phase == "restored":
        db.execute("DELETE FROM model_state WHERE key=?", (key,))
        return True
    return state.phase == "standalone"


def holding(journal: Journal) -> dict[str, bool]:
    """Native rows that still own a change, a readback or a recovery."""
    result = {}
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=ro", uri=True)) as db:
        for name in ORDER:
            row = db.execute("SELECT value_json FROM model_state WHERE key=?", (PREFIX+name,)).fetchone()
            if row:
                checksum, raw = json.loads(row[0])
                require(checksum == digest(raw), "journal_changed")
                state = State(**json.loads(raw))
                result[name] = bool(state.changes or state.pending or state.phase == "recovery")
    return result


def obligations(journal: Journal, details: dict[str, Any] | None = None) -> dict[str, str]:
    """Report durable obligations independently of installation telemetry or expired authority."""
    result = {}
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=ro", uri=True)) as db:
        placeholders = ",".join("?" for _ in ORDER)
        rows = db.execute(f"SELECT key,value_json FROM model_state WHERE key IN ({placeholders})",
                          tuple(PREFIX+name for name in ORDER))
        for key, raw in rows:
            name = key[len(PREFIX):]
            checksum, payload = json.loads(raw)
            require(checksum == digest(payload), "journal_changed")
            state = State(**json.loads(payload))
            if details is not None and state.changes:
                # Private admin view only. Keep full program payloads and pending
                # commands out of history. A dispatch is not confirmation.
                details[name] = dict(sent=state.sent, until=state.until, returning=state.returning,
                    waiting=bool(state.pending) and state.phase != "recovery", confirmed_at=state.held_since,
                    steps=[dict(entity=step["entity"],
                                before=step["before"] if isinstance(step["before"], (str, float, int)) else None,
                                wanted=step["after"] if isinstance(step["after"], (str, float, int)) else None,
                                confirmed=state.phase != "recovery" and i < state.count)
                           for i, step in enumerate(state.changes)])
            # A timeout may leave a pending effect. A mismatch can leave changes.
            # Both require reconciliation before ordinary progress can resume.
            if state.phase == "recovery":
                result[name] = "recovery"
            else:
                result[name] = "readback_pending" if state.pending else "return_pending" if state.changes else state.phase
    return result


def save(journal: Journal, name: str, previous: str, state: State, live: Evidence) -> None:
    key = PREFIX+name
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=rw", uri=True, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
        require((row and row[0] == encode([digest(previous), previous])) or (not row and not state.revision),
                "stale_transition")
        state.revision += 1
        payload = encode(asdict(state))
        if state.phase != json.loads(previous)["phase"]:
            audit = encode([state.binding, state.phase, state.revision, live.meter_pin])
            db.execute("INSERT INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                       (key+".audit."+str(state.revision), encode([digest(audit), audit]), time.time()))
        db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                   (key, encode([digest(payload), payload]), time.time()))
        # Do not re-pin a pending effect using the current registry during
        # recovery: an entity name may have been reassigned in the meantime.
        if not state.changes:
            db.execute("DELETE FROM model_state WHERE key=?", (RECOVERY_TARGET+name,))
        elif state.pending == 1 and not json.loads(previous)["pending"] and not json.loads(previous)["count"]:
            if live.recovery_targets:
                raw_pin = encode([state.binding, live.recovery_targets])
                db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                           (RECOVERY_TARGET+name, encode([digest(raw_pin), raw_pin]), time.time()))
        if name == HOT:
            from . import native_dhw_queue
            if (state.pending == 1 and state.count == 0 and state.last.startswith(native_dhw_queue.PREFIX)
                    and not json.loads(previous)["pending"]):
                from .native_profiles import _profile_snapshot
                settings = _profile_snapshot(db, journal.entry)
                profile = settings["profiles"][HOT]
                require(profile.get("permit") and not profile["permit"]["stopping"]
                        and profile["permit"]["binding"] == live.device, "native_request_changed")
                native_dhw_queue.claim(db, pending=asdict(state), binding=live.device, scope=live.scope,
                                       profile_revision=settings["revision"], mode=live.mode,
                                       role=live.conditions.role, entity=live.conditions.targets[0],
                                       limit=live.conditions.boost_limit_c, now=state.sent)
            native_dhw_queue.note(db, json.loads(previous), asdict(state), time.time())
        from .native_witness import note
        note(db, name, json.loads(previous), state, live.witness, time.time())
        from .native_savings import confirmation
        confirmation(db, name, live, json.loads(previous), state)


def pin_held(journal: Journal, name: str, state: State, live: Evidence) -> None:
    """A change held since before the pins existed gets its pin while its route is still proven (#1910)."""
    raw = encode([state.binding, live.recovery_targets])
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=rw", uri=True, timeout=5)) as db, db:
        db.execute("INSERT OR IGNORE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                   (RECOVERY_TARGET+name, encode([digest(raw), raw]), time.time()))


async def advance(journal: Journal, name: str, port: Port, now: float, live: Evidence,
                  profile: dict[str, Any], current: Callable[[], None]) -> str:
    c = live.conditions
    require(live.qualified and live.rollout and live.continuity and live.exclusive and live.independent
            and c.frame.entry == journal.entry and c.frame.zone == "main" and live.generation > 0
            and 0 <= now - c.frame.observed <= 120, "unqualified")
    item, original, state = await journal.hass.async_add_executor_job(record, journal, name, live)
    previous = encode(asdict(state))
    if live.recovery_targets and state.changes and state.count and not state.pending and state.phase != "recovery":
        # record() just proved that the live route is the one that was journaled.
        await journal.hass.async_add_executor_job(pin_held, journal, name, state, live)

    async def persist() -> None:
        current()
        await journal.hass.async_add_executor_job(save, journal, name, previous, state, live)
        try:
            current()
        except Blocked:
            if state.pending and state.sent == now and still_allowed():
                await unsent()
            raise

    def still_allowed() -> bool:
        """A withdrawn permission is never replayed. A new cycle reading withdraws nothing."""
        try:
            return port.read().permitted
        except Blocked as error:
            return str(error) == "cycle_changed"

    async def unsent() -> None:
        """Something changed right after the note was made, so nothing goes out: take the note back.

        Without this the function waits for an answer to a command that was never sent."""
        written, before = encode(asdict(state)), State(**json.loads(previous))
        before.revision = state.revision
        await journal.hass.async_add_executor_job(save, journal, name, written, before, live)

    async def lifecycle(action: str, phase: str) -> str:
        state.phase = phase
        await persist()
        await port.legacy(action, original)
        return phase

    current()
    phase = state.phase
    if phase == "recovery" and live.legacy == "standalone" and live.rollback:
        # Stop after a manual takeover: ownership ends once every target reads its
        # original value again, for example after a local restore at the unit.
        values = dict(zip(c.targets, c.readings, strict=True))
        # A new runtime can accept a new report sequence after a clock
        # correction. Its measurement must still postdate the last durable
        # effect (and its confirmation), not just be fresh in the new clock.
        require(live.drained and not live.cleanup and live.mode in ("act", "ask")
                and 0 < state.sent < c.frame.observed and state.held_since < c.frame.observed
                and 0 < state.generation < live.generation
                and all(values.get(s["entity"]) == s["before"] for s in state.changes), "recovery_required")
        state.phase, state.changes, state.count, state.pending = "standalone", [], 0, 0
        state.returning, state.until, state.held_since = False, 0, 0
        await persist()
        return "stopped"
    require(phase != "recovery", "recovery_required")
    if live.legacy == "standalone":
        require(phase == "standalone" and live.drained and live.mode in ("act", "ask") and not live.cleanup,
                "conflicting_owner")
        if not state.changes and live.rollback:
            return "stopped"
        return await execute(live, item, state, port, now, persist)
    if phase == "restored":
        return "restored"
    # The published timing blueprint grants control only for dynamic tariffs.
    # An injected qualification cannot extend that authority to fixed-rate Act.
    # Preserve pending confirmations and allow the original settings to return.
    if name == PRICE and c.day.get("price_kind") == "fixed":
        live = replace(live, return_due=True)
    if phase == "legacy":
        if name == HOT and c.role in ("switch", "performance") and not plan(item, c, now):
            return c.veto or "emhass_dhw_waiting"
        # Do not stop a working controller while the replacement is vetoed.
        # Apply this only to new transfers. Obligations still need readback and return.
        if c.veto or live.return_due:
            return c.veto or "release_pending"
        require(profile["source"] == "imported" and not profile["reason"]
                and profile["scope"] == live.scope, "profile_changed")
        require(live.mode == "advise" or live.permitted, "protected")
        require(live.legacy == "enabled" and live.drained and not live.rollback, "legacy_busy")
        return await lifecycle("disable", "disabling")
    if phase == "deleting" and live.legacy == "disabled" and live.cleanup_reason == "removal_denied":
        # The owner guarantees a final refusal. An unknown outcome must stay fenced.
        state.phase = "retained"
        await persist()
        return "cleanup_pending"
    if phase in ("disabling", "deleting", "recreating", "enabling"):
        expected, after = {"disabling": ("disabled", "native"), "deleting": ("absent", "removed"),
                           "recreating": ("disabled", "handback_pending"), "enabling": ("enabled", "restored")}[phase]
        require(live.legacy == expected and live.drained, "handoff_unconfirmed")
        state.phase = after
        await persist()
        return after
    require(live.drained and live.legacy == ("absent" if phase == "removed" else "disabled"),
            "conflicting_owner")
    if phase == "handback_pending" and not live.rollback:
        return "handback_pending"
    if not state.changes:
        if live.rollback:
            if phase == "removed":
                return await lifecycle("recreate_disabled", "recreating")
            return await lifecycle("enable", "enabling")
        if (live.cleanup and phase == "native" and live.permitted and live.mode in ("ask", "act")
                and not c.veto and not live.return_due):
            return await lifecycle("remove_disabled", "deleting")
        if live.mode == "advise":
            return "advisory"
    return await execute(live, item, state, port, now, persist)


def _stop_ends(live: Evidence, item: FeatureCopy, state: State, now: float) -> str:
    """Why heating must come back, "" to keep it off. Frost and a cold room count at once."""
    why = room_release(live.conditions.frame, stop_prefs(item), now - state.held_since)
    key = (live.entry, item.feature, state.held_since)
    if why == "sensor" and now - _BLIND.setdefault(key, now) < BLIND_S:
        return ""
    _BLIND.pop(key, None)
    return why


async def execute(live: Evidence, item: FeatureCopy, state: State, port: Port, now: float,
                  persist: Callable[[], Awaitable[None]]) -> str:
    c, name = live.conditions, item.feature
    values = dict(zip(c.targets, c.readings, strict=True))
    prefs = dict(item.inputs)
    stopped = (name in (ROOM, MILD) and bool(state.changes) and state.changes[0]["after"] == "off"
               and state.changes[0]["entity"].partition(".")[0] in ("climate", "switch"))
    own_tank_intent = c.tank_own_c is not None and bool(state.changes) and c.tank_held_c == state.changes[0]["after"]
    # Independent unit feedback can be UNSURE while a new *external* RAM
    # intent is being applied. Never mistake that target for our old command.
    if (c.tank_own_c is not None and state.changes and c.tank_held_c is not None
            and c.tank_held_c >= 0 and not own_tank_intent):
        state.phase = "recovery"
        await persist()
        return "manual_takeover"
    if state.pending:
        limit = CLOUD_S if c.role == "schedule" and live.slow else SLOW_S if live.slow else 120
        if live.generation <= state.generation or c.frame.observed <= state.sent:
            if now - state.sent > limit:
                state.phase = "recovery"
                await persist()
                return "readback_timeout"
            return "waiting_readback"
        done = matches(values, replace(state, count=state.count + state.pending))
        if live.slow and not done:
            # The controller and the unit both still show the old value. The command may be under way.
            if now - state.sent <= limit:
                return "waiting_readback"
            if c.tank_own_c is not None and state.pending > 0:
                # The unit did not follow our verified RAM intent: give its own curve back.
                if not own_tank_intent:
                    state.phase = "recovery"
                    await persist()
                    return "readback_timeout"
                state.count, state.pending, state.returning, state.sent = 1, -1, True, now
                state.generation, state.last = live.generation, f"refused:{now}"
                await persist()
                await port.send(*Change(**state.changes[0]).service(True))
                return "returning"
            if state.pending < 0 and (stopped or c.tank_own_c is not None or (c.role == "schedule" and matches(values, state))):
                state.pending = 0       # heating, or the user's own schedule, must come back: send it again
                await persist()
                return "waiting_readback"
            if c.role == "schedule" and matches(values, state):
                # Daikin still has the original after all this time: nothing was changed.
                state.changes, state.pending, state.until = [], 0, 0
                await persist()
                return "readback_timeout"
        state.count += state.pending
        state.pending = 0
        # A late confirmation by the unit itself is still a confirmation.
        if (now - state.sent > limit and not live.slow) or not done:
            state.phase = "recovery"
        elif not state.count:
            state.changes = []
            state.returning = False
        elif state.count == len(state.changes):
            state.held_since = now
        await persist()
        return state.phase if state.phase == "recovery" else "confirmed"
    if c.tank_own_c is not None and state.count and c.readings == (OWN,):
        # ESPAltherma, or the user, already gave the curve back. Nothing of DCM is left.
        state.changes, state.count, state.until, state.returning = [], 0, 0, False
        state.last = f"released:{now}"
        await persist()
        return "idle"
    if c.tank_own_c is not None and state.count and c.readings == (UNSURE,):
        # The unit may restart without losing ESPAltherma's own exact intent.
        # Neither an unverified nor an absent RAM hold proves we still own it.
        if not own_tank_intent:
            state.phase = "recovery"
            await persist()
            return "manual_takeover"
        values[c.targets[0]] = state.changes[0]["after"]
    if not matches(values, state):
        state.phase = "recovery"
        await persist()
        return "manual_takeover"
    if not state.changes:
        if live.paused:
            return PAUSED
        steps = plan(item, c, now)
        if not steps:
            return c.veto or "idle"
        # A release arriving between handoff and dispatch wins over a fresh
        # proposal, including one previously approved through Ask.
        if live.return_due:
            return "release_pending"
        if name == HOT:
            ended, _, at = state.last.partition(":")
            if ended in ("refused", "released") and now - float(at) < TANK_PAUSE_S:
                return "readback_timeout" if ended == "refused" else "already_applied"
            if c.tank_request and state.last.startswith(c.tank_request.rsplit(":", 3)[0] + ":"):
                return "already_applied"
            state.last = c.tank_request
        state.changes = [asdict(step) for step in steps]
        state.until = c.slot.end if c.slot else 0
        if name == HOT and c.role == "schedule":
            from .engine import dhw_move
            state.until = dhw_move.decide(now=now, **c.move)["move"]["until_ts"]
    # A release partway through a curve must unwind only confirmed points.
    if name == CURVE and live.return_due and state.count:
        state.returning = True
    if state.count == len(state.changes):
        release = live.return_due or (state.until > 0 and now >= state.until)
        # Missing the original planning window is normal after a move.
        # Loss of reserve or a conflicting mandate instead requires restoration.
        if name == HOT and prefs.get("learned_timing"):
            release = release or c.restore_schedule
        elif name == HOT and c.regret:
            release, state.last = True, f"released:{now}"       # one change of mind a day part, no back and forth
        if name == HOT and state.last.startswith("tank:"):
            release = (release or state.last != c.tank_request or
                       (c.role == "target" and c.slot is not None and c.slot.tank_c is not None
                        and c.slot.tank_c >= state.changes[0]["after"]))
        if name == GUARD:
            release = not c.frame.learning and c.settled
        if name == ROOM:
            if stopped:
                release = bool(_stop_ends(live, item, state, now))
            else:
                release = (now - state.held_since >= prefs["min_on_minutes"] * 60
                           and room_advice(c.frame, (item,), now) == "consider_stop")
        if name in (MILD, SCHEDULE):
            if stopped:
                release = bool(_stop_ends(live, item, state, now))
            elif "quiet_hours" in prefs:
                release = release or not quiet_hold(prefs, c.frame, now)
            else:
                release = (now - state.held_since >= prefs["min_hold_minutes"] * 60 and
                           (c.frame.outdoor_c <= prefs["turnover_fallback"] or c.frame.room_c <= prefs["target_temp"]))
        if not release and not live.rollback and not live.paused:
            return "holding"
        state.returning = True
    undo = live.rollback or live.paused
    if undo or (name == GUARD and state.count and not c.frame.learning and c.settled):
        state.returning = True
    # A rollback restores the original values. It needs the reserve, not a
    # forward permit or a fresh planning frame.
    # Turning heating back on is always the safe direction (#1535).
    resume = stopped and state.returning
    urgent = resume and room_release(c.frame, stop_prefs(item), now - state.held_since) in ("frost", "sensor")
    require((undo and state.returning) or resume
            or (live.permitted and _fresh(replace(c.frame, learning=False) if name == GUARD else c.frame, now)),
            "protected")
    if not state.returning:
        require(live.reserve >= 2 * len(state.changes) - state.count + int(prefs.get("min_write_budget", 0)),
                "write_reserve")
        if state.count:
            initial = {s["entity"]: s["before"] for s in state.changes}
            before = replace(c, readings=tuple(initial.get(t, v) for t, v in values.items()))
            require([asdict(step) for step in plan(item, before, now)] == state.changes,
                    "plan_changed")
    else:
        require(live.reserve >= state.count, "return_reserve")
    index = state.count - 1 if state.returning else state.count
    command = Change(**state.changes[index])
    ticket = digest(encode([state.binding, state.revision, state.changes, index, state.returning,
                            c.frame.revision, c.frame.forecast, state.until, c.curve_request, c.tank_request]))
    # Consent can outlive telemetry refreshes,
    # but never an actual change in binding, command, controller or time window.
    # This digest only relaxes equality of observation timestamps, not the
    # freshly recomputed admission checks above or the short dispatch deadline.
    intent = digest(encode([live.entry, live.scope, live.device, name, item.digest, state.binding,
                            state.revision, state.changes, index, state.returning,
                            c.backend, c.role, state.until, c.curve_request, c.tank_request,
                            (c.slot.kind, c.slot.start, c.slot.end) if c.slot else None]))
    approved = (live.approved in (ticket, intent) or live.approved_intent == intent) and 0 <= now - live.approved_at <= 30
    approved = approved or live.held_intent == intent
    # A bounded native DHW approval includes returning its exact independently
    # confirmed change. The durable journal, not a new proposal or approval,
    # proves ownership; the checks above still require matching live values,
    # the pinned binding, return reserve and the applicable safety gates.
    own_tank_return = (name == HOT and live.legacy == "standalone"
                       and state.returning and state.count == len(state.changes) == 1
                       and state.held_since > 0 and state.until > 0
                       and state.last.startswith(("tank:oneoff:", "tank:extra:", "tank:learned:"))
                       and c.role in ("target", "switch", "performance"))
    # An administrator's Stop is the answer for the return. Forward changes always ask.
    if (live.mode == "ask" and not ((live.stopping or live.paused) and state.returning)
            and not own_tank_return and not urgent and not approved):
        # The request stays the same while only the measurements refresh.
        port.offer(intent, command, state.returning)
        if isinstance(port, Services) and port.notice_offer is not None:
            port.notice_offer(intent, command, state.returning)
        return "ask:" + intent
    if not state.returning and now < starts(c, name):
        return APPROVED if live.mode == "ask" else "idle"
    if name == SUN and not state.returning and c.sun_missing:
        return "waiting_for_sun"
    # The user may have changed the schedule in the Onecta app since the last read.
    require(live.proven, "cloud_check")
    if name == CURVE and not state.returning:
        require(live.reserve > 50, "curve_budget")
    if name == CURVE and not state.count:
        require(c.curve_request != state.last, "already_applied")
        state.last = c.curve_request
    if name in (ROOM, MILD, SUN, PRICE):
        state.last = SLOW if live.slow else ""
    state.pending = -1 if state.returning else 1
    state.sent, state.generation = now, live.generation
    await persist()
    await port.send(*command.service(state.returning))
    return "returning" if state.returning else "sending"


def matches(values: dict[str, Any], state: State) -> bool:
    return all(values[step["entity"]] == (step["after"] if i < state.count else step["before"])
               for i, step in enumerate(state.changes))


async def sweep(journal: Journal, profiles: dict[str, Any], ports: dict[str, Port], now: float,
                active: Callable[[], bool] | None = None) -> dict[str, str]:
    """Run on startup and subsequent native scans. A missing adapter cannot grant control."""
    result: dict[str, str] = {}
    by_target: dict[str, list[str]] = {}
    snapshots: dict[str, Evidence] = {}
    routes = ports.copy()
    for key, port in routes.items():
        snapshots[key] = port.read()
        for target in snapshots[key].conditions.targets:
            by_target.setdefault(target, []).append(key)
    fingerprints = {key: encode(asdict(value)) for key, value in snapshots.items()}

    def current() -> None:
        require((active is None or active()) and routes == ports and all(
            encode(asdict(port.read())) == fingerprints[key] for key, port in routes.items()), "installation_changed")

    for name in ORDER:
        if name not in routes:
            row = profiles[name]
            result[name] = row["reason"] or ("qualification_required" if row["source"] == "imported" else "no_original")
            continue
        try:
            live = snapshots[name]
            # A different entity ID does not imply a different actuator.
            # Check every peer before either candidate can persist intent.
            require(not any(coupled(name, peer) for peer in snapshots)
                    and all(len(by_target[t]) == 1 for t in live.conditions.targets),
                    "resource_in_use")
            result[name] = await advance(journal, name, routes[name], now, live, profiles[name], current)
        except Blocked as error:
            result[name] = str(error)
        except (ValueError, IndexError, KeyError, TypeError, sqlite3.Error, OSError, HomeAssistantError):
            result[name] = "recovery_required"
    return result
