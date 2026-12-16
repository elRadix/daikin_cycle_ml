"""Cross-check pure NC0 vetoes without composing another runtime policy."""

from dataclasses import replace
from itertools import combinations

import pytest

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    BackendEvidence,
    Pairing,
    Writers,
    matches_mock_backend,
)
from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    AuthorityMatch,
    DecisionReason,
    DecisionStatus,
    GuardKind,
    GuardState,
    evaluate_effective_decision,
    match_scoped_authority,
)
from custom_components.daikin_cycle_ml.engine.native_control_entry_scope import (
    EntryScope,
    EntryScopeObservation,
    EntryScopeStatus,
    GlobalPause,
    GlobalPauseObservation,
    entry_scope_status,
)
from tests.test_1087_native_control_admission_policy import (
    ACT,
    ACT_FACTS,
    ACT_PROPOSAL,
    ASK,
    FACTS,
    GUARDS,
    NOW,
)
from tests.test_native_control_contracts import BINDING, LIMITS, PROPOSAL, STAMP


@pytest.mark.parametrize(
    ("which", "expected_scope", "expected_guard"),
    [
        ("eligible", EntryScopeStatus.CHECK_EXISTING_POLICY, None),
        ("pause", EntryScopeStatus.PAUSED, None),
        ("unknown-pause", EntryScopeStatus.UNKNOWN, None),
        ("older-running-revision", EntryScopeStatus.UNKNOWN, None),
        ("stale-running", EntryScopeStatus.UNKNOWN, None),
        ("off-default", EntryScopeStatus.OFF, None),
        ("legacy-active", EntryScopeStatus.CHECK_EXISTING_POLICY, None),
        ("legacy-unresolved", EntryScopeStatus.CHECK_EXISTING_POLICY, None),
        ("external-owner", EntryScopeStatus.CHECK_EXISTING_POLICY, None),
        ("unknown-owner", EntryScopeStatus.CHECK_EXISTING_POLICY, None),
        ("safety", EntryScopeStatus.CHECK_EXISTING_POLICY, GuardKind.OEM_SAFETY),
        ("both-blocked", EntryScopeStatus.CHECK_EXISTING_POLICY, GuardKind.EXCLUSIVITY),
    ],
)
def test_independent_pure_gates_do_not_override_each_others_vetoes(
    which: str, expected_scope: EntryScopeStatus, expected_guard: GuardKind | None,
) -> None:
    scope = EntryScope(BINDING, FACTS.policy_revision, FACTS.configured_mode)
    observed = None if which == "off-default" else EntryScopeObservation(scope, STAMP)
    pause = GlobalPauseObservation(
        {"pause": GlobalPause.PAUSED, "unknown-pause": GlobalPause.UNKNOWN}.get(which, GlobalPause.RUNNING),
        4 if which == "older-running-revision" else 5,
        replace(STAMP, seconds=99) if which == "stale-running" else STAMP,
    )
    writer = {
        "legacy-active": Writers.LEGACY_ACTIVE,
        "legacy-unresolved": Writers.LEGACY_UNRESOLVED,
        "external-owner": Writers.EXTERNAL_OWNER,
        "unknown-owner": Writers.UNKNOWN,
    }.get(which, Writers.MOCK_EXCLUSIVE)
    backend = BackendEvidence(BINDING, LIMITS, STAMP, Pairing.MOCK_CORROBORATED, writer)
    blocked = {
        "safety": frozenset({GuardKind.OEM_SAFETY}),
        "both-blocked": frozenset({GuardKind.OEM_SAFETY, GuardKind.EXCLUSIVITY}),
    }.get(which, frozenset())
    guards = tuple(replace(guard, state=GuardState.BLOCK) if guard.kind in blocked else guard for guard in GUARDS)
    facts = replace(FACTS, guards=guards)

    entry_verdict = entry_scope_status(
        scope, observed, pause, selected_pause_revision=5, now=NOW,
        entry_max_age_s=0.25, pause_max_age_s=0.25,
    )
    backend_verdict = matches_mock_backend(BINDING, backend, PROPOSAL.requested, now=NOW, max_age_s=0.25)
    decision = evaluate_effective_decision(facts, PROPOSAL, PROPOSAL, NOW)
    authority = match_scoped_authority(facts, PROPOSAL, PROPOSAL, ASK, ASK, NOW)
    assert entry_verdict is expected_scope
    assert backend_verdict is (writer is Writers.MOCK_EXCLUSIVE)
    assert (decision.status is DecisionStatus.ASK_ELIGIBLE) is (not blocked)
    assert (authority is AuthorityMatch.EXACT_SCOPE_MATCH) is (not blocked)
    if blocked:
        assert decision.reason is DecisionReason.BLOCKED_GUARD
        assert decision.guard is expected_guard

    reordered = replace(facts, guards=tuple(reversed(guards)))
    assert evaluate_effective_decision(reordered, PROPOSAL, PROPOSAL, NOW) == decision
    assert match_scoped_authority(reordered, PROPOSAL, PROPOSAL, ASK, ASK, NOW) is authority
    assert evaluate_effective_decision(facts, PROPOSAL, PROPOSAL, NOW) == decision
    # This is an assertion over the four published projections, not admission.
    assert (
        entry_verdict is EntryScopeStatus.CHECK_EXISTING_POLICY
        and backend_verdict
        and decision.status is DecisionStatus.ASK_ELIGIBLE
        and authority is AuthorityMatch.EXACT_SCOPE_MATCH
    ) is (which == "eligible")


# Pin the documented reason order independently of its implementation enum.
_ORDER = (
    GuardKind.PAIRING, GuardKind.EXCLUSIVITY, GuardKind.READINESS, GuardKind.COMFORT,
    GuardKind.OEM_SAFETY, GuardKind.DWELL, GuardKind.BUDGET,
)


@pytest.mark.parametrize(("first", "second"), tuple(combinations(_ORDER, 2)))
@pytest.mark.parametrize(
    ("state", "stamp", "reason"),
    [
        (GuardState.BLOCK, STAMP, DecisionReason.BLOCKED_GUARD),
        (GuardState.UNKNOWN, STAMP, DecisionReason.UNKNOWN_GUARD),
        (GuardState.BLOCK, replace(STAMP, seconds=99), DecisionReason.STALE_GUARD),
    ],
)
def test_all_guard_pairs_obey_explicit_reason_order_without_escalating(
    first, second, state, stamp, reason,
) -> None:
    for facts, proposal, grant in ((FACTS, PROPOSAL, ASK), (ACT_FACTS, ACT_PROPOSAL, ACT)):
        guards = []
        for g in GUARDS:
            if g.kind is first:
                g = replace(g, state=state, observed_at=stamp)
            if g.kind is second:
                g = replace(g, state=GuardState.BLOCK)
            guards.append(g)
        for ordered in (tuple(guards), tuple(reversed(guards))):
            selected = replace(facts, guards=ordered)
            denied = evaluate_effective_decision(selected, proposal, proposal, NOW)
            assert (denied.status, denied.reason, denied.guard) == (DecisionStatus.DENIED, reason, first)
            assert (match_scoped_authority(selected, proposal, proposal, grant, grant, NOW)
                    is AuthorityMatch.INVALID_OR_UNSELECTED)
