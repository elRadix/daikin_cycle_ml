"""One explicitly opted-in Act lane through the existing synthetic gateway."""

from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_backend_contract import Writers
from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    ActOptIn,
    ConfiguredMode,
    DecisionStatus,
    ScopedActGrant,
    evaluate_effective_decision,
)
from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    Quantity,
    QuantityLimits,
    RequestedProposalMode,
    Role,
    Unit,
)
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import (
    GatewayStatus,
    MockActBudget,
    MockActEvidence,
    MockActReadiness,
    MockEnvelope,
    MockRequest,
    run_integrated_mock_gateway,
)
from tests.native_mock_journal import (
    ActClaimKey,
    ActSelection,
    FakeReservationStore,
    FixtureAuthority,
    Phase,
    Result,
    SelectedMockScope,
)
from tests.test_1087_native_mock_gateway_integration import (
    ACTION,
    BACKEND,
    BINDING,
    CAPABILITY,
    CONTEXT,
    EMPTY,
    FACTS,
    FENCE,
    GRANT,
    ISSUED,
    KEY,
    NOW,
    OBSERVED,
    PROPOSAL,
    REPLAY,
)


def _act_fixtures(role=Role.LWT_ABSOLUTE, unit=Unit.CELSIUS):
    resource = replace(KEY, component_id="fixture-lwt", mutex_group="lwt")
    binding = replace(BINDING, resource=resource, endpoint=replace(BINDING.endpoint, role=role, channel="fixture-scalar"))
    original, wanted = Quantity(40, unit), Quantity(45, unit)
    limits = QuantityLimits(unit, 20, 60, 1)
    capability = replace(CAPABILITY, capability=replace(CAPABILITY.capability, binding=binding, limits=limits))
    prior = replace(PROPOSAL.prior, header=replace(PROPOSAL.prior.header, binding=binding), value=original)
    current_prior = replace(FACTS.current_prior, header=replace(FACTS.current_prior.header, binding=binding),
                            value=original, limits=limits)
    proposal = replace(PROPOSAL, mode=RequestedProposalMode.ACT, proposal_id="act-action-A", capability=capability,
                       prior=prior, requested=wanted)
    key = ActClaimKey(resource, proposal.proposal_id)
    action = replace(ACTION, action_id=proposal.proposal_id, nonce=None,
                     fingerprint="fixture-exact-act-action-A", act_key=key,
                     owner=replace(ACTION.owner, resource=resource), original=original, wanted=wanted)
    facts = replace(FACTS, configured_mode=ConfiguredMode.ACT, capability=capability, current_prior=current_prior,
                    guards=tuple(replace(guard, binding=binding) for guard in FACTS.guards))
    grant = ScopedActGrant(facts.feature, facts.policy_revision, facts.principal_scope,
                           capability, ActOptIn.EXPLICIT, ISSUED, 11)
    selection = ActSelection(action, binding, facts.feature, facts.policy_revision, ISSUED, 11)
    readiness = MockActReadiness(binding, facts.policy_revision, True, True, OBSERVED, OBSERVED, 3)
    budget = MockActBudget(action, facts.policy_revision, OBSERVED, 3, 5, 3, 2)
    evidence = MockActEvidence(selection, readiness, budget)
    backend = replace(BACKEND, binding=binding, limits=limits)
    current = replace(CONTEXT, action=action, proposal=proposal, facts=facts, grant=grant,
                      replay=None, backend=backend, act_evidence=evidence)
    return current, MockRequest(action, proposal, grant)


ACT_CONTEXT, ACT_REQUEST = _act_fixtures()
ACT, ACT_PROPOSAL, ACT_GRANT = ACT_REQUEST.action, ACT_REQUEST.proposal, ACT_REQUEST.grant
ACT_KEY = ACT.act_key
ACT_BACKEND = ACT_CONTEXT.backend
ACT_BINDING, ACT_LIMITS = ACT_BACKEND.binding, ACT_BACKEND.limits
ACT_EMPTY = replace(EMPTY, current_owners=(ACT.owner,))
EVIDENCE = ACT_CONTEXT.act_evidence
SELECTION, READINESS, BUDGET = EVIDENCE.selection, EVIDENCE.readiness, EVIDENCE.budget


def _act_scope(seconds):
    return SelectedMockScope(ACT_BINDING, ACT_LIMITS, replace(NOW, seconds=seconds))


def _scenario(selections=(SELECTION,), *, lose_ack=False):
    clock = [NOW]
    source = EndpointJournalSource(IndependentMockEndpoint(
        ACT_BINDING, "independent-act-source", lambda: clock[0], lose_transport_ack=lose_ack,
    ))
    authority = FixtureAuthority(scopes=tuple(_act_scope(t) for t in (10, 11, 12)), act_selections=selections)
    return clock, source, authority, FakeReservationStore(ACT_EMPTY, authority=authority, source=source)


