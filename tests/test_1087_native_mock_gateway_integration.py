"""Actual pure policy/backend + fake journal integration; no HA or real adapter."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    BackendEvidence,
    Pairing,
    Writers,
)
from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    ActOptIn,
    ConfiguredMode,
    GuardKind,
    GuardState,
    ScopedActGrant,
    ScopedAskGrant,
    SelectedDecisionFacts,
    SelectedGuard,
)
from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    BindingSnapshot,
    ConsentReplayState,
    EndpointObservationHeader,
    EndpointRef,
    EndpointScalarObservation,
    Fence,
    MonotonicStamp,
    Quantity,
    QuantityLimits,
    RequestedProposalMode,
    ResourceKey,
    Role,
    ScalarAskConsent,
    ScalarSupport,
    SelectedAskReplaySnapshot,
    SelectedEndpointObservation,
    SelectedEndpointScalarObservation,
    SelectedScalarCapability,
    Unit,
    VersionedScalarCapability,
    VersionedScalarProposal,
)
from tests.native_mock_gateway import (
    FakeReceipt,
    GatewayStatus,
    MockEnvelope,
    MockRequest,
    MockSelectedContext,
    run_integrated_mock_gateway,
)
from tests.native_mock_journal import (
    Action,
    FakeReservationStore,
    Fault,
    Owner,
    Phase,
    Result,
    Snapshot,
)

KEY = ResourceKey("fixture-installation", "fixture-tank", "tank")
REF = EndpointRef("fake-backend", "registry-1", "entry-1", "device-1", "tank-target", Role.DHW_TARGET)
FENCE = Fence("fixture-epoch", 3, 5)
BINDING = BindingSnapshot(KEY, REF, FENCE, "a" * 64, 1)
ORIGINAL = Quantity(40, Unit.CELSIUS)
WANTED = Quantity(45, Unit.CELSIUS)
LIMITS = QuantityLimits(Unit.CELSIUS, 20, 60, 1)
NOW = MonotonicStamp(FENCE.epoch, 10)
OBSERVED = replace(NOW, seconds=8)
ISSUED = replace(NOW, seconds=9)
CAPABILITY = VersionedScalarCapability(1, SelectedScalarCapability(BINDING, ScalarSupport.EXPECTED, LIMITS))
PRIOR = EndpointScalarObservation(EndpointObservationHeader(BINDING, 1, OBSERVED), ORIGINAL)
SELECTED_PRIOR = SelectedEndpointScalarObservation(SelectedEndpointObservation(BINDING, 1, OBSERVED, 20), ORIGINAL, LIMITS)
PROPOSAL = VersionedScalarProposal(1, "proposal-A", CAPABILITY, PRIOR, WANTED, RequestedProposalMode.ASK, ISSUED, 11)
FACTS = SelectedDecisionFacts(CAPABILITY, SELECTED_PRIOR, ConfiguredMode.ASK, 1, "test-feature", "principal-A", tuple(
    SelectedGuard(kind, GuardState.PASS, BINDING, 1, OBSERVED, 20) for kind in GuardKind
))
CONSENT = ScalarAskConsent(1, "consent-A", PROPOSAL, FACTS.principal_scope, ISSUED, 11)
GRANT = ScopedAskGrant(FACTS.feature, FACTS.policy_revision, CONSENT)
ACTION = Action(PROPOSAL.proposal_id, CONSENT.consent_id, "fixture-action-A",
                Owner(KEY, FACTS.principal_scope, FENCE), ORIGINAL, WANTED)
REPLAY = SelectedAskReplaySnapshot(ACTION.nonce, ACTION.action_id, BINDING, FACTS.principal_scope,
                                   ConsentReplayState.UNCONSUMED)
BACKEND = BackendEvidence(BINDING, LIMITS, OBSERVED, Pairing.MOCK_CORROBORATED, Writers.MOCK_EXCLUSIVE)
CONTEXT = MockSelectedContext(ACTION, PROPOSAL, FACTS, GRANT, REPLAY, BACKEND, 20, NOW, 20)
REQUEST = MockRequest(ACTION, PROPOSAL, GRANT)
EMPTY = Snapshot(current_owners=(ACTION.owner,), capacity=2)


def _run(*contexts, request=REQUEST, snapshot=EMPTY, reserve_fault=Fault.NONE, mark_fault=Fault.NONE,
         receipt=FakeReceipt.ACK):
    journal = FakeReservationStore(snapshot)
    selected = iter(contexts or (CONTEXT,) * 3)
    calls = []

    def fake_backend(envelope):
        calls.append(envelope)
        return receipt

    result = run_integrated_mock_gateway(request, journal, lambda: next(selected), fake_backend,
                                         reserve_fault=reserve_fault, mark_fault=mark_fault)
    return result, journal, calls


def test_nc0_integration_ask_valid_scope_consumes_one_fake_handoff_but_ack_never_confirms():
    outcome, journal, calls = _run()
    assert outcome is GatewayStatus.AWAITING_MOCK_READBACK
    assert calls == [MockEnvelope(ACTION, BINDING, 2)]
    row = journal.read_exact(ACTION)
    assert row is not None and row.phase is Phase.DISPATCH_RISK and row.restore_original == ORIGINAL
    assert journal.snapshot.claims == {ACTION.nonce}
    assert run_integrated_mock_gateway(REQUEST, journal, lambda: CONTEXT, calls.append) is GatewayStatus.EXISTING
    consumed = replace(CONTEXT, replay=replace(REPLAY, state=ConsentReplayState.CONSUMED))
    assert run_integrated_mock_gateway(REQUEST, journal, lambda: consumed, calls.append) is GatewayStatus.DENIED
    assert calls == [MockEnvelope(ACTION, BINDING, 2)]


@pytest.mark.parametrize("nonce", [ACTION.nonce, "separate-unimplemented-act-key"])
def test_nc0_integration_valid_act_cannot_use_current_ask_reservation_domain(nonce):
    proposal = replace(PROPOSAL, mode=RequestedProposalMode.ACT)
    facts = replace(FACTS, configured_mode=ConfiguredMode.ACT)
    grant = ScopedActGrant(facts.feature, facts.policy_revision, facts.principal_scope,
                           CAPABILITY, ActOptIn.EXPLICIT, ISSUED, 11)
    action = replace(ACTION, nonce=nonce)
    context = replace(CONTEXT, action=action, facts=facts, proposal=proposal, grant=grant, replay=None)
    request = replace(REQUEST, action=action, proposal=proposal, grant=grant)
    result, journal, calls = _run(context, request=request)
    assert result is GatewayStatus.DENIED and journal.snapshot is EMPTY and calls == []


@pytest.mark.parametrize(("draft", "candidate"), [
    (replace(CONTEXT, facts=replace(FACTS, configured_mode=ConfiguredMode.OFF)), REQUEST),
    (replace(CONTEXT, facts=replace(FACTS, configured_mode=ConfiguredMode.ADVISE)), REQUEST),
    (replace(CONTEXT, replay=None), REQUEST),
    (replace(CONTEXT, grant=None), REQUEST),
    (replace(CONTEXT, backend=replace(BACKEND, writers=Writers.LEGACY_ACTIVE)), REQUEST),
    (replace(CONTEXT, backend=replace(BACKEND, limits=replace(LIMITS, maximum=65))), REQUEST),
    (replace(CONTEXT, now=replace(NOW, seconds=10.0)), REQUEST),
    (CONTEXT, replace(REQUEST, grant=replace(GRANT, consent=replace(CONSENT, principal_scope="sibling")))),
    (CONTEXT, replace(REQUEST, proposal=replace(PROPOSAL, requested=Quantity(46, Unit.CELSIUS)))),
    (replace(CONTEXT, action=replace(ACTION, wanted=Quantity(46, Unit.CELSIUS))),
     replace(REQUEST, action=replace(ACTION, wanted=Quantity(46, Unit.CELSIUS)))),
    (replace(CONTEXT, action=replace(ACTION, nonce="wrong-nonce")),
     replace(REQUEST, action=replace(ACTION, nonce="wrong-nonce"))),
])
def test_nc0_integration_denies_noneligible_or_substituted_request_before_persistence(draft, candidate):
    result, journal, calls = _run(draft, request=candidate)
    assert result is GatewayStatus.DENIED and journal.snapshot is EMPTY and calls == []


@pytest.mark.parametrize(("reserve_fault", "mark_fault", "outcome", "revision"), [
    (Fault.BEFORE_COMMIT, Fault.NONE, GatewayStatus.DENIED, 0),
    (Fault.LOSE_ACK, Fault.NONE, GatewayStatus.PREPARE_UNKNOWN, 1),
    (Fault.NONE, Fault.BEFORE_COMMIT, GatewayStatus.DENIED, 1),
    (Fault.NONE, Fault.LOSE_ACK, GatewayStatus.MARKER_UNKNOWN, 2),
])
def test_nc0_integration_failed_or_unknown_persistence_cannot_send(reserve_fault, mark_fault, outcome, revision):
    result, journal, calls = _run(reserve_fault=reserve_fault, mark_fault=mark_fault)
    assert result is outcome and calls == [] and journal.snapshot.revision == revision
    recovered = FakeReservationStore(journal.snapshot)
    assert not recovered.with_current_dispatch_risk(ACTION, revision, lambda *_: pytest.fail("stale fake callback"))


@pytest.mark.parametrize(("index", "updated"), [
    (1, replace(CONTEXT, stopped=True)),
    (1, replace(CONTEXT, expires_at=19)),
    (2, replace(CONTEXT, stopped=True)),
    (2, replace(CONTEXT, expires_at=19)),
    (2, replace(CONTEXT, now=replace(NOW, seconds=20))),
    (2, replace(CONTEXT, backend=replace(BACKEND, writers=Writers.LEGACY_UNRESOLVED))),
    (2, replace(CONTEXT, backend=replace(BACKEND, writers=Writers.EXTERNAL_OWNER))),
    (2, replace(CONTEXT, action=replace(ACTION, owner=replace(ACTION.owner, fence=replace(FENCE, owner_revision=6))))),
    (2, replace(CONTEXT, grant=None)),
    (2, replace(CONTEXT, facts=replace(FACTS, policy_revision=2))),
    (2, replace(CONTEXT, facts=replace(FACTS, guards=(replace(FACTS.guards[0], state=GuardState.BLOCK), *FACTS.guards[1:])))),
])
def test_nc0_integration_changes_after_prepare_or_marker_withhold_fake_send(index, updated):
    cases = [CONTEXT] * 3
    cases[index] = updated
    result, journal, calls = _run(*cases)
    row = journal.read_exact(ACTION)
    assert result is GatewayStatus.DENIED and calls == []
    assert row is not None and row.phase is (Phase.PREPARED if index == 1 else Phase.DISPATCH_RISK)
    assert row.restore_original == ORIGINAL and journal.snapshot.claims == {ACTION.nonce}
    assert not journal.with_current_dispatch_risk(ACTION, 2, lambda *_: pytest.fail("used permit"))


def test_nc0_integration_ambiguous_fake_receipt_never_retries_or_confirms():
    result, journal, calls = _run(receipt=FakeReceipt.UNKNOWN)
    assert result is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN and calls == [MockEnvelope(ACTION, BINDING, 2)]
    row = journal.read_exact(ACTION)
    assert row is not None and row.phase is Phase.DISPATCH_RISK
    result, unresolved = journal.record_outcome(ACTION, 2, None)
    assert result is Result.UNRESOLVED and unresolved is not None and unresolved.restore_original == ORIGINAL
    assert run_integrated_mock_gateway(REQUEST, journal, lambda: CONTEXT, calls.append) is GatewayStatus.EXISTING
    assert len(calls) == 1


def test_nc0_integration_two_competing_callers_send_once_total():
    journal = FakeReservationStore(EMPTY)
    barrier = Barrier(2, timeout=5)
    calls = []

    def fake_backend(envelope):
        calls.append(envelope)
        return FakeReceipt.ACK

    def request():
        barrier.wait()
        return run_integrated_mock_gateway(REQUEST, journal, lambda: CONTEXT, fake_backend)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(request) for _ in range(2)]
        answers = {future.result(timeout=5) for future in futures}
    assert answers == {GatewayStatus.AWAITING_MOCK_READBACK, GatewayStatus.EXISTING}
    assert calls == [MockEnvelope(ACTION, BINDING, 2)]



def test_nc0_integration_final_clock_cannot_move_behind_acknowledged_marker():
    marker_lease = replace(CONTEXT, now=replace(NOW, seconds=12))
    expired_order = replace(CONTEXT, now=replace(NOW, seconds=11))
    result, journal, calls = _run(CONTEXT, marker_lease, expired_order)
    assert result is GatewayStatus.DENIED and calls == []
    row = journal.read_exact(ACTION)
    assert row is not None and row.marked_at == 12 and row.restore_original == ORIGINAL
    assert row.phase is Phase.DISPATCH_RISK
    assert not journal.with_current_dispatch_risk(ACTION, 2, lambda *_: pytest.fail("used permit"))
