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
    Fence,
    MonotonicStamp,
    Quantity,
    QuantityLimits,
    ResourceKey,
    Role,
    ScalarCapabilityStatus,
    SelectedAskReplaySnapshot,
    VersionedScalarProposal,
    binding_matches,
    sample_fresh,
    scalar_ask_consent_preflight,
    scalar_capability_shape,
)
from custom_components.daikin_cycle_ml.engine.native_control_gateway import (
    FakeReceipt,
    FinalDisposition,
    GatewayPorts,
    GatewayStatus,
    Phase,
    Step,
    run_mock_gateway,
)
from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    CommitDisposition,
    JournalCompare,
    journal_compare_matches,
)
from tests.native_mock_gateway_contracts import (
    MockContractProjection,
    exact_final_boundary,
    fresh_marker_receipt,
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
    Owner,
    Reservation,
    RestoreRequest,
    Result,
    SelectedMockScope,
    SelectedRestore,
    Snapshot,
)

if TYPE_CHECKING:
    from tests.native_mock_endpoint_journal import EndpointJournalSource


__all__ = ["FakeReceipt", "GatewayPorts", "GatewayStatus", "Phase", "Step", "run_mock_gateway"]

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


def _trim_channel(binding: BindingSnapshot, feature: str) -> bool:
    """Exact test channels only. No generic scalar fallback."""
    endpoint = binding.endpoint
    return (feature == "damped_lwt_comfort_trim" and binding.resource.mutex_group == "lwt"
            and (endpoint.backend, endpoint.role, endpoint.channel) in {
                ("onecta", Role.LWT_OFFSET, "number.hp_leaving_water_offset"),
                ("p1p2", Role.LWT_OFFSET, "climate.bridge0_lwt_deviation_heating"),
                ("espaltherma_v2", Role.LWT_ABSOLUTE, "number.espaltherma_e2e_lwt_target"),
            })


def _act_evidence_matches(action: Action, current: MockSelectedContext, binding: BindingSnapshot) -> bool:
    evidence = current.act_evidence
    key = action.act_key
    if (
        (binding.endpoint.role is not Role.LWT_ABSOLUTE and not _trim_channel(binding, current.facts.feature))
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
        and _protected_reserve_matches(budget, action, current)
    )


def _protected_reserve_matches(budget: MockActBudget, action: Action, current: MockSelectedContext) -> bool:
    facts, now = current.facts, current.now
    return (
        type(budget) is MockActBudget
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


def _common_selected_decision(
    action: Action, declared: VersionedScalarProposal, current: MockSelectedContext,
) -> DecisionStatus | None:
    if (
        type(current) is not MockSelectedContext
        or type(action) is not Action or type(action.owner) is not Owner
        or type(action.owner.resource) is not ResourceKey or type(action.owner.fence) is not Fence
        or type(current.now) is not MonotonicStamp or type(current.backend) is not BackendEvidence
        or type(current.action) is not Action or type(current.action.owner) is not Owner
        or type(current.action.owner.resource) is not ResourceKey or type(current.action.owner.fence) is not Fence
        or current.stopped is not False or action != current.action
        or type(current.now.seconds) is not int
        or type(current.expires_at) is not int
        or type(current.backend_max_age_s) not in (int, float)
        or not 0 <= current.backend_max_age_s <= 2**63 - 1
        or not 0 <= current.now.seconds < current.expires_at <= 2**63 - 1
    ):
        return None

    facts = current.facts
    selected = current.proposal
    decision = evaluate_effective_decision(facts, selected, declared, current.now).status
    if decision not in (DecisionStatus.ASK_ELIGIBLE, DecisionStatus.ACT_ELIGIBLE):
        return None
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
        return None
    backend_capability = replace(selected_capability, capability=replace(
        selected_capability.capability, limits=current.backend.limits,
    ))
    if scalar_capability_shape(selected_capability, backend_capability) is not ScalarCapabilityStatus.DECLARED_EXPECTED:
        return None
    return decision


def _current_selected(
    request: MockRequest,
    current: MockSelectedContext,
    *,
    before_reservation: bool,
    allow_act: bool = False,
) -> bool:
    action, declared = request.action, request.proposal
    decision = _common_selected_decision(action, declared, current)
    is_act = decision is DecisionStatus.ACT_ELIGIBLE
    if (decision is not DecisionStatus.ASK_ELIGIBLE and not (allow_act and is_act)) or action.apply_once_key is not None:
        return False

    facts, selected = current.facts, current.proposal
    selected_capability = facts.capability
    binding = selected_capability.capability.binding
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
    contracts: MockContractProjection | None = None,
) -> GatewayStatus:
    """Integrate pure Ask and separate opted-in Act admission with the test-only journal.

    Selected fixtures and stop changes must originate in the independent
    simulator; final selection runs under the journal guard and must not
    re-enter it. Only deterministic changes at fixture boundaries are modeled. No ACK here constitutes observed equipment state.
    """

    prepared_revision = -1
    marker_revision = -1
    reserved_act: ActSelection | None = None
    selected_marker: JournalCompare | None = None
    selected_policy_revision = -1
    if contracts is not None and correlation is None:
        return GatewayStatus.DENIED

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
        nonlocal marker_revision, selected_marker, selected_policy_revision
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
            if contracts is not None:
                before = journal.snapshot
                selected_marker = contracts.select_marker(prepared_revision, prepared, scope.binding, current.now)
                selected_policy_revision = current.facts.policy_revision
                if prepared not in before.rows or not journal_compare_matches(
                    selected_marker, contracts.snapshot(before, prepared, scope.binding),
                ):
                    return Step(Phase.DENIED)
            if reserved_act is None:
                result, row = journal.mark_correlated_dispatch_risk(candidate.action, gate, scope, mark_fault)
            else:
                if current.act_evidence is None or current.act_evidence.selection != reserved_act:
                    return Step(Phase.DENIED)
                act_gate = ActEligibility(reserved_act, prepared_revision, current.now)
                result, row = journal.mark_act_dispatch_risk(candidate.action, act_gate, scope, mark_fault)
        marker_revision = prepared_revision + 1
        if (
            contracts is not None and result is Result.DISPATCH_RISK
            and (
                row is None or selected_marker is None or fresh_marker_receipt(
                    selected_marker, result, contracts.snapshot(journal.snapshot, row, selected_marker.after.binding),
                ) is not CommitDisposition.ACKED
            )
        ):
            return Step(Phase.UNKNOWN)
        return _step(result, row, Result.DISPATCH_RISK)

    def final(
        candidate: MockRequest, marked: Reservation, invoke: Callable[[MockEnvelope], FakeReceipt],
    ) -> FinalDisposition | None:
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
            return FinalDisposition.DENIED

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
            if contracts is not None and (
                selected_marker is None or not exact_final_boundary(
                    selected_marker, contracts.snapshot(snapshot, row, scope.binding), row, selected_policy_revision,
                    latest.facts.policy_revision, latest.now,
                )
            ):
                return None
            envelope = MockEnvelope(row.action, scope.binding, snapshot.revision)
            return _admitted_event(correlation, envelope, invoke)

        status, _ = journal.with_correlated_dispatch_risk(
            candidate.action, marker_revision, scope, correlated, admission_fault,
        )
        return _correlated_disposition(status, Result.ADMITTED)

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