def _run(journal, source, *, request=ACT_REQUEST, contexts=None):
    stages = iter(contexts) if contexts is not None else None

    def select():
        return ACT_CONTEXT if stages is None else next(stages)

    return run_integrated_mock_gateway(request, journal, select, lambda *_: pytest.fail("separate invoke bypass"),
                                       correlation=source)


@pytest.mark.parametrize("lose_ack", [False, True])
def test_act_uses_typed_claim_same_fake_endpoint_and_separately_selected_readback(lose_ack):
    clock, source, authority, journal = _scenario(lose_ack=lose_ack)
    assert _run(journal, source) is GatewayStatus.MOCK_ADMISSION_RECORDED
    assert source.endpoint.invocations == 1
    assert journal.snapshot.act_claims == {ACT_KEY}
    assert not journal.snapshot.claims  # Never consumed the Ask nonce domain.
    row = journal.read_exact(ACT)
    assert row is not None and row.phase is Phase.ADMITTED and row.admission is not None
    recovered = FakeReservationStore(journal.snapshot, authority=authority, source=source)
    assert _run(recovered, source) is GatewayStatus.EXISTING and source.endpoint.invocations == 1
    admitted = row.admission
    assert source.select_readback(admitted, 2) is None
    event = source.endpoint.select_admission(MockEnvelope(ACT, ACT_BINDING, 2))
    assert event is not None
    clock[0] = replace(NOW, seconds=11)
    assert source.endpoint.observe(event, ACT.wanted) is not None
    reading = source.select_readback(admitted, 2)
    assert reading is not None
    assert recovered.record_correlated_outcome(ACT, 3, _act_scope(12), reading)[0] is Result.CONFIRMED
    assert recovered.snapshot.act_claims == {ACT_KEY} and not recovered.snapshot.claims


def test_act_exact_policy_still_cannot_reserve_without_independent_journal_selection():
    _, source, _, journal = _scenario(())
    assert _run(journal, source) is GatewayStatus.DENIED
    assert source.endpoint.invocations == 0 and journal.snapshot is ACT_EMPTY


@pytest.mark.parametrize(("draft", "candidate"), [
    (replace(ACT_CONTEXT, act_evidence=None), ACT_REQUEST),
    (replace(ACT_CONTEXT, replay=REPLAY), ACT_REQUEST),
    (replace(ACT_CONTEXT, grant=GRANT), replace(ACT_REQUEST, grant=GRANT)),
    (ACT_CONTEXT, replace(ACT_REQUEST, grant=replace(ACT_GRANT, opt_in=None))),
    (ACT_CONTEXT, replace(ACT_REQUEST, grant=replace(ACT_GRANT, feature="other-feature"))),
    (replace(ACT_CONTEXT, action=replace(ACT, nonce=ACTION.nonce)), replace(ACT_REQUEST, action=replace(ACT, nonce=ACTION.nonce))),
    (replace(ACT_CONTEXT, action=replace(ACT, nonce="restore-permit")), replace(ACT_REQUEST, action=replace(ACT, nonce="restore-permit"))),
    (replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, readiness=replace(READINESS, ready=False))), ACT_REQUEST),
    (replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, readiness=replace(READINESS, backtest_passed=None))), ACT_REQUEST),
    (replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, readiness=replace(
        READINESS, readiness_observed=replace(NOW, seconds=6)
    ))), ACT_REQUEST),
    (replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, readiness=replace(
        READINESS, backtest_observed=replace(NOW, seconds=6)
    ))), ACT_REQUEST),
    (replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, budget=replace(BUDGET, available=4))), ACT_REQUEST),
    (replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, budget=replace(BUDGET, restore_reserve=0))), ACT_REQUEST),
    (replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, budget=replace(BUDGET, operation_cost=True))), ACT_REQUEST),
    (replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, budget=replace(
        BUDGET, observed=replace(NOW, seconds=6)
    ))), ACT_REQUEST),
])
def test_act_rejects_wrong_authority_namespace_and_unproven_current_evidence_before_reserve(draft, candidate):
    _, source, _, journal = _scenario()
    assert _run(journal, source, request=candidate, contexts=(draft,)) is GatewayStatus.DENIED
    assert source.endpoint.invocations == 0 and journal.snapshot is ACT_EMPTY


