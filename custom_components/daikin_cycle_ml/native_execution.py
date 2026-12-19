"""Entry-local Comfort Trim execution. Transport success never closes a hold."""
from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import entity_registry as er

from .engine.native_control_admission_policy import (
    AuthorityMatch, ScopedActGrant, ScopedAskGrant, SelectedDecisionFacts, match_scoped_authority,
)
from .engine.native_control_contracts import (
    AskConsentPreflight, BindingSnapshot, MonotonicStamp, Quantity, SelectedAskReplaySnapshot,
    VersionedScalarProposal, binding_matches, sample_fresh, scalar_ask_consent_preflight,
    within_window,
)
from .engine.native_trim_advice import TrimSample, offset_advice
from .engine.native_trim_preferences import TrimPreview
from .emhass_shared import permits
from .native_journal import Journal, Record, digest, encode

FEATURE = "damped_lwt_comfort_trim"


@dataclass(frozen=True)
class Request:
    proposal: VersionedScalarProposal
    grant: ScopedAskGrant | ScopedActGrant


@dataclass(frozen=True)
class Selection:
    """Selected afresh under the installation lock, independent of the request."""

    request: Request
    facts: SelectedDecisionFacts
    replay: SelectedAskReplaySnapshot | None
    sample: TrimSample
    return_reserved: bool


@dataclass(frozen=True)
class Feedback:
    binding: BindingSnapshot
    proposal_id: str
    sequence: int
    observed: MonotonicStamp
    value: Quantity
    independent: bool
    signed_at: float | None = None


@dataclass(frozen=True)
class ReturnPermit:
    binding: BindingSnapshot
    proposal_id: str
    sequence: int
    issued: MonotonicStamp
    ttl: float
    owner_and_budget_verified: bool


class Evidence(Protocol):
    """Trusted commissioning boundary. Never obtained from service payloads."""

    def now(self) -> MonotonicStamp: ...
    def select(self) -> Selection | None: ...
    def reading(self) -> Feedback | None: ...
    def release(self) -> ReturnPermit | None: ...


def admitted(plan: TrimPreview, request: Request, live: Selection | None, now: MonotonicStamp) -> bool:
    if live is None or live.return_reserved is not True:
        return False
    facts, selected = live.facts, live.request
    if (facts.feature != FEATURE or facts.configured_mode is not plan.requested_mode
            or live.sample.offset != facts.current_prior.value or live.sample.limits != facts.current_prior.limits
            or not binding_matches(plan.selection.binding, facts.capability.capability.binding)
            or offset_advice(plan, live.sample, now) != request.proposal.requested
            or match_scoped_authority(facts, selected.proposal, request.proposal, selected.grant,
                                      request.grant, now) is not AuthorityMatch.EXACT_SCOPE_MATCH):
        return False
    if isinstance(request.grant, ScopedAskGrant):
        return (isinstance(selected.grant, ScopedAskGrant)
                and scalar_ask_consent_preflight(selected.grant.consent, request.grant.consent, live.replay,
                                                facts.capability, facts.current_prior, now)
                is AskConsentPreflight.EXACT_PREFLIGHT_MATCH)
    return True


def route_id(plan: TrimPreview) -> str:
    selection = plan.selection
    return digest(repr((selection, plan.source_sha256, plan.preferences, plan.limits)))


