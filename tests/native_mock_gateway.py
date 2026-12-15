"""Test-only NC0 sequencing skeleton with independently owned injected ports.

No concrete journal, decision policy, adapter or dispatch implementation lives
here. Final revalidation and the synchronous fake handoff must share the same
authoritative transaction seam; checking, unlocking, and then handing off is
not an implementation of that port. This file must never be imported in runtime.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import CancelledError
from dataclasses import dataclass, replace
from enum import Enum, auto
from typing import TYPE_CHECKING, cast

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
    QuantityLimits,
    Role,
    ScalarCapabilityStatus,
    SelectedAskReplaySnapshot,
    VersionedScalarProposal,
    binding_matches,
    sample_fresh,
    scalar_ask_consent_preflight,
    scalar_capability_shape,
)
from tests.native_mock_journal import (
    ActClaimKey,
    ActEligibility,
    Action,
    ActSelection,
    AdmittedEvent,
    CorrelatedMockReadback,
    FakeReservationStore,
    Fault,
    FixtureEligibility,
    Reservation,
    RestoreRequest,
    Result,
    SelectedMockScope,
    SelectedRestore,
    Snapshot,
)

if TYPE_CHECKING:
    from tests.native_mock_endpoint_journal import EndpointJournalSource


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
    MOCK_ADMISSION_RECORDED = auto()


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
    final_handoff: Callable[[Request, Marker, Callable[[Envelope], FakeReceipt]], GatewayStatus | None]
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
        recorded_status = ports.final_handoff(request, marked.record, handoff_once)
    except (TimeoutError, CancelledError):
        # The marker is already committed and an attempted handoff is not
        # necessarily distinguishable from a lost synchronous receipt.
        return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    finally:
        accepting = False

    if recorded_status is not None:
        return recorded_status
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
class MockActReadiness:
    """Independent readiness and backtest evidence for the selected binding."""

    binding: BindingSnapshot
    policy_revision: int
    ready: bool
    backtest_passed: bool
    readiness_observed: MonotonicStamp
    backtest_observed: MonotonicStamp
    max_age_s: int


@dataclass(frozen=True)
class MockActBudget:
    """Independently selected cost and protected restore reserve in fixture ticks."""

    action: Action
    policy_revision: int
    observed: MonotonicStamp
    max_age_s: int
    available: int
    operation_cost: int
    restore_reserve: int


@dataclass(frozen=True)
class MockActEvidence:
    selection: ActSelection
    readiness: MockActReadiness
    budget: MockActBudget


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
    act_evidence: MockActEvidence | None = None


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


def _act_evidence_matches(action: Action, current: MockSelectedContext, binding: BindingSnapshot) -> bool:
    evidence = current.act_evidence
    key = action.act_key
    if (
        # This fixture proves only a separately selected absolute LWT
        # scalar. Numeric cap values do not prove cap enable or typed undo.
        binding.endpoint.role is not Role.LWT_ABSOLUTE
        or type(key) is not ActClaimKey
        or key.resource != action.owner.resource
        or key.server_action_id != action.action_id
        or action.nonce is not None
        or current.replay is not None
        or type(evidence) is not MockActEvidence
        or type(evidence.selection) is not ActSelection
        or type(evidence.readiness) is not MockActReadiness
        or type(evidence.budget) is not MockActBudget
    ):
        return False

    facts = current.facts
    selection, readiness, budget = evidence.selection, evidence.readiness, evidence.budget
    now = current.now
    return (
        selection.action == action
        and binding_matches(binding, selection.binding)
        and selection.feature == facts.feature
        and type(selection.policy_revision) is int
        and selection.policy_revision == facts.policy_revision
        and type(selection.issued) is MonotonicStamp
        and type(selection.issued.seconds) is int
        and type(selection.ttl_s) is int
        and 0 < selection.ttl_s <= 2**63 - 1
        and sample_fresh(selection.issued, selection.ttl_s, now)
        and current.expires_at == selection.issued.seconds + selection.ttl_s
        and binding_matches(binding, readiness.binding)
        and type(readiness.policy_revision) is int
        and readiness.policy_revision == facts.policy_revision
        and readiness.ready is True
        and readiness.backtest_passed is True
        and type(readiness.max_age_s) is int and 0 <= readiness.max_age_s <= 2**63 - 1
        and sample_fresh(readiness.readiness_observed, readiness.max_age_s, now)
        and sample_fresh(readiness.backtest_observed, readiness.max_age_s, now)
        and budget.action == action
        and type(budget.policy_revision) is int
        and budget.policy_revision == facts.policy_revision
        and type(budget.max_age_s) is int and 0 <= budget.max_age_s <= 2**63 - 1
        and sample_fresh(budget.observed, budget.max_age_s, now)
        and type(budget.available) is int and 0 <= budget.available <= 2**63 - 1
        and type(budget.operation_cost) is int and 0 < budget.operation_cost <= 2**63 - 1
        and type(budget.restore_reserve) is int and 0 < budget.restore_reserve <= 2**63 - 1
        and budget.available - budget.operation_cost >= budget.restore_reserve
    )


def _claim_owned(action: Action, snapshot: Snapshot) -> bool:
    if action.act_key is not None:
        return action.act_key in snapshot.act_claims
    return action.nonce in snapshot.claims


def _current_selected(
    request: MockRequest,
    current: MockSelectedContext,
    *,
    before_reservation: bool,
    allow_act: bool = False,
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
    is_act = decision is DecisionStatus.ACT_ELIGIBLE
    if decision is not DecisionStatus.ASK_ELIGIBLE and not (allow_act and is_act):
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

    if is_act:
        if not _act_evidence_matches(action, current, binding):
            return False
    else:
        if (
            action.act_key is not None or current.act_evidence is not None
            or type(current.grant) is not ScopedAskGrant or type(request.grant) is not ScopedAskGrant
            or current.grant.consent.consent_id != action.nonce
        ):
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
    correlation: EndpointJournalSource | None = None,
    admission_fault: Fault = Fault.NONE,
) -> GatewayStatus:
    """Integrate pure Ask and separate opted-in Act admission with the test-only journal.

    Selected fixtures and stop changes must originate in the independent
    simulator; final selection runs under the journal guard and must not
    re-enter it. Only deterministic changes at fixture boundaries are modeled. No ACK here constitutes observed equipment state.
    """

    prepared_revision = -1
    marker_revision = -1
    reserved_act: ActSelection | None = None

    def reserve(candidate: MockRequest) -> Step[Reservation]:
        nonlocal prepared_revision, reserved_act
        current = select_current()
        if not _current_selected(candidate, current, before_reservation=True, allow_act=correlation is not None):
            return Step(Phase.DENIED)
        revision = journal.snapshot.revision
        if current.act_evidence is None:
            gate = FixtureEligibility(
                current.action, current.action.owner, revision, cast(int, current.now.seconds), current.expires_at,
            )
            result, row = journal.reserve(candidate.action, gate, reserve_fault)
        else:
            reserved_act = current.act_evidence.selection
            result, row = journal.reserve_act(candidate.action, ActEligibility(reserved_act, revision, current.now),
                                              reserve_fault)
        prepared_revision = revision + 1
        return _step(result, row, Result.PREPARED)

    def mark(candidate: MockRequest, prepared: Reservation) -> Step[Reservation]:
        nonlocal marker_revision
        current = select_current()
        if not _current_selected(candidate, current, before_reservation=False, allow_act=correlation is not None):
            return Step(Phase.DENIED)
        gate = FixtureEligibility(current.action, current.action.owner, prepared_revision,
                                  cast(int, current.now.seconds), prepared.expires_at)
        if current.expires_at != prepared.expires_at:
            return Step(Phase.DENIED)
        if correlation is None:
            result, row = journal.mark_dispatch_risk(candidate.action, gate, mark_fault)
        else:
            scope = _mock_scope(current)
            if reserved_act is None:
                result, row = journal.mark_correlated_dispatch_risk(candidate.action, gate, scope, mark_fault)
            else:
                if current.act_evidence is None or current.act_evidence.selection != reserved_act:
                    return Step(Phase.DENIED)
                act_gate = ActEligibility(reserved_act, prepared_revision, current.now)
                result, row = journal.mark_act_dispatch_risk(candidate.action, act_gate, scope, mark_fault)
        marker_revision = prepared_revision + 1
        return _step(result, row, Result.DISPATCH_RISK)

    def final(
        candidate: MockRequest, marked: Reservation, invoke: Callable[[MockEnvelope], FakeReceipt],
    ) -> GatewayStatus | None:
        def guarded(snapshot: Snapshot, row: Reservation) -> bool:
            current = select_current()
            if (
                row != marked
                or not _claim_owned(candidate.action, snapshot)
                or current.expires_at != row.expires_at
                or not _current_selected(candidate, current, before_reservation=False)
                or type(row.marked_at) is not int
                or current.now.seconds < row.marked_at
            ):
                return False
            binding = current.facts.capability.capability.binding
            return invoke(MockEnvelope(row.action, binding, snapshot.revision)) is FakeReceipt.ACK

        if correlation is None:
            journal.with_current_dispatch_risk(candidate.action, marker_revision, guarded)
            return None

        current = select_current()
        prechecked = _current_selected(candidate, current, before_reservation=False, allow_act=True)
        scope = _mock_scope(current) if prechecked else marked.marker_scope
        if scope is None:
            return GatewayStatus.DENIED

        def correlated(snapshot: Snapshot, row: Reservation) -> AdmittedEvent | None:
            latest = select_current()
            if (
                not prechecked
                or row != marked
                or not _claim_owned(candidate.action, snapshot)
                or latest.expires_at != row.expires_at
                or not _current_selected(candidate, latest, before_reservation=False, allow_act=True)
                or (reserved_act is not None and
                    (latest.act_evidence is None or latest.act_evidence.selection != reserved_act))
                or _mock_scope(latest) != scope
            ):
                return None
            envelope = MockEnvelope(row.action, scope.binding, snapshot.revision)
            return _admitted_event(correlation, envelope, invoke)

        status, _ = journal.with_correlated_dispatch_risk(
            candidate.action, marker_revision, scope, correlated, admission_fault,
        )
        return _correlated_status(status, Result.ADMITTED)

    # The correlated source and actual fake transport share the same endpoint.
    # A caller cannot attach a different adapter to an independent evidence stream.
    backend = fake_backend if correlation is None else correlation.endpoint.invoke
    return run_mock_gateway(request, GatewayPorts(reserve, mark, final, backend))



def _mock_scope(current: MockSelectedContext) -> SelectedMockScope:
    capability = current.facts.capability.capability
    # Only called after _current_selected verifies exact supported limits.
    return SelectedMockScope(capability.binding, cast(QuantityLimits, capability.limits), current.now)


def _admitted_event(
    source: EndpointJournalSource, envelope: MockEnvelope, invoke: Callable[[MockEnvelope], FakeReceipt],
) -> AdmittedEvent | None:
    if source.select_admission(envelope.action, envelope.binding, envelope.marker_revision) is not None:
        return None
    try:
        invoke(envelope)
    except (ValueError, RuntimeError, TimeoutError, CancelledError):
        return None
    # ACK status is not queried; only the separate endpoint's source-issued
    # exact event may be admitted. Readback comes from a later observation.
    return source.select_admission(envelope.action, envelope.binding, envelope.marker_revision)


def _correlated_status(result: Result, expected: Result) -> GatewayStatus:
    if result is expected:
        return GatewayStatus.MOCK_ADMISSION_RECORDED
    if result is Result.UNKNOWN:
        return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    return GatewayStatus.DENIED


@dataclass(frozen=True)
class MockRestoreContext:
    """The simulator's separate current restore permit and held evidence."""

    permit: SelectedRestore | None
    scope: SelectedMockScope
    held_reading: CorrelatedMockReadback | None
    backend: BackendEvidence
    backend_max_age_s: int | float
    stopped: bool = False


