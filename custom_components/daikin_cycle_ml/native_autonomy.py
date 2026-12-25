"""One revocable, installation-scoped Comfort Trim mandate. No default enrollment."""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, replace
from typing import Any, TYPE_CHECKING

from homeassistant.auth.models import User
from homeassistant.core import State, callback
from homeassistant.helpers import device_registry as dr

from .blueprint_support import _num
from .engine.native_control_admission_policy import ConfiguredMode
from .native_device import discover_trim, enroll_trim, verify_trim
from .native_execution import FEATURE, Feedback, ReturnPermit, Selection, route_id
from .native_journal import Record, digest, encode
from .native_prediction import defer
from .native_room_night import lowers
from .engine.native_trim_advice import preheat
from . import emhass_loop
from .native_provider import Blocked, Provider, number, require

if TYPE_CHECKING:
    from .native_runtime import NativeRuntime


@dataclass(frozen=True)
class Mandate:
    user: str
    sensor: str
    scope: str
    baseline: float
    since: float
    stopping: bool = False
    stopped_at: float = 0
    automatic: bool = False
    ask: float | None = None
    generation: str = ""
    signed: bool = False
    feedback_revision: str | None = None
    ask_demand: str | None = None
    self_checked: bool = False

    def dump(self) -> str:
        data = asdict(self)
        if self.feedback_revision is None:
            del data["feedback_revision"], data["ask_demand"]
        if not self.signed:
            del data["signed"]
        if not self.self_checked:
            del data["self_checked"]
        if not self.automatic:
            del data["automatic"], data["ask"], data["generation"]
        return encode(data)

    @classmethod
    def load(cls, row: Record) -> Mandate:
        return cls(**json.loads(row.autonomy))


def scope(site: Provider) -> str:
    """Bind the permission to stable facts, excluding per-command generations."""
    entry = site.runtime.entry
    device = dr.async_get(site.hass).async_get(site.route.target.device)
    require(device, "missing_device")
    return digest(encode([1, entry.entry_id, site.original, site.backend, asdict(site.route.target),
                          getattr(device, "model"), getattr(device, "sw_version"), getattr(device, "hw_version"),
                          asdict(site.route.feedback), repr(site.route.limits), repr(site.route.budget),
                          entry.data.get("model"), entry.data.get("source_type"), entry.data.get("p1p2_prefix")]))


def eligible(site: Provider, row: Record) -> bool:
    return bool(row.phase == "restored" and not row.command and not row.autonomy
                and site.mode is ConfiguredMode.ACT and site.confirmed_at and site.repeated == {False, True}
                and 0 <= time.monotonic() - site.confirmed_at <= 600
                and row.original == site.original and row.route == route_id(site.plan))


async def enable(runtime: NativeRuntime, site: Provider, row: Record, msg: dict[str, Any]) -> None:
    require(eligible(site, row) and msg.get("authorize_unattended") is True
            and msg.get("verified_independent_reports") is True, "verified_act_trial_required")
    site.verify()
    require(site.value() == site.before.offset and site.reading() is not None
            and runtime.hass.states.is_state(site.selected.automation_id, "on"), "trial_changed")
    binding = scope(site)
    mandate = Mandate(site.user, site.route.feedback.entity, binding, site.before.offset.magnitude, time.time(),
                      feedback_revision=runtime.entry.options.get(emhass_loop.LOOP),
                      signed=await enroll_trim(site, binding))
    await runtime.journal.advance(row, "shadow", autonomy=mandate.dump(), route="", mode="off")
    runtime.inhibit = False
    runtime.detach()
    runtime.schedule()


async def disable(runtime: NativeRuntime, row: Record) -> Record:
    require(row.autonomy, "not_enrolled")
    stopping = replace(Mandate.load(row), stopping=True, stopped_at=time.time())
    saved = await runtime.journal.advance(row, row.phase, autonomy=stopping.dump())
    runtime.schedule()
    return saved