class Execution:
    """One transition per observation. Never redispatch a recovered marker."""

    def __init__(self, hass: HomeAssistant, journal: Journal, plan: TrimPreview,
                 source: Evidence, owner: Callable[[], bool]) -> None:
        self.hass, self.journal, self.plan = hass, journal, plan
        self.source, self.owner = source, owner
        self.binding = plan.selection.binding

    def _bound(self, row: Record) -> bool:
        endpoint = self.binding.endpoint
        target = self.plan.selection.target
        registered = er.async_get(self.hass).async_get(target)
        state = self.hass.states.get(target)
        return bool(self.owner() and self.plan.selection.entry_id == row.entry and row.route == route_id(self.plan)
                    and self.plan.requested_mode and row.mode == self.plan.requested_mode.value
                    and target == endpoint.channel and registered and registered.disabled_by is None
                    and (registered.id, registered.device_id, registered.config_entry_id) ==
                    (endpoint.registry_id, endpoint.device_id, endpoint.config_entry_id)
                    and state and state.state not in ("unknown", "unavailable")
                    and (endpoint.backend, state.domain) in {("p1p2", "climate"), ("onecta", "number"),
                                                           ("espaltherma_v2", "number")})

    async def _send(self, amount: float) -> None:
        target = self.plan.selection.target
        domain = target.split(".")[0]
        service, key = ("set_temperature", "temperature") if domain == "climate" else ("set_value", "value")
        context = Context()
        signal = getattr(self.source, "dispatching", None)
        if signal is not None:
            signal(context.id)
        async with asyncio.timeout(10):
            await self.hass.services.async_call(domain, service, {"entity_id": target, key: amount}, blocking=True, context=context)

    async def start(self, row: Record, request: Request) -> Record:
        if (row.phase != "active" or not self._bound(row)
                or not admitted(self.plan, request, self.source.select(), self.source.now())):
            return row
        p = request.proposal
        change = p.requested.magnitude - p.prior.value.magnitude
        if not permits(self.hass, row.entry, change):
            return row
        keys: tuple[str, ...] = ("proposal:" + p.proposal_id,)
        if isinstance(request.grant, ScopedAskGrant):
            keys += ("consent:" + request.grant.consent.consent_id,)
        command = encode(dict(id=p.proposal_id, before=p.prior.value.magnitude, wanted=p.requested.magnitude,
                              unit=p.requested.unit.value, issued=self.source.now().seconds, epoch=p.issued.epoch))
        try:
            pending = await self.journal.advance(row, "sending", claim=keys, command=command,
                                                 sequence=p.prior.header.sequence)
        except sqlite3.IntegrityError:
            # The transaction rolled back. A consumed grant cannot create a new command.
            return row
        try:
            still = (permits(self.hass, row.entry, change) and self._bound(pending)
                     and admitted(self.plan, request, self.source.select(), self.source.now()))
        except ValueError:
            # A guard that raises after the durable claim must not strand a
            # command that was never sent. The claim stays consumed.
            await self.journal.advance(pending, "active", command="")
            raise
        if not still:
            return await self.journal.advance(pending, "active", command="")
        await self._send(p.requested.magnitude)
        return pending

    def _observed(self, row: Record, *, held: bool = False) -> Feedback | None:
        live = self.source.reading()
        cmd = json.loads(row.command)
        now = self.source.now()
        if (live is None or live.independent is not True or not self._bound(row)
                or not binding_matches(live.binding, self.binding) or live.proposal_id != cmd["id"]
                or type(live.sequence) is not int or live.sequence < row.sequence + (0 if held else 1)
                or live.observed.epoch != cmd["epoch"] or live.observed.seconds <= cmd["issued"]
                or not sample_fresh(live.observed, 30, now) or live.value.unit.value != cmd["unit"]
                or type(live.value.magnitude) not in (int, float) or live.value.magnitude != cmd["before" if row.phase == "returning" else "wanted"]):
            return None
        return live

    def _can_return(self, row: Record, permit: ReturnPermit | None, reading: Feedback) -> bool:
        return (permit is not None and permit.owner_and_budget_verified is True
                and binding_matches(permit.binding, self.binding) and permit.proposal_id == reading.proposal_id
                and permit.sequence == reading.sequence and within_window(permit.issued, permit.ttl, self.source.now())
                and self._observed(row, held=True) == reading)

    async def reconcile(self, row: Record) -> Record:
        held = row.phase == "held"
        reading = self._observed(row, held=held)
        if reading is None:
            return row
        if not held:
            if row.phase == "returning":
                return await self.journal.advance(row, "active", command="", sequence=reading.sequence)
            command = row.command
            if reading.signed_at is not None:
                command = encode({**json.loads(command), "applied_at": reading.signed_at})
            return await self.journal.advance(row, "held", sequence=reading.sequence, command=command)
        permit = self.source.release()
        if not self._can_return(row, permit, reading):
            return row
        command = json.loads(row.command)
        command["issued"] = self.source.now().seconds
        pending = await self.journal.advance(row, "returning", sequence=reading.sequence, command=encode(command))
        try:
            still = self.source.release() == permit and self._can_return(row, permit, reading)
        except ValueError:
            await self.journal.advance(pending, "held", command=row.command)
            raise
        if not still:
            return await self.journal.advance(pending, "held", command=row.command)
        await self._send(command["before"])
        return pending
