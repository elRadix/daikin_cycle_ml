"""Comfort Trim without a signing gateway: the heat pump itself confirms the water offset (#1653).

Onecta sends, and P1/P2 reads the same offset on the bus. Or P1/P2 sends (#1462): then the heat
pump's own answer must show the offset and its water target taking the same step. That is only used
where this heat pump has shown it both ways. Nothing else counts: a controller shows what it was
asked, and the water setpoint also moves with the weather. The way back is held to the same proof,
so an offset that was not seen to return stays open.

Everything that is needed to put the user's own offset back is stored before the
command is sent. So a restart, a lost sensor or a removed source ends the same way:
DCM goes on where it was, or puts the own offset back.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from dataclasses import asdict, dataclass, replace
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from . import emhass_loop
from .blueprint_support import _num
from .emhass_shared import permits
from .engine import control_budget as cb
from .engine.native_trim_advice import offset_advice, preheat, room_target
from .native_execution import FEATURE
from .native_fleet import announcer
from .native_journal import Record, encode
from .native_liveness import POLLED_S, reported
from .native_ownership import shared_device
from .native_p1p2 import is_deviation
from .native_p1p2_receipts import ANSWER_S, SKEW, TTL, Receiver, proven, receiver_of, steady
from .native_provider import Blocked, channel, require
from .native_routes import Route, observe

if TYPE_CHECKING:
    from .native_autonomy import Autonomous, Mandate
    from .native_runtime import NativeRuntime

_LOGGER = logging.getLogger(__name__)
CONFIRM_S = 900.0     # a change the heat pump has not shown by then goes back
SETTLE_S = 300.0      # a cloud value can show the previous offset for a poll
RETRY_S = 6 * 3600.0  # longest wait before an unconfirmed return is sent again
MOVING_S = 600.0      # longest wait for a still water target before the own offset goes back
LOST_S = 1800.0       # without a check for this long, the own offset goes back
WAITS = ("no_safe_step", "readiness_or_override", "heating_protection", "predicted_comfort_recovery",
         "scheduled_reheat_overlap", "protect_tank_reserve", "night_setback", "settings_unresolved", "water_target_moving")


def _gateway(runtime: NativeRuntime) -> bool:
    return FEATURE in runtime.live.field.pins or FEATURE in runtime.live.field.sources


def unproven(runtime: NativeRuntime, target: str) -> bool:
    """The heat pump's answers arrive, but it has not shown yet that it acts on a new offset."""
    bus = receiver_of(runtime.hass, target)
    return bool(bus and bus.answers and not _gateway(runtime) and not proven(runtime, target))


def eligible(runtime: NativeRuntime, backend: str, target: str, sensor: str) -> bool:
    """Can P1/P2 confirm this offset? A signing gateway keeps its own, stricter way."""
    if _gateway(runtime):
        return False
    if backend == "p1p2":
        return proven(runtime, target)
    return backend == "onecta" and is_deviation(runtime.hass, er.async_get(runtime.hass).async_get(sensor))