class Autonomous(Provider):
    """Reuse supervised admission and transport. Only the qualified sensor can confirm."""

    def __init__(self, runtime: NativeRuntime, row: Record, mandate: Mandate) -> None:
        super().__init__(runtime, row, mandate.user, mandate.sensor, standby=True)
        self.mandate = mandate
        self.admin: User | None = None
        self.edge: State | None = None
        self.conflict = False
        self.returning = False
        self.sent_mono = self.allow_return_until = 0.0
        self.verified()

    def verified(self) -> None:
        self.verify()
        expected = ConfiguredMode.ASK if self.mandate.ask is not None else ConfiguredMode.ACT
        if self.mandate.automatic:
            from .native_background import feedback
            require(feedback(self.runtime, self.backend, self.target, native=self.native) == self.mandate.sensor, "binding_changed")
        require(self.mode is expected and scope(self) == self.mandate.scope, "commission_changed")
        discover_trim(self, self.mandate.scope)

    def stopping(self) -> bool:
        return (self.runtime.inhibit or self.mandate.stopping or not self.admin
                or not self.admin.is_active or not self.admin.is_admin)

    def authorized(self, row: Record) -> bool:
        self.verified()
        return row.autonomy == self.mandate.dump() and row.original == self.original and row.entry == self.selected.entry_id

    def rollback(self) -> bool:
        return self.stopping()

    def veto(self) -> str | None:
        coordinator = self.runtime.tracker.coordinator
        day = getattr(coordinator, "day_plan", None) or {}
        water = (getattr(coordinator, "dhw_usage", None) or {}).get("comfort_plan") or {}
        target = self.room_target()
        limits = {limit.name: limit.value for limit in self.plan.limits}
        if target is None:
            return "settings_unresolved"
        if self.runtime.water_first:
            return "protect_tank_reserve"
        if self.wanted.magnitude > self.before.offset.magnitude and lowers(coordinator) is not None:
            return "night_setback"            # no warmer water while Room start/stop lets the room cool (#1642)
        return defer(day, water, time.time(), target, limits["deadband"],
                     limits["cooldown_hours"] * 3600, self.wanted.magnitude - self.before.offset.magnitude)

    def select(self) -> Selection | None:
        if self.stopping() or self.conflict or self.veto():
            return None
        return super().select()

    @callback
    def writer(self, event: Any) -> None:
        from .control import _call_entities

        data = event.data.get("service_data") or {}
        if event.context.id != self.context_id and self.target in _call_entities(data):
            self.conflict = True
            self.runtime.schedule()

    def dispatching(self, context_id: str) -> None:
        self.returning = self.permit is not None
        require(not self.conflict and (self.returning or not self.stopping()), "dispatch_fenced")
        if self.mandate.signed:
            verify_trim(self, self.sent_at)
        self.sent_mono = time.monotonic()
        self.edge = None
        super().dispatching(context_id)

    @callback
    def changed(self, event: Any) -> None:
        """Latch the first transition. An intervening value cannot be forgotten."""
        if self.sent_at:
            old, new = event.data["old_state"], event.data["new_state"]
            if (not old or not new or new.context.user_id or new.context.parent_id
                    or new.context.id == self.context_id or new.attributes.get("retained")
                    or new.attributes.get("assumed_state") or new.attributes.get("restored")):
                self.conflict = True
            elif old.state != new.state:
                prior = self.wanted if self.returning else self.before.offset
                if self.edge is not None or _num(old.state) != prior.magnitude:
                    self.conflict = True
                self.edge = new
                expected = self.before.offset if self.returning else self.wanted
                if _num(new.state) != expected.magnitude:
                    self.conflict = True
        self.runtime.schedule()

    def observe(self, row: Record) -> None:
        """Require a device transition and a subsequent fresh report on the proved route."""
        actuator, state = self.states()
        now = time.time()
        sending = row.phase != "held"
        if sending and time.monotonic() - self.sent_mono > 120:
            self.conflict = True
        require(not self.conflict and self.sent_at and json.loads(row.command)["id"] == self.token,
                "uncertain_command")
        report = self.report_time()
        require(self.edge and self.edge.last_changed == state.last_changed and self.repeated_reading(state)
                and 0 <= now - report <= 30 and self.edge.context.id != actuator.context.id,
                "waiting_for_independent_report")
        expected = self.before.offset if self.returning else self.wanted
        require(self.edge and self.value() == expected and number(self.edge.state) == expected.magnitude, "feedback_mismatch")
        signed_at = None
        requested = False
        if self.mandate.signed:
            evidence = verify_trim(self, self.sent_at, confirmed_return=self.returning)
            signed_at = evidence.measured
            requested = evidence.release or evidence.rollback
        self.witness = state
        self.packet = Feedback(self.binding, self.token, row.sequence + int(sending), self.now(), expected, True, signed_at)
        if not sending:
            self.check_return()
            limits = {limit.name: limit.value for limit in self.plan.limits}
            room, target = number(self.protections().get("room_c")), self.room_target()
            direction = self.wanted.magnitude - self.before.offset.magnitude
            due = time.monotonic() - self.sent_mono >= limits["cooldown_hours"] * 3600
            self.permit = None
            # A confirmed Act trim belongs to one solve and slot. The usual
            # independent readback and return permit are mandatory even on loss.
            settled = self.demand != emhass_loop.current(self.hass, self.selected.entry_id)
            # A normal correction must still return on entering the band.
            # Only a step originally approved for preheat may remain inside.
            band = limits["deadband"]
            # Without a target nothing is reached yet: the time above still ends it.
            holding = target is None or (preheat(self.before, target, band)
                                         and preheat(replace(self.before, room_c=room), target, band))
            release = (requested or self.stopping() or due or settled
                       or (target is not None and direction * (target - room) <= band and not holding))
            if self.mandate.ask is not None:
                # Ask leaves the ordinary return to the user. A stop, a revoked
                # admin or a signed rollback (a stopping mandate) still returns.
                release = self.stopping() or time.monotonic() < self.allow_return_until
            if release:
                self.permit = ReturnPermit(self.binding, self.token, row.sequence, self.now(), 15, True)

    def propose(self) -> None:
        """Never reuse an earlier proposal, including one refused after its durable claim."""
        require(not self.conflict, "other_writer")
        require(self.mandate.feedback_revision == self.runtime.entry.options.get(emhass_loop.LOOP),
                "commission_changed")
        self.approval = self.permit = self.packet = self.witness = None
        self.sent_at = 0
        if self.mandate.signed:
            verify_trim(self)
        self.prepare()
        require(self.before.offset.magnitude == self.mandate.baseline, "baseline_changed")
        if reason := self.veto():
            raise Blocked(reason)
        if self.mandate.ask is not None:
            require(self.mandate.ask == self.wanted.magnitude and 0 <= time.time() - self.mandate.since < 30
                    and self.mandate.ask_demand == emhass_loop.identity(self.demand),
                    "stale_proposal")
        self.approve()


