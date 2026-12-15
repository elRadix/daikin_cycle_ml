"""Test-only NC0 sequencing skeleton with independently owned injected ports.

No concrete journal, decision policy, adapter or dispatch implementation lives
here. Final revalidation and the synchronous fake handoff must share the same
authoritative transaction seam; checking, unlocking, and then handing off is
not an implementation of that port. This file must never be imported in runtime.
"""

from collections.abc import Callable
from concurrent.futures import CancelledError
from dataclasses import dataclass, replace
from enum import Enum, auto
from typing import cast

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    BackendEvidence,
    matches_mock_backend,
)
from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    AuthorityMatch,
    DecisionStatus,
    ScopedActGrant,
    ScopedAskGrant,
    SelectedDecisionFacts,
    evaluate_effective_decision,
    match_scoped_authority,
)
from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    AskConsentPreflight,
    BindingSnapshot,
    MonotonicStamp,
    Quantity,
    ScalarCapabilityStatus,
    SelectedAskReplaySnapshot,
    VersionedScalarProposal,
    scalar_ask_consent_preflight,
    scalar_capability_shape,
)
from tests.native_mock_journal import (
    Action,
    FakeReservationStore,
    Fault,
    FixtureEligibility,
    Reservation,
    Result,
    Snapshot,
)


class Phase(Enum):
    """Result of one local journal step, never a dispatch permission."""

    NEW = auto()
    EXISTING = auto()
    DENIED = auto()
    UNKNOWN = auto()


@dataclass(frozen=True)
class Step[Record]:
    phase: Phase
    record: Record | None = None


class FakeReceipt(Enum):
    """A fake transport acknowledgment is not independent device readback."""

    ACK = auto()
    UNKNOWN = auto()


class GatewayStatus(Enum):
    DENIED = auto()
    EXISTING = auto()
    PREPARE_UNKNOWN = auto()
    MARKER_UNKNOWN = auto()
    HANDOFF_OUTCOME_UNKNOWN = auto()
    AWAITING_MOCK_READBACK = auto()


@dataclass(frozen=True)
class GatewayPorts[Request, Prepared, Marker, Envelope]:
    """Contract skeleton; adapters to the actual test ports remain separate.

    final_handoff must call the supplied callback at most once only after the
    exact newly acknowledged marker, current journal-scoped owner/nonce, and
    independent policy/authority all pass final validation under the same guard.
    It must not invoke the callback for a restored or prior marker. Its return
    value is not a readback and cannot be saved as one.
    """

    reserve: Callable[[Request], Step[Prepared]]
    mark: Callable[[Request, Prepared], Step[Marker]]
    final_handoff: Callable[[Request, Marker, Callable[[Envelope], FakeReceipt]], None]
    fake_backend: Callable[[Envelope], FakeReceipt]


def run_mock_gateway[Request, Prepared, Marker, Envelope](
    request: Request,
    ports: GatewayPorts[Request, Prepared, Marker, Envelope],
) -> GatewayStatus:
    """Sequence an isolated fake attempt; no automatic retry or restore."""

    prepared = ports.reserve(request)
    if prepared.phase is Phase.UNKNOWN:
        return GatewayStatus.PREPARE_UNKNOWN
    if prepared.phase is Phase.EXISTING:
        return GatewayStatus.EXISTING
    if prepared.phase is not Phase.NEW or prepared.record is None:
        return GatewayStatus.DENIED

    marked = ports.mark(request, prepared.record)
    if marked.phase is Phase.UNKNOWN:
        return GatewayStatus.MARKER_UNKNOWN
    if marked.phase is Phase.EXISTING:
        return GatewayStatus.EXISTING
    if marked.phase is not Phase.NEW or marked.record is None:
        return GatewayStatus.DENIED

    accepting = True
    entered = False
    receipt = FakeReceipt.UNKNOWN

    def handoff_once(envelope: Envelope) -> FakeReceipt:
        nonlocal entered, receipt
        if not accepting or entered:
            return FakeReceipt.UNKNOWN
        entered = True
        receipt = ports.fake_backend(envelope)
        return receipt

    try:
        ports.final_handoff(request, marked.record, handoff_once)
    except (TimeoutError, CancelledError):
        # The marker is already committed and an attempted handoff is not
        # necessarily distinguishable from a lost synchronous receipt.
        return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    finally:
        accepting = False

    if not entered:
        return GatewayStatus.DENIED
    if receipt is FakeReceipt.ACK:
        return GatewayStatus.AWAITING_MOCK_READBACK
    return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN



type ScopedGrant = ScopedAskGrant | ScopedActGrant


@dataclass(frozen=True)
class MockRequest:
    action: Action
    proposal: VersionedScalarProposal
    grant: ScopedGrant | None


@dataclass(frozen=True)
class MockSelectedContext:
    """Independent synthetic fixtures reselected at every boundary."""

    action: Action
    proposal: VersionedScalarProposal
    facts: SelectedDecisionFacts
    grant: ScopedGrant | None
    replay: SelectedAskReplaySnapshot | None
    backend: BackendEvidence
    backend_max_age_s: int | float
    now: MonotonicStamp
    expires_at: int
    stopped: bool = False


@dataclass(frozen=True)
class MockEnvelope:
    action: Action
    binding: BindingSnapshot
    marker_revision: int


def _quantity_matches(left: Quantity, right: Quantity) -> bool:
    return (
        type(left) is Quantity
        and (type(left.magnitude) is int or type(left.magnitude) is float)
        and left.unit is right.unit
        and left.magnitude == right.magnitude
    )