@dataclass(frozen=True)
class Line:
    """The offset that DCM changes, and the reading on the bus that confirms it."""

    target: str
    sensor: str
    backend: str = "onecta"

    def receiver(self, hass: HomeAssistant) -> Receiver:
        found = receiver_of(hass, self.target)
        require(found, "p1p2_receipt_unavailable")
        assert found
        return found

    def offset(self, hass: HomeAssistant, now: float) -> float:
        """The offset now, when control and reading agree and both still report."""
        if self.backend == "p1p2":
            return float(self.receiver(hass).reading(now).offset.value)
        route = Route("onecta", "offset", (self.target,), (self.sensor,), "", "", True)
        value = float(observe(hass, route, now)[0][0])
        state = hass.states.get(self.target)
        assert state
        require(self.shown(hass, now) == value, "feedback_disagrees_or_stale")
        return value

    def confirmed(self, hass: HomeAssistant, now: float, command: dict[str, Any], returning: bool) -> bool:
        """Does the heat pump use the offset that was sent?"""
        old, new = command["before"], command["wanted"]
        if returning:
            old, new = new, old
        if self.offset(hass, now) != new:
            return False
        if self.backend != "p1p2":
            # An unchanged baseline from before the return may still agree
            # with Onecta while the first command is in flight. A current
            # value alone is not a readback of this effect.
            feedback = hass.states.get(self.sensor)
            assert feedback
            since = command.get("back", command["sent"]) if returning else command["sent"]
            return bool(since < feedback.last_reported.timestamp() <= now)
        bus = self.receiver(hass)
        if not bus.answers or bus.answers[-1].value != new or not -SKEW <= now - bus.answers[-1].measured <= TTL:
            return False
        if returning and 0 < bus.still <= command["begun"] and bus.answers[-1].measured - command["sent"] > ANSWER_S:
            return True                 # it never left the own offset, so there is nothing to return
        since = command.get("back", command["sent"]) if returning else command["sent"]
        # An independently observed later manual return can resolve recovery, but a
        # late outward step cannot confirm the original automatic command.
        step = bus.step
        return bool(step and step.measured >= since - SKEW
                    and (step.before, step.wanted) == (old, new)
                    and bus.answers[-1].water == step.water
                    and (returning or step.confirmed <= since + ANSWER_S + SKEW))

    def moving(self, hass: HomeAssistant, now: float) -> bool:
        """A step next to a change by the weather proves nothing, so P1/P2 waits for a still target."""
        return self.backend == "p1p2" and steady(list(self.receiver(hass).answers), now) is None

    def shown(self, hass: HomeAssistant, now: float | None = None) -> float | None:
        """What the control reliably shows, whatever the independent reading says."""
        state = hass.states.get(self.target)
        if state is None or state.state in ("unknown", "unavailable") or any(
                state.attributes.get(flag) for flag in ("retained", "assumed_state", "restored")):
            return None
        now = time.time() if now is None else now
        age = now - reported(hass, state, now)
        if age < 0 or (self.backend == "onecta" and age > POLLED_S):
            return None
        return _num(state.attributes.get("temperature") if self.backend == "p1p2" else state.state)


def line(row: Record, sensor: str) -> Line:
    inputs = json.loads(row.original)["inputs"]
    return Line(inputs["offset_entity"], sensor, inputs["backend"])


def recovery_binding(site: Autonomous) -> dict[str, Any]:
    """The physical channels at the moment this effect was authorized."""
    return {"target": asdict(site.route.target), "feedback": asdict(site.route.feedback)}


def recovery_matches(runtime: NativeRuntime, row: Record, link: Line, command: dict[str, Any],
                     *, confirm: bool = False) -> bool:
    """Return only to the same actuator; only the same independent sensor may close it.

    A source outage must not prevent restoring its original setting, but an
    entity ID reassigned to another registry row/device is not the original
    equipment. Legacy pending effects need their existing mandate re-proved.
    """
    try:
        binding = command.get("recovery_binding")
        if binding is None:
            from .native_autonomy import Autonomous, Mandate

            binding = recovery_binding(Autonomous(runtime, row, Mandate.load(row)))
        if not isinstance(binding, dict):
            return False
        target = channel(runtime.hass, link.target, "mqtt" if link.backend == "p1p2" else "daikin_onecta")
        if binding.get("target") != asdict(target) or shared_device(runtime.hass, row.entry, target.device):
            return False
        if not confirm:
            return True
        feedback = channel(runtime.hass, link.sensor, "mqtt")
        return binding.get("feedback") == asdict(feedback) and not shared_device(runtime.hass, row.entry, feedback.device)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return False


