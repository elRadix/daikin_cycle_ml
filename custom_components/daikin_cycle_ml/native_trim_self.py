"""Comfort Trim without a signing gateway: the heat pump itself confirms the water offset (#1653).

Onecta sends, and P1/P2 reads the same offset on the bus. Nothing else counts: Onecta shows
what it was asked, and the water setpoint also moves with the weather. The way back is held to
the same proof, so an offset that was not seen to return stays open.

Everything that is needed to put the user's own offset back is stored before the
command is sent. So a restart, a lost sensor or a removed source ends the same way:
DCM goes on where it was, or puts the own offset back.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, replace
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
from .engine.native_trim_advice import preheat, room_target
from .native_execution import FEATURE
from .native_fleet import announcer
from .native_journal import Record, encode
from .native_liveness import POLLED_S, reported
from .native_p1p2 import is_deviation
from .native_provider import Blocked, Provider, require
from .native_routes import Route, observe

if TYPE_CHECKING:
    from .native_autonomy import Mandate
    from .native_runtime import NativeRuntime

_LOGGER = logging.getLogger(__name__)
CONFIRM_S = 900.0     # a change the heat pump has not shown by then goes back
SETTLE_S = 300.0      # a cloud value can show the previous offset for a poll
RETRY_S = 6 * 3600.0  # longest wait before an unconfirmed return is sent again
LOST_S = 1800.0       # without a check for this long, the own offset goes back
WAITS = ("no_safe_step", "readiness_or_override", "heating_protection", "predicted_comfort_recovery",
         "scheduled_reheat_overlap", "protect_tank_reserve", "night_setback", "settings_unresolved")


def eligible(runtime: NativeRuntime, backend: str, sensor: str) -> bool:
    """Does P1/P2 read this Onecta offset? A signing gateway keeps its own, stricter way."""
    if backend != "onecta" or not is_deviation(runtime.hass, er.async_get(runtime.hass).async_get(sensor)):
        return False
    field = runtime.live.field
    return FEATURE not in field.pins and FEATURE not in field.sources


@dataclass(frozen=True)
class Line:
    """The Onecta offset, and the reading on the bus that confirms it."""

    target: str
    sensor: str

    def offset(self, hass: HomeAssistant, now: float) -> float:
        """The offset now, when control and reading agree and both still report."""
        route = Route("onecta", "offset", (self.target,), (self.sensor,), "", "", True)
        value = float(observe(hass, route, now)[0][0])
        state = hass.states.get(self.target)
        assert state
        require(now - reported(hass, state, now) <= POLLED_S, "feedback_disagrees_or_stale")
        return value

    def shown(self, hass: HomeAssistant) -> float | None:
        """What the control shows, whatever the reading says."""
        state = hass.states.get(self.target)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        return _num(state.state)


def line(row: Record, sensor: str) -> Line:
    return Line(json.loads(row.original)["inputs"]["offset_entity"], sensor)


async def _send(runtime: NativeRuntime, row: Record, link: Line, value: float) -> None:
    tracker = runtime.tracker
    cb.note(tracker.state, now=time.time(), backend="onecta", automation=json.loads(row.original)["entity"])
    tracker._save()
    payload = {"entity_id": link.target, "value": value}
    if tell := announcer(runtime):
        tell("number.set_value", payload)
    try:
        await runtime.hass.services.async_call("number", "set_value", payload, blocking=True)
    except (HomeAssistantError, TimeoutError) as error:
        # The stored command stays open: it is confirmed, sent back or sent again later.
        _LOGGER.warning("Comfort trim: the controller refused a command (%s)", type(error).__name__)


async def _return(runtime: NativeRuntime, row: Record, link: Line, now: float) -> Record:
    command = json.loads(row.command)
    # Sent again after 15 minutes, then after twice as long each time.
    command.update(sent=now, tries=command["tries"] + 1 if row.phase == "returning" else 0)
    row = await runtime.journal.advance(row, "returning", command=encode(command))
    await _send(runtime, row, link, command["before"])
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
            answered = link.offset(hass, now) == command["before" if returning else "wanted"]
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
        return await _return(runtime, row, link, now)
    return row


async def _start(runtime: NativeRuntime, row: Record, mandate: Mandate, site: Provider) -> Record:
    """Store the change and the way back, then send it."""
    before, sample, now = site.before.offset.magnitude, site.before, time.time()
    link = line(row, mandate.sensor)
    require(before == mandate.baseline, "baseline_changed")
    if mandate.ask is not None:
        require(mandate.ask == site.wanted.magnitude and mandate.ask_demand == emhass_loop.identity(site.demand),
                "stale_proposal")
    if not permits(runtime.hass, row.entry, site.wanted.magnitude - before):
        raise Blocked("no_safe_step")
    token = uuid4().hex
    command = dict(id=token, before=before, wanted=site.wanted.magnitude, unit=site.wanted.unit.value, sent=now,
                   demand=emhass_loop.identity(site.demand),
                   heat={key: getattr(sample, key) for key in ("power_step", "room_c", "room_peak_c", "room_ceiling_c")})
    row = await runtime.journal.advance(row, "sending", claim=("proposal:" + token,), command=encode(command),
                                        mode=site.mode.value)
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
    status["autonomous"] = "running"
    return row


async def rescue(runtime: NativeRuntime) -> bool:
    """The normal check has not run for half an hour, for example because the source is gone."""
    now = time.time()
    if now - runtime.trim_checked < LOST_S:
        return False
    from .native_autonomy import Mandate

    runtime.trim_checked = now
    row = await runtime.journal.read()
    if row is None or not row.autonomy or not row.command:
        return False
    mandate = Mandate.load(row)
    if not mandate.self_checked:
        return False
    if not mandate.stopping:
        _tell(runtime, "DCM could not check the heat pump for 30 minutes, so it sends your own water offset back.")
        mandate = replace(mandate, stopping=True, stopped_at=now)
        row = await runtime.journal.advance(row, row.phase, autonomy=mandate.dump())
    await settle(runtime, row, mandate, {})
    return True