async def drive(runtime: NativeRuntime, row: Record, status: dict[str, Any]) -> Record:
    mandate = Mandate.load(row)
    if mandate.self_checked:
        from . import native_trim_self

        return await native_trim_self.drive(runtime, row, mandate, status)
    status["autonomous"] = "stopping" if mandate.stopping else "waiting"
    admin = await runtime.hass.auth.async_get_user(mandate.user)
    expired = (mandate.ask is not None and not row.command and
               (mandate.generation != runtime.generation or not 0 <= time.time() - mandate.since < 30))
    sample = runtime.live.field.samples.get(FEATURE) if mandate.signed else None
    rollback = (sample and sample.report.authority.binding == mandate.scope and sample.report.rollback)
    if not mandate.stopping and (rollback or expired or runtime.inhibit or not admin or not admin.is_admin or not admin.is_active):
        mandate = replace(mandate, stopping=True, stopped_at=time.time())
        row = await runtime.journal.advance(row, row.phase, autonomy=mandate.dump())
    if mandate.stopping and row.phase in ("shadow", "restored"):
        return await finish(runtime, row, status)
    site = runtime.provider
    if not isinstance(site, Autonomous):
        if row.native and row.command:
            # Rediscover the signed receive path for manual recovery only.
            # Do not attach a writer or infer continuity across a restart.
            Autonomous(runtime, row, mandate)
            raise Blocked("interrupted_handoff")
        # A restarted process cannot establish continuity across an outstanding effect.
        require(not row.command and (row.phase in ("active", "shadow")
                or (mandate.stopping and row.phase in ("disabled", "disabling", "fenced", "enabling"))),
                "interrupted_handoff")
        site = Autonomous(runtime, row, mandate)
        if row.phase != "shadow":
            row = await runtime.journal.advance(row, row.phase, route=route_id(site.plan))
        runtime.provider = site
        runtime.commission(site.sensor_commission())
    site.admin, site.mandate = admin, mandate
    site.verified()
    transfer = runtime.transfer
    if transfer is None or not runtime.current():
        raise Blocked("owner_lost")
    if mandate.stopping and row.phase == "disabling" and transfer._legacy(row) == "on":
        # Stop won the race after the durable marker but before the HA toggle.
        row = await runtime.journal.advance(row, "restored", mode="off")
        return await finish(runtime, row, status)
    if row.command:
        try:
            site.observe(row)
        except Blocked as error:
            if str(error) in ("feedback_disagrees_or_stale", "feedback_mismatch", "missing_measurement",
                              "unavailable_or_optimistic"):
                site.conflict = True
            raise
    elif row.phase in ("shadow", "active") and not site.stopping():
        try:
            site.propose()
        except Blocked as error:
            if str(error) not in ("no_safe_step", "readiness_or_override", "heating_protection",
                                  "predicted_comfort_recovery", "scheduled_reheat_overlap", "protect_tank_reserve",
                                  "night_setback", "settings_unresolved"):
                raise
            status["reason"] = str(error)
            if transfer.owns(row):
                status.update(mode=row.mode, autonomous="idle")
            return row
    updated = await transfer.advance(row)
    if mandate.ask is not None and updated.phase == "active" and row.phase == "returning":
        return await disable(runtime, updated)
    if updated.phase == "restored":
        return await finish(runtime, updated, status)
    if transfer.owns(updated):
        status.update(mode=updated.mode, autonomous="stopping" if site.stopping() else "running")
    return updated