async def _send(runtime: NativeRuntime, row: Record, link: Line, value: float) -> None:
    tracker = runtime.tracker
    cb.note(tracker.state, now=time.time(), backend=link.backend, automation=json.loads(row.original)["entity"])
    tracker._save()
    domain, service, field = (("climate", "set_temperature", "temperature") if link.backend == "p1p2"
                              else ("number", "set_value", "value"))
    payload = {"entity_id": link.target, field: value}
    if tell := announcer(runtime):
        tell(f"{domain}.{service}", payload)
    try:
        await runtime.hass.services.async_call(domain, service, payload, blocking=True)
    except (HomeAssistantError, TimeoutError) as error:
        # The stored command stays open: it is confirmed, sent back or sent again later.
        _LOGGER.warning("Comfort trim: the controller refused a command (%s)", type(error).__name__)


async def _return(runtime: NativeRuntime, row: Record, link: Line, now: float) -> Record:
    command = json.loads(row.command)
    # Sent again after 15 minutes, then after twice as long each time.
    again = row.phase == "returning"
    command.update(sent=now, back=command.get("back", now), tries=command["tries"] + 1 if again else 0)
    row = await runtime.journal.advance(row, "returning", command=encode(command))
    # Ownership may disappear while committing the return marker. A manual
    # value must never be replaced by the command we were about to return.
    shown = link.shown(runtime.hass)
    if (runtime.current() and recovery_matches(runtime, row, link, command)
            and shown in (command["before"], command["wanted"])
            and not (again and link.backend == "p1p2" and shown == command["before"])):
        await _send(runtime, row, link, command["before"])      # the same value again would prove nothing
    return row


async def _close(runtime: NativeRuntime, row: Record, *, release: bool) -> Record:
    changes: dict[str, Any] = dict(command="")
    if release:
        changes.update(autonomy="", mode="off", route="")
    return await runtime.journal.advance(row, "restored" if release else "active", **changes)


def _tell(runtime: NativeRuntime, text: str) -> None:
    _LOGGER.warning("Comfort trim: %s", text)
    persistent_notification.async_create(
        runtime.hass, text, title="Daikin Cycle ML · Comfort trim",
        notification_id=f"dcm_native_{runtime.entry.entry_id}_trim_stopped")


def _due(runtime: NativeRuntime, row: Record, mandate: Mandate, command: dict[str, Any], now: float) -> bool:
    """Is it time to put the own offset back?"""
    if mandate.ask is not None:
        return False            # the user decides, see ask_return
    prefs = json.loads(row.original)["inputs"]
    if now - command["applied_at"] >= float(prefs["cooldown_hours"]) * 3600:
        return True
    if command["demand"] != emhass_loop.identity(emhass_loop.current(runtime.hass, runtime.entry.entry_id)):
        return True
    from .planner_automation import _cycle_states

    cycle = _cycle_states(runtime.hass).get(runtime.entry.entry_id)
    auto = (cycle.attributes.get("automation") or {}) if cycle else {}
    room, target = _num(auto.get("room_c")), room_target(prefs, auto)
    if room is None or target is None:
        return False            # until rescue or the time above ends it
    band = float(prefs["deadband"])
    warm: Any = SimpleNamespace(**command["heat"])
    held: Any = SimpleNamespace(**{**command["heat"], "room_c": room})
    if preheat(warm, target, band) and preheat(held, target, band):
        return False
    return bool((command["wanted"] - command["before"]) * (target - room) <= band)


