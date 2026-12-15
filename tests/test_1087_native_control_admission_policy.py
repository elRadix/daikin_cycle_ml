"""Synthetic pure policy; independently selected facts are fixture inputs only."""

from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    ActOptIn,
    AuthorityMatch,
    ConfiguredMode,
    DecisionReason,
    DecisionStatus,
    EffectiveDecision,
    GuardKind,
    GuardState,
    ScopedActGrant,
    ScopedAskGrant,
    SelectedDecisionFacts,
    SelectedGuard,
    evaluate_effective_decision,
    match_scoped_authority,
)
from custom_components.daikin_cycle_ml.engine.native_control_contracts import RequestedProposalMode
from tests.test_native_control_contracts import (
    BINDING,
    CAPABILITY_V1,
    CONSENT,
    PROPOSAL,
    PROPOSAL_NOW,
    SELECTED_SCALAR,
    STAMP,
)

NOW = PROPOSAL_NOW
GUARDS = tuple(SelectedGuard(kind, GuardState.PASS, BINDING, 7, STAMP, 0.1) for kind in GuardKind)
FACTS = SelectedDecisionFacts(
    CAPABILITY_V1,
    SELECTED_SCALAR,
    ConfiguredMode.ASK,
    7,
    "comfort",
    CONSENT.principal_scope,
    GUARDS,
)
ASK = ScopedAskGrant(FACTS.feature, FACTS.policy_revision, CONSENT)
ACT_PROPOSAL = replace(PROPOSAL, mode=RequestedProposalMode.ACT)
ACT_FACTS = replace(FACTS, configured_mode=ConfiguredMode.ACT)
ACT = ScopedActGrant(
    FACTS.feature,
    FACTS.policy_revision,
    FACTS.principal_scope,
    CAPABILITY_V1,
    ActOptIn.EXPLICIT,
    STAMP,
    0.2,
)
INVALID = AuthorityMatch.INVALID_OR_UNSELECTED
MATCH = AuthorityMatch.EXACT_SCOPE_MATCH


def _decision(facts=FACTS, selected=PROPOSAL, declared=PROPOSAL, now=NOW):
    return evaluate_effective_decision(facts, selected, declared, now)


def _match(selected=ASK, declared=ASK, *, facts=FACTS, proposal=PROPOSAL, now=NOW):
    return match_scoped_authority(facts, proposal, proposal, selected, declared, now)


def test_modes_do_not_escalate_or_fall_back():
    assert _decision().status is DecisionStatus.ASK_ELIGIBLE
    assert _decision(ACT_FACTS, ACT_PROPOSAL, ACT_PROPOSAL).status is DecisionStatus.ACT_ELIGIBLE
    assert (
        _decision(replace(FACTS, configured_mode=ConfiguredMode.OFF), None, None).status
        is DecisionStatus.OFF
    )
    advice = replace(PROPOSAL, mode=RequestedProposalMode.ADVISE)
    assert (
        _decision(replace(FACTS, configured_mode=ConfiguredMode.ADVISE), advice, advice).status
        is DecisionStatus.ADVICE_ONLY
    )
    assert _decision(ACT_FACTS).reason is DecisionReason.MODE_MISMATCH
    assert _match(ASK, ASK, facts=replace(FACTS, configured_mode=ConfiguredMode.OFF)) is INVALID
    assert (
        _match(
            ASK, ASK, facts=replace(FACTS, configured_mode=ConfiguredMode.ADVISE), proposal=advice
        )
        is INVALID
    )


@pytest.mark.parametrize(
    "facts",
    [
        None,
        replace(FACTS, configured_mode="ask"),
        replace(FACTS, feature=""),
        replace(FACTS, principal_scope="other scope"),
        replace(FACTS, policy_revision=True),
        replace(FACTS, policy_revision=-1),
    ],
)
def test_malformed_context_fails_closed(facts):
    assert _decision(facts).reason is DecisionReason.INVALID_CONTEXT


def test_changed_proposal_cannot_borrow_valid_guard_context():
    swapped = replace(PROPOSAL, requested=replace(PROPOSAL.requested, magnitude=52))
    assert _decision(declared=swapped).reason is DecisionReason.INVALID_CONTEXT
    assert _decision(now=replace(NOW, seconds=100.25)).reason is DecisionReason.INVALID_CONTEXT