def _correlated_disposition(result: Result, expected: Result) -> FinalDisposition:
    if result is expected:
        return FinalDisposition.CORRELATED_ADMISSION_RECORDED
    if result is Result.UNKNOWN:
        return FinalDisposition.UNKNOWN
    return FinalDisposition.DENIED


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


@dataclass(frozen=True)
class _MarkedRestore:
    permit: SelectedRestore
    row: Reservation
    revision: int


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

    def reserve(candidate: RestoreRequest) -> Step[SelectedRestore]:
        initial = select_current()
        permit = initial.permit
        if permit is None or not _same_restore(candidate, permit, initial):
            return Step(Phase.DENIED)
        result, row = journal.prepare_typed_restore(candidate, permit, initial.held_reading, prepare_fault)
        prepared = _step(result, row, Result.RESTORE_PREPARED)
        return Step(prepared.phase, permit if prepared.phase is Phase.NEW and prepared.record is not None else None)

    def mark(candidate: RestoreRequest, permit: SelectedRestore) -> Step[_MarkedRestore]:
        current = select_current()
        if not _same_restore(candidate, permit, current):
            return Step(Phase.DENIED)
        marker_revision = permit.expected_revision + 2
        result, marked = journal.mark_restore_risk(
            candidate.held_action, marker_revision - 1, current.scope, current.held_reading, mark_fault,
        )
        if result is Result.UNKNOWN:
            return Step(Phase.UNKNOWN)
        if result is not Result.RESTORE_RISK or marked is None:
            return Step(Phase.DENIED)
        return Step(Phase.NEW, _MarkedRestore(permit, marked, marker_revision))

    def final_handoff(
        candidate: RestoreRequest, marked: _MarkedRestore, invoke: Callable[[MockEnvelope], FakeReceipt],
    ) -> FinalDisposition:
        try:
            permit = marked.permit
            final = select_current()
            prechecked = _same_restore(candidate, permit, final)

            def handoff(snapshot: Snapshot, current_row: Reservation, restore_action: Action) -> AdmittedEvent | None:
                latest = select_current()
                if (
                    not prechecked
                    or current_row != marked.row
                    or restore_action.nonce != candidate.nonce
                    or restore_action.nonce not in snapshot.claims
                    or restore_action.wanted != candidate.value
                    or not _same_restore(candidate, permit, latest)
                    or latest.scope != final.scope
                    or latest.held_reading != final.held_reading
                ):
                    return None
                return _admitted_event(
                    source, MockEnvelope(restore_action, latest.scope.binding, snapshot.revision), invoke,
                )

            result, _ = journal.with_current_restore_risk(
                candidate.held_action, marked.revision, final.scope, final.held_reading, handoff, admission_fault,
            )
            return _correlated_disposition(result, Result.RESTORE_ADMITTED)
        finally:
            # Even a selector failure before entering the guard must close
            # this exact volatile permit, without touching durable holds.
            journal.retire_restore_handoff(candidate.held_action, marked.revision, marked.row)

    return run_mock_gateway(request, GatewayPorts(reserve, mark, final_handoff, source.endpoint.invoke))