async def settle(runtime: NativeRuntime, row: Record, mandate: Mandate, status: dict[str, Any]) -> Record:
    """Follow one sent change until the own offset is back. Needs only what was stored with it."""
    hass, now = runtime.hass, time.time()
    link, command = line(row, mandate.sensor), json.loads(row.command)
    status.update(mode=row.mode, autonomous="stopping" if mandate.stopping else "running")
    if not recovery_matches(runtime, row, link, command):
        status["reason"] = "binding_changed"
        return row
    shown = link.shown(hass)
    if shown is None:
        status["reason"] = "target_offline"
        return row
    returning = row.phase == "returning"
    late = now - command["sent"] > min(CONFIRM_S * 2 ** min(command.get("tries", 0), 5), RETRY_S)
    state = hass.states.get(link.target)
    assert state
    moved = shown not in (command["before"], command["wanted"]) or (row.phase == "held" and shown != command["wanted"])
    if moved:
        # Someone chose another offset. That is theirs, so DCM lets go and stops.
        if now - max(command["sent"], state.last_changed.timestamp()) < SETTLE_S:
            status["reason"] = "feedback_disagrees"
            return row
        _tell(runtime, "The water offset was changed outside DCM. DCM leaves it as it is. "
              "Allow Comfort trim again in the Planner when you want it back.")
        status.update(mode="off", autonomous="off", reason="manual_takeover")
        return await _close(runtime, row, release=True)
    if row.phase != "held":
        try:
            answered = recovery_matches(runtime, row, link, command, confirm=True) and link.confirmed(hass, now, command, returning)
        except Blocked as error:
            status["reason"], answered = str(error), False
        if answered and returning:
            status.pop("reason", None)
            if command["tries"]:
                _tell(runtime, "The heat pump confirms your own water offset again.")
            return await _close(runtime, row, release=mandate.stopping or mandate.ask is not None)
        if answered:
            status.pop("reason", None)
            return await runtime.journal.advance(row, "held", command=encode({**command, "applied_at": now}))
        if late and returning:
            # Not seen on the bus: the change stays open, whatever Onecta shows.
            if not command["tries"]:
                _tell(runtime, f"DCM sent your own water offset ({command['before']:g}) back, but P1/P2 does not confirm "
                      "it. Check the offset on the heat pump. DCM tries again and keeps this open until P1/P2 shows it.")
            return await _return(runtime, row, link, now)
        if late and not returning:
            _tell(runtime, "The heat pump did not show the new water offset within 15 minutes, so DCM sent your own "
                  "offset back. Check the controllers in Configure → Main and backup controller.")
            mandate = replace(mandate, stopping=True, stopped_at=now)
            row = await runtime.journal.advance(row, row.phase, autonomy=mandate.dump())
            return await _return(runtime, row, link, now)
    if not returning and (mandate.stopping or (row.phase == "held" and _due(runtime, row, mandate, command, now))):
        try:
            moving = link.moving(hass, now)
        except Blocked:
            moving = False              # without readings there is nothing to wait for
        if moving and now - command.setdefault("due", now) < MOVING_S:
            status["reason"] = "water_target_moving"
            changed = encode(command) != row.command
            return await runtime.journal.advance(row, row.phase, command=encode(command)) if changed else row
        return await _return(runtime, row, link, now)
    return row


async def _start(runtime: NativeRuntime, row: Record, mandate: Mandate, site: Autonomous) -> Record:
    """Store the change and the way back, then send it."""
    before, sample, now = site.before.offset.magnitude, site.before, time.time()
    tick = time.monotonic()
    link = line(row, mandate.sensor)
    require(before == mandate.baseline, "baseline_changed")
    if mandate.ask is not None:
        require(mandate.ask == site.wanted.magnitude and mandate.ask_demand == emhass_loop.identity(site.demand),
                "stale_proposal")
    if not permits(runtime.hass, row.entry, site.wanted.magnitude - before):
        raise Blocked("no_safe_step")
    require(not link.moving(runtime.hass, now), "water_target_moving")
    token = uuid4().hex
    command = dict(id=token, before=before, wanted=site.wanted.magnitude, unit=site.wanted.unit.value, sent=now, begun=now,
                   demand=emhass_loop.identity(site.demand), recovery_binding=recovery_binding(site),
                   heat={key: getattr(sample, key) for key in ("power_step", "room_c", "room_peak_c", "room_ceiling_c")})
    prior = row
    row = await runtime.journal.advance(row, "sending", claim=("proposal:" + token,), command=encode(command),
                                        mode=site.mode.value)
    # The durable claim is not permission to send after a stop, unload, new
    # reading or changed protection. The claim stays consumed even if unsent.
    try:
        require(runtime.current() and not site.stopping() and not site.veto(), "no_safe_step")
        if mandate.ask is not None:
            require(mandate.generation == runtime.generation and 0 <= time.time() - mandate.since < 30
                    and time.monotonic() - tick < 30 - (now - mandate.since), "stale_proposal")
        current = site.measure()
        require(current.offset == sample.offset
                and recovery_matches(runtime, row, link, command, confirm=True)
                and offset_advice(site.current_plan(), current, site.now()) == site.wanted
                and permits(runtime.hass, row.entry, site.wanted.magnitude - before)
                and not link.moving(runtime.hass, time.time()), "no_safe_step")
    except Blocked:
        return await runtime.journal.advance(row, prior.phase, command="", mode=prior.mode)
    await _send(runtime, row, link, site.wanted.magnitude)
    return row