@pytest.mark.parametrize(
    "guards",
    [
        None,
        GUARDS[:-1],
        (*GUARDS[:-1], GUARDS[0]),
        (*GUARDS[:-1], None),
        (*GUARDS[:-1], replace(GUARDS[-1], kind="budget")),
    ],
)
def test_missing_or_untyped_guard_set_denies(guards):
    assert _decision(replace(FACTS, guards=guards)).reason is DecisionReason.INVALID_GUARDS


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"state": "pass"}, DecisionReason.INVALID_GUARDS),
        ({"policy_revision": True}, DecisionReason.INVALID_GUARDS),
        ({"policy_revision": 8}, DecisionReason.INVALID_GUARDS),
        (
            {"binding": replace(BINDING, fence=replace(BINDING.fence, owner_revision=99))},
            DecisionReason.INVALID_GUARDS,
        ),
        ({"observed_at": replace(STAMP, epoch="another")}, DecisionReason.STALE_GUARD),
        ({"observed_at": replace(STAMP, seconds=100.09)}, DecisionReason.STALE_GUARD),
        ({"max_age_s": float("inf")}, DecisionReason.STALE_GUARD),
        ({"state": GuardState.UNKNOWN}, DecisionReason.UNKNOWN_GUARD),
        ({"state": GuardState.BLOCK}, DecisionReason.BLOCKED_GUARD),
    ],
)
def test_one_guard_cannot_be_freshened_or_replaced_by_the_others(change, reason):
    altered = replace(FACTS, guards=(*GUARDS[:-1], replace(GUARDS[-1], **change)))
    assert _decision(altered) == EffectiveDecision(DecisionStatus.DENIED, reason, GuardKind.BUDGET)
    assert _decision(replace(altered, guards=tuple(reversed(altered.guards)))) == _decision(altered)
    assert _match(facts=altered) is INVALID


def test_scoped_grants_are_distinct_and_exact_but_never_consumed():
    assert _match() is MATCH
    assert _match() is MATCH  # Repeatable comparison, not one-use admission.
    assert _match(ACT, ACT, facts=ACT_FACTS, proposal=ACT_PROPOSAL) is MATCH
    assert _match(ASK, ASK, facts=ACT_FACTS, proposal=ACT_PROPOSAL) is INVALID
    assert _match(ACT, ACT) is INVALID
    assert _match(None, ASK) is INVALID
    assert _match(ASK, None) is INVALID


@pytest.mark.parametrize(
    "grant",
    [
        replace(ASK, feature="other"),
        replace(ASK, policy_revision=True),
        replace(ASK, policy_revision=8),
        replace(ASK, consent=None),
        replace(ASK, consent=replace(CONSENT, schema_version=True)),
        replace(ASK, consent=replace(CONSENT, schema_version=2)),
        replace(ASK, consent=replace(CONSENT, consent_id="")),
        replace(ASK, consent=replace(CONSENT, consent_id="other")),
        replace(ASK, consent=replace(CONSENT, principal_scope="other")),
        replace(ASK, consent=replace(CONSENT, proposal=ACT_PROPOSAL)),
        replace(ASK, consent=replace(CONSENT, approved_at=replace(STAMP, epoch="other"))),
        replace(ASK, consent=replace(CONSENT, approved_at=STAMP)),
        replace(ASK, consent=replace(CONSENT, approved_at=NOW)),
        replace(ASK, consent=replace(CONSENT, ttl_s=float("inf"))),
        replace(ASK, consent=replace(CONSENT, ttl_s=0.02)),
        replace(ASK, consent=replace(CONSENT, ttl_s=0.07)),
    ],
)
def test_ask_denies_unsupported_or_changed_grant(grant):
    assert _match(ASK, grant) is INVALID
    assert _match(grant, ASK) is INVALID


@pytest.mark.parametrize(
    "grant",
    [
        replace(ACT, feature="other"),
        replace(ACT, policy_revision=8),
        replace(ACT, opt_in="explicit"),
        replace(ACT, principal_scope=""),
        replace(ACT, principal_scope="other"),
        replace(ACT, capability=replace(CAPABILITY_V1, schema_version=2)),
        replace(ACT, issued=replace(STAMP, epoch="other")),
        replace(ACT, issued=replace(NOW, seconds=100.16)),
        replace(ACT, issued=replace(STAMP, seconds=100.12)),
        replace(ACT, ttl_s=float("inf")),
        replace(ACT, ttl_s=0.1),
        replace(ACT, ttl_s=0.3),
    ],
)
def test_act_denies_unsupported_or_changed_grant(grant):
    assert _match(ACT, grant, facts=ACT_FACTS, proposal=ACT_PROPOSAL) is INVALID
    assert _match(grant, ACT, facts=ACT_FACTS, proposal=ACT_PROPOSAL) is INVALID