async def finish(runtime: NativeRuntime, row: Record, status: dict[str, Any]) -> Record:
    saved = await runtime.journal.advance(row, row.phase, autonomy="")
    runtime.detach()
    status.update(autonomous="off", mode="off")
    return saved

async def reconcile_stopped(runtime: NativeRuntime, row: Record, user: str, msg: dict[str, Any]) -> None:
    """Close a manually restored obligation, never send a replacement equipment command."""
    mandate = Mandate.load(row)
    # A self-checked change puts itself back and needs no manual closing.
    require(not mandate.self_checked and mandate.stopping and row.command and msg.get("verified_local_restore") is True
            and msg.get("ticket") == digest(row.bytestring())[:32], "stale_recovery")
    site = Autonomous(runtime, row, mandate)
    sensor = site.states()[1]
    if row.native:
        site.verified()
        verify_trim(site, mandate.stopped_at)
    require((row.native or runtime.hass.states.is_state(site.selected.automation_id, "off"))
            and site.value().magnitude == msg.get("measured") == mandate.baseline == json.loads(row.command)["before"]
            and not sensor.context.user_id and not sensor.context.parent_id and not sensor.attributes.get("retained")
            and sensor.last_reported.timestamp() > mandate.stopped_at
            and 0 <= time.time() - sensor.last_reported.timestamp() <= 30, "original_not_confirmed")
    # Keep a durable, proposal-specific audit marker. The next scan still has
    # to check saved + loaded blueprint agreement before enabling legacy control.
    await runtime.journal.advance(row, "fenced", mode="off", command="", route=route_id(site.plan),
                                  claim=("manual_return:" + user + ":" + json.loads(row.command)["id"],))
    runtime.detach()
    runtime.schedule()