async def drive(runtime: NativeRuntime, row: Record, mandate: Mandate, status: dict[str, Any]) -> Record:
    from .native_autonomy import Autonomous

    admin = await runtime.hass.auth.async_get_user(mandate.user)
    expired = mandate.ask is not None and not row.command and (
        mandate.generation != runtime.generation or not 0 <= time.time() - mandate.since < 30)
    if not mandate.stopping and (expired or runtime.inhibit or not admin or not admin.is_admin or not admin.is_active):
        mandate = replace(mandate, stopping=True, stopped_at=time.time())
        row = await runtime.journal.advance(row, row.phase, autonomy=mandate.dump())
    status["autonomous"] = "stopping" if mandate.stopping else "waiting"
    runtime.trim_checked = time.time()
    if row.command:
        return await settle(runtime, row, mandate, status)
    if mandate.stopping:
        status.update(autonomous="off", mode="off")
        return await _close(runtime, row, release=True)
    require(runtime.current(), "owner_lost")
    status["mode"] = "ask" if mandate.ask is not None else "act"
    site = Autonomous(runtime, row, mandate)
    require(site.self_checked, "commission_changed")
    site.admin = admin
    try:
        site.prepare()
        if reason := site.veto():
            raise Blocked(reason)
        row = await _start(runtime, row, mandate, site)
    except Blocked as error:
        if str(error) not in WAITS:
            raise
        status.update(reason=str(error), autonomous="idle")
        return row
    if row.phase != "sending":
        status.update(reason="readiness_or_override", autonomous="idle")
    else:
        status["autonomous"] = "running"
    return row


async def rescue(runtime: NativeRuntime) -> bool:
    """The normal check has not run for half an hour, for example because the source is gone."""
    now = time.time()
    if now - runtime.trim_checked < LOST_S:
        return False
    from .native_autonomy import Mandate

    try:
        row = await runtime.journal.read()
    except (sqlite3.Error, OSError, ValueError):
        # The recovery obligation is unknown, not absent. Retry next scan
        # rather than crashing the refresh or postponing it for 30 minutes.
        return False
    if row is None or not row.autonomy or not row.command:
        runtime.trim_checked = now
        return False
    try:
        mandate = Mandate.load(row)
        if not mandate.self_checked:
            runtime.trim_checked = now
            return False
        if not mandate.stopping:
            mandate = replace(mandate, stopping=True, stopped_at=now)
            row = await runtime.journal.advance(row, row.phase, autonomy=mandate.dump())
            _tell(runtime, "DCM could not check the heat pump for 30 minutes, so it sends your own water offset back.")
        await settle(runtime, row, mandate, {})
    except (sqlite3.Error, OSError, ValueError):
        # A failed durable transition or return attempt is not supervision.
        # Leave the obligation and retry next scan.
        return False
    runtime.trim_checked = now
    return True