def _same_restore(
    request: RestoreRequest, permit: SelectedRestore, current: MockRestoreContext,
) -> bool:
    scope = current.scope
    if (
        current.stopped is not False
        or current.permit != permit
        or permit.request != request
        or not binding_matches(permit.scope.binding, scope.binding)
        or permit.scope.limits != scope.limits
        or not 0 <= scope.now.seconds < permit.expires_at
        or type(current.backend_max_age_s) not in (int, float)
        or not 0 <= current.backend_max_age_s <= 2**63 - 1
        or not matches_mock_backend(scope.binding, current.backend, request.value,
                                    now=scope.now, max_age_s=current.backend_max_age_s)
    ):
        return False
    return current.backend.limits == scope.limits


def run_integrated_mock_restore(
    request: RestoreRequest,
    journal: FakeReservationStore,
    select_current: Callable[[], MockRestoreContext],
    source: EndpointJournalSource,
    *,
    prepare_fault: Fault = Fault.NONE,
    mark_fault: Fault = Fault.NONE,
    admission_fault: Fault = Fault.NONE,
) -> GatewayStatus:
    """Prepare a separate typed restore and recheck held evidence under its risk guard."""

    initial = select_current()
    permit = initial.permit
    if permit is None or not _same_restore(request, permit, initial):
        return GatewayStatus.DENIED
    result, row = journal.prepare_typed_restore(request, permit, initial.held_reading, prepare_fault)
    if result is Result.UNKNOWN:
        return GatewayStatus.PREPARE_UNKNOWN
    if result is Result.EXISTING:
        return GatewayStatus.EXISTING
    if result is not Result.RESTORE_PREPARED or row is None:
        return GatewayStatus.DENIED

    mark = select_current()
    if not _same_restore(request, permit, mark):
        return GatewayStatus.DENIED
    marker_revision = permit.expected_revision + 2
    result, marked = journal.mark_restore_risk(
        request.held_action, marker_revision - 1, mark.scope, mark.held_reading, mark_fault,
    )
    if result is Result.UNKNOWN:
        return GatewayStatus.MARKER_UNKNOWN
    if result is not Result.RESTORE_RISK or marked is None:
        return GatewayStatus.DENIED

    final = select_current()
    prechecked = _same_restore(request, permit, final)

    def handoff(snapshot: Snapshot, current_row: Reservation, restore_action: Action) -> AdmittedEvent | None:
        latest = select_current()
        if (
            not prechecked
            or current_row != marked
            or restore_action.nonce != request.nonce
            or restore_action.nonce not in snapshot.claims
            or restore_action.wanted != request.value
            or not _same_restore(request, permit, latest)
            or latest.scope != final.scope
            or latest.held_reading != final.held_reading
        ):
            return None
        return _admitted_event(source, MockEnvelope(restore_action, latest.scope.binding, snapshot.revision),
                               source.endpoint.invoke)

    result, _ = journal.with_current_restore_risk(
        request.held_action, marker_revision, final.scope, final.held_reading, handoff, admission_fault,
    )
    return _correlated_status(result, Result.RESTORE_ADMITTED)