@pytest.mark.parametrize("latest", [
    replace(ACT_CONTEXT, grant=None),
    replace(ACT_CONTEXT, action=replace(ACT, owner=replace(ACT.owner, fence=replace(FENCE, owner_revision=6)))),
    replace(ACT_CONTEXT, backend=replace(ACT_BACKEND, writers=Writers.EXTERNAL_OWNER)),
    replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, readiness=replace(READINESS, ready=False))),
    replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, readiness=replace(READINESS, backtest_passed=False))),
    replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, readiness=replace(
        READINESS, backtest_observed=replace(NOW, seconds=6)
    ))),
    replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, budget=replace(BUDGET, available=4))),
])
def test_act_final_recheck_withholds_after_marker_and_keeps_sticky_act_fence(latest):
    _, source, _, journal = _scenario()
    contexts = (ACT_CONTEXT, ACT_CONTEXT, ACT_CONTEXT, latest)
    assert _run(journal, source, contexts=contexts) is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    assert source.endpoint.invocations == 0
    row = journal.read_exact(ACT)
    assert row is not None and row.phase is Phase.DISPATCH_RISK and row.restore_original == ACT.original
    assert journal.snapshot.act_claims == {ACT_KEY} and not journal.snapshot.claims
    assert journal.snapshot.in_flight == {ACT.owner.resource}
    assert _run(journal, source) is GatewayStatus.EXISTING and source.endpoint.invocations == 0


def test_act_correlated_route_is_required_no_bool_compatibility_fallback():
    _, source, _, journal = _scenario()
    assert run_integrated_mock_gateway(ACT_REQUEST, journal, lambda: ACT_CONTEXT, source.endpoint.invoke) is (
        GatewayStatus.DENIED
    )
    assert journal.snapshot is ACT_EMPTY and source.endpoint.invocations == 0


def test_act_prepared_selection_cannot_be_substituted_at_marker_even_if_both_grants_current():
    alternate = replace(SELECTION, issued=OBSERVED, ttl_s=12)
    _, source, _, journal = _scenario((SELECTION, alternate))
    other = replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, selection=alternate))
    assert _run(journal, source, contexts=(ACT_CONTEXT, other)) is GatewayStatus.DENIED
    row = journal.read_exact(ACT)
    assert row is not None and row.phase is Phase.PREPARED and row.act_selection == SELECTION
    assert journal.snapshot.act_claims == {ACT_KEY} and not journal.snapshot.claims
    assert source.endpoint.invocations == 0


def test_act_identifier_can_equal_raw_ask_nonce_without_consuming_ask_domain():
    raw = ACTION.nonce
    proposal = replace(ACT_PROPOSAL, proposal_id=raw)
    key = ActClaimKey(ACT.owner.resource, raw)
    action = replace(ACT, action_id=raw, act_key=key)
    selection = replace(SELECTION, action=action)
    evidence = replace(EVIDENCE, selection=selection, budget=replace(BUDGET, action=action))
    current = replace(ACT_CONTEXT, action=action, proposal=proposal, act_evidence=evidence)
    request = replace(ACT_REQUEST, action=action, proposal=proposal)
    _, source, _, journal = _scenario((selection,))
    assert _run(journal, source, request=request, contexts=(current,) * 4) is GatewayStatus.MOCK_ADMISSION_RECORDED
    assert journal.snapshot.act_claims == {key}
    assert not journal.snapshot.claims and source.endpoint.invocations == 1



@pytest.mark.parametrize(("role", "unit"), [(Role.CAP_VALUE, Unit.WATT), (Role.CAP_VALUE, Unit.PERCENT),
                                           (Role.DHW_TARGET, Unit.CELSIUS)])
def test_act_supported_numeric_shape_is_not_permission_for_compound_or_out_of_scope_role(role, unit):
    current, request = _act_fixtures(role, unit)
    assert evaluate_effective_decision(current.facts, current.proposal, request.proposal, current.now).status is (
        DecisionStatus.ACT_ELIGIBLE
    )
    selection = current.act_evidence.selection
    backend = current.backend
    endpoint = IndependentMockEndpoint(backend.binding, "denied-act-role", lambda: NOW)
    source = EndpointJournalSource(endpoint)
    initial = replace(EMPTY, current_owners=(current.action.owner,))
    scoped = SelectedMockScope(backend.binding, backend.limits, NOW)
    authority = FixtureAuthority(scopes=(scoped,), act_selections=(selection,))
    journal = FakeReservationStore(initial, authority=authority, source=source)
    assert _run(journal, source, request=request, contexts=(current,)) is GatewayStatus.DENIED
    assert journal.snapshot is initial and not journal.snapshot.act_claims
    assert endpoint.invocations == 0