def _current_selected(
    request: MockRequest,
    current: MockSelectedContext,
    *,
    before_reservation: bool,
) -> bool:
    if (
        current.stopped is not False
        or request.action != current.action
        or type(current.now.seconds) is not int
        or type(current.expires_at) is not int
        or type(current.backend_max_age_s) not in (int, float)
        or not 0 <= current.backend_max_age_s <= 2**63 - 1
        or not 0 <= current.now.seconds < current.expires_at <= 2**63 - 1
    ):
        return False

    facts = current.facts
    selected = current.proposal
    declared = request.proposal
    decision = evaluate_effective_decision(facts, selected, declared, current.now).status
    # The current journal claim domain is Ask nonce only. Act's pure
    # eligibility/grant checks do not authorize reuse of that domain.
    if decision is not DecisionStatus.ASK_ELIGIBLE:
        return False
    action = request.action
    selected_capability = facts.capability
    binding = selected_capability.capability.binding
    if (
        action.owner.resource != binding.resource
        or action.owner.fence != binding.fence
        or action.owner.principal_scope != facts.principal_scope
        or action.action_id != selected.proposal_id
        or not _quantity_matches(action.original, facts.current_prior.value)
        or not _quantity_matches(action.wanted, selected.requested)
        or not matches_mock_backend(binding, current.backend, action.wanted, now=current.now,
                                    max_age_s=current.backend_max_age_s)
    ):
        return False
    backend_capability = replace(selected_capability, capability=replace(
        selected_capability.capability, limits=current.backend.limits,
    ))
    if scalar_capability_shape(selected_capability, backend_capability) is not ScalarCapabilityStatus.DECLARED_EXPECTED:
        return False

    if type(current.grant) is not ScopedAskGrant or type(request.grant) is not ScopedAskGrant:
        return False
    if current.grant.consent.consent_id != action.nonce:
        return False
    if before_reservation and scalar_ask_consent_preflight(
        current.grant.consent, request.grant.consent, current.replay,
        selected_capability, facts.current_prior, current.now,
    ) is not AskConsentPreflight.EXACT_PREFLIGHT_MATCH:
        return False
    return match_scoped_authority(facts, selected, declared, current.grant, request.grant, current.now) is (
        AuthorityMatch.EXACT_SCOPE_MATCH
    )


def _step(result: Result, row: Reservation | None, success: Result) -> Step[Reservation]:
    if result is success:
        return Step(Phase.NEW, row)
    if result is Result.EXISTING:
        return Step(Phase.EXISTING, row)
    if result is Result.UNKNOWN:
        return Step(Phase.UNKNOWN)
    return Step(Phase.DENIED)


def run_integrated_mock_gateway(
    request: MockRequest,
    journal: FakeReservationStore,
    select_current: Callable[[], MockSelectedContext],
    fake_backend: Callable[[MockEnvelope], FakeReceipt],
    *,
    reserve_fault: Fault = Fault.NONE,
    mark_fault: Fault = Fault.NONE,
) -> GatewayStatus:
    """Integrate actual pure Ask policy/backend checks with the test-only journal.

    Selected fixtures and stop changes must originate in the independent
    simulator; final selection runs under the journal guard and must not
    re-enter it. Only deterministic changes at fixture boundaries are modeled. No ACK here constitutes observed equipment state.
    """

    prepared_revision = -1
    marker_revision = -1

    def reserve(candidate: MockRequest) -> Step[Reservation]:
        nonlocal prepared_revision
        current = select_current()
        if not _current_selected(candidate, current, before_reservation=True):
            return Step(Phase.DENIED)
        revision = journal.snapshot.revision
        gate = FixtureEligibility(current.action, current.action.owner, revision, cast(int, current.now.seconds), current.expires_at)
        result, row = journal.reserve(candidate.action, gate, reserve_fault)
        prepared_revision = revision + 1
        return _step(result, row, Result.PREPARED)

    def mark(candidate: MockRequest, prepared: Reservation) -> Step[Reservation]:
        nonlocal marker_revision
        current = select_current()
        if not _current_selected(candidate, current, before_reservation=False):
            return Step(Phase.DENIED)
        gate = FixtureEligibility(current.action, current.action.owner, prepared_revision,
                                  cast(int, current.now.seconds), prepared.expires_at)
        if current.expires_at != prepared.expires_at:
            return Step(Phase.DENIED)
        result, row = journal.mark_dispatch_risk(candidate.action, gate, mark_fault)
        marker_revision = prepared_revision + 1
        return _step(result, row, Result.DISPATCH_RISK)

    def final(candidate: MockRequest, marked: Reservation, invoke: Callable[[MockEnvelope], FakeReceipt]) -> None:
        def guarded(snapshot: Snapshot, row: Reservation) -> bool:
            current = select_current()
            if (
                row != marked
                or candidate.action.nonce not in snapshot.claims
                or current.expires_at != row.expires_at
                or not _current_selected(candidate, current, before_reservation=False)
                or type(row.marked_at) is not int
                or current.now.seconds < row.marked_at
            ):
                return False
            binding = current.facts.capability.capability.binding
            return invoke(MockEnvelope(row.action, binding, snapshot.revision)) is FakeReceipt.ACK

        journal.with_current_dispatch_risk(candidate.action, marker_revision, guarded)

    return run_mock_gateway(request, GatewayPorts(reserve, mark, final, fake_backend))
