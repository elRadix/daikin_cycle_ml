"""Failure injection for the same in-memory admission journal. No adapters."""
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    BindingSnapshot, EndpointRef, MonotonicStamp, QuantityLimits, Role, Unit,
)
from tests.native_mock_journal import (
    ActClaimKey, ActEligibility, ActSelection, AdmittedEvent, CorrelatedMockReadback, FakeReservationStore, Fault, FixtureAuthority, Phase, Readback, RestorePhase, RestoreRequest,
    Result, SelectedMockScope, SelectedRestore,
)
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE, OWNER

MARK = replace(ELIGIBLE, expected_revision=1)
PROOF = Readback(OWNER, ACTION.wanted, MARK.now + 1, True)


def prepared():
    store = FakeReservationStore(BASE)
    assert store.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
    return store


def marked():
    store = prepared()
    assert store.mark_dispatch_risk(ACTION, MARK)[0] is Result.DISPATCH_RISK
    return store


def test_before_commit_and_lost_ack_have_distinct_recovery():
    store = prepared()
    before = store.snapshot
    assert store.mark_dispatch_risk(ACTION, MARK, Fault.BEFORE_COMMIT) == (Result.BEFORE_COMMIT_FAILURE, None)
    assert store.snapshot is before
    assert FakeReservationStore(before).read_exact(ACTION).phase is Phase.PREPARED
    assert store.mark_dispatch_risk(ACTION, MARK, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
    recovered = FakeReservationStore(store.snapshot)
    row = recovered.read_exact(ACTION)
    assert row.phase is Phase.DISPATCH_RISK and row.restore_original == ACTION.original
    assert recovered.mark_dispatch_risk(ACTION, MARK) == (Result.EXISTING, row)
    assert recovered.snapshot.revision == 2
    assert recovered.snapshot.in_flight == before.in_flight
    assert recovered.snapshot.claims == before.claims


@pytest.mark.parametrize("changes", [
    {"expected_revision": 0}, {"now": ELIGIBLE.expires_at, "expires_at": ELIGIBLE.expires_at + 1},
    {"now": ELIGIBLE.now - 1}, {"selected_action": None},
])
def test_marker_cannot_replace_reservation_authority_or_expiry(changes):
    store = prepared()
    before = store.snapshot
    assert store.mark_dispatch_risk(ACTION, replace(MARK, **changes)) == (Result.DENIED, None)
    assert store.snapshot is before


@pytest.mark.parametrize("change", ["claim", "fence", "restore", "phase", "retention"])
def test_corrupt_or_retention_incomplete_reload_is_fenced(change):
    before = marked().snapshot
    row = before.rows[0]
    states = {
        "claim": replace(before, claims=frozenset()),
        "fence": replace(before, in_flight=frozenset()),
        "restore": replace(before, rows=(replace(row, restore_original=ACTION.wanted),)),
        "phase": replace(before, rows=(replace(row, phase=Phase.PREPARED),)),
        "retention": replace(before, retention_complete=False),
    }
    store = FakeReservationStore(states[change])
    assert store.read_exact(ACTION) is None
    assert store.reserve(ACTION, ELIGIBLE) == (Result.DENIED, None)
    assert store.record_outcome(ACTION, 2, PROOF) == (Result.DENIED, None)
    assert store.snapshot is states[change]


def test_unresolved_outcome_requires_durable_commit_even_if_readback_matches():
    store = marked()
    before = store.snapshot
    assert store.record_outcome(ACTION, 1, PROOF) == (Result.DENIED, None)
    assert store.record_outcome(ACTION, 2, PROOF, Fault.BEFORE_COMMIT) == (Result.BEFORE_COMMIT_FAILURE, None)
    assert store.snapshot is before
    assert store.record_outcome(ACTION, 2, PROOF, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
    recovered = FakeReservationStore(store.snapshot)
    row = recovered.read_exact(ACTION)
    assert row.phase is Phase.UNRESOLVED and recovered.snapshot.revision == 3
    assert recovered.record_outcome(ACTION, 3, None) == (Result.EXISTING, row)
    assert recovered.snapshot.revision == 3


@pytest.mark.parametrize("proof", [
    None, replace(PROOF, independently_observed=False), replace(PROOF, observed_at=MARK.now),
    replace(PROOF, observed=ACTION.original), replace(PROOF, owner=replace(OWNER, principal_scope="other")),
    replace(PROOF, owner=replace(OWNER, fence=replace(OWNER.fence, epoch="restart"))),
])
def test_unknown_or_wrong_readback_retains_obligation_and_disallows_replay(proof):
    store = marked()
    status, row = store.record_outcome(ACTION, 2, proof)
    assert status is Result.UNRESOLVED and row.phase is Phase.UNRESOLVED
    assert row.restore_original == ACTION.original
    assert store.snapshot.claims == {ACTION.nonce}
    assert store.snapshot.in_flight == {OWNER.resource}
    assert store.record_outcome(ACTION, 3, PROOF) == (Result.EXISTING, row)


def test_owner_epoch_turnover_fences_marker_and_confirmation():
    successor = replace(OWNER, fence=replace(OWNER.fence, epoch="restart"))
    pre = FakeReservationStore(replace(prepared().snapshot, current_owners=(successor,)))
    assert pre.mark_dispatch_risk(ACTION, MARK) == (Result.DENIED, None)
    post = FakeReservationStore(replace(marked().snapshot, current_owners=(successor,)))
    assert post.record_outcome(ACTION, 2, PROOF)[0] is Result.UNRESOLVED
    assert post.snapshot.in_flight == {OWNER.resource}


def test_full_capacity_never_evicts_unresolved_or_claims():
    prior = FakeReservationStore(replace(marked().snapshot, capacity=1))
    assert prior.record_outcome(ACTION, 2, None)[0] is Result.UNRESOLVED
    extra_owner = replace(OWNER, resource=replace(OWNER.resource, component_id="different"))
    extra = replace(ACTION, action_id="new", nonce="new", owner=extra_owner)
    store = FakeReservationStore(replace(prior.snapshot, current_owners=(OWNER, extra_owner)))
    snapshot = store.snapshot
    gate = replace(MARK, expected_revision=3, current_owner=extra_owner, selected_action=extra)
    assert store.reserve(extra, gate) == (Result.DENIED, None)
    assert store.snapshot is snapshot


def test_atomic_fake_handoff_needs_current_ack_and_is_once_only():
    store = marked()
    seen = []

    def spy(snapshot, row):
        seen.append((snapshot.revision, row.action, row.phase))
        return True

    assert not FakeReservationStore(store.snapshot).with_current_dispatch_risk(ACTION, 2, spy)
    forged = replace(ACTION, fingerprint="changed")
    assert not store.with_current_dispatch_risk(forged, 2, spy)
    assert not store.with_current_dispatch_risk(ACTION, 1, spy)
    assert seen == []
    assert store.with_current_dispatch_risk(ACTION, 2, spy)
    assert not store.with_current_dispatch_risk(ACTION, 2, spy)
    assert seen == [(2, ACTION, Phase.DISPATCH_RISK)]


def test_lost_marker_ack_no_callback_even_with_exact_recovered_row():
    store = prepared()
    assert store.mark_dispatch_risk(ACTION, MARK, Fault.LOSE_ACK)[0] is Result.UNKNOWN
    assert store.read_exact(ACTION).phase is Phase.DISPATCH_RISK
    assert not store.with_current_dispatch_risk(ACTION, 2, lambda *_: pytest.fail("unexpected fake handoff"))


@pytest.mark.parametrize("fails", [False, True])
def test_decline_or_callback_error_cannot_reopen_handoff(fails):
    store = marked()

    def decline(*_):
        if fails:
            raise RuntimeError("fake callback failure")
        return False

    if fails:
        with pytest.raises(RuntimeError, match="fake callback failure"):
            store.with_current_dispatch_risk(ACTION, 2, decline)
    else:
        assert not store.with_current_dispatch_risk(ACTION, 2, decline)
    assert not store.with_current_dispatch_risk(ACTION, 2, lambda *_: pytest.fail("unexpected fake handoff"))
    assert store.read_exact(ACTION).phase is Phase.DISPATCH_RISK


def test_mark_and_outcome_require_existing_ordered_phases():
    store = FakeReservationStore(BASE)
    assert store.mark_dispatch_risk(ACTION, ELIGIBLE) == (Result.DENIED, None)
    assert store.record_outcome(ACTION, 0, PROOF) == (Result.DENIED, None)
    store = prepared()
    assert store.record_outcome(ACTION, 1, PROOF) == (Result.DENIED, None)
    assert store.read_exact(ACTION).phase is Phase.PREPARED


def test_marker_only_does_not_confirm_matching_current_readback():
    store = marked()
    # No volatile handoff was consumed and no admitted event was recorded.
    status, row = store.record_outcome(ACTION, 2, PROOF)
    assert status is Result.UNRESOLVED
    assert row.phase is Phase.UNRESOLVED
    assert store.snapshot.in_flight == {OWNER.resource}


def test_far_future_readback_after_lost_marker_ack_is_not_confirmation():
    store = prepared()
    assert store.mark_dispatch_risk(ACTION, MARK, Fault.LOSE_ACK)[0] is Result.UNKNOWN
    recovered = FakeReservationStore(store.snapshot)
    assert recovered.read_exact(ACTION).phase is Phase.DISPATCH_RISK
    status, row = recovered.record_outcome(ACTION, 2, replace(PROOF, observed_at=999_999_999))
    assert status is Result.UNRESOLVED and row.phase is Phase.UNRESOLVED
    assert row.restore_original == ACTION.original


def test_boolean_fake_handoff_does_not_create_durable_admission_evidence():
    store = marked()
    assert store.with_current_dispatch_risk(ACTION, 2, lambda *_: True)
    recovered = FakeReservationStore(store.snapshot)
    status, row = recovered.record_outcome(ACTION, 2, PROOF)
    assert status is Result.UNRESOLVED and row.phase is Phase.UNRESOLVED
    assert recovered.snapshot.claims == {ACTION.nonce}


def stamp(seconds):
    return MonotonicStamp(OWNER.fence.epoch, seconds)


BINDING = BindingSnapshot(
    OWNER.resource, EndpointRef("fake", "registry", "entry", "device", "channel", Role.DHW_TARGET),
    OWNER.fence, "a" * 64, 7,
)
LIMITS = QuantityLimits(Unit.CELSIUS, 30, 60, .5)
ACQUISITION = SelectedMockScope(BINDING, LIMITS, stamp(10.2))
SETTLE = replace(ACQUISITION, now=stamp(11))
EVENT = AdmittedEvent(ACTION, BINDING, 2, "independent-fake-event-A", 19, stamp(10.2))
READING = CorrelatedMockReadback(ACTION, BINDING, EVENT.admission_id, 19, 20, stamp(10.8), ACTION.wanted, True)
RESTORE = RestoreRequest(ACTION, "restore-A", "separate-restore-nonce", ACTION.original)
RESTORE_SELECTION = SelectedRestore(RESTORE, replace(ACQUISITION, now=stamp(12)), 4, 13, "restore-permit-A")
HELD_READ = replace(READING, sequence=21, observed=stamp(11.9))


MARK_SCOPE = replace(ACQUISITION, now=stamp(MARK.now))
AUTHORITY = FixtureAuthority(
    scopes=(MARK_SCOPE, ACQUISITION, SETTLE, RESTORE_SELECTION.scope),
    admissions=(EVENT,), readings=(READING, HELD_READ), restore_permits=(RESTORE_SELECTION,),
)


def marked_correlated(authority=AUTHORITY):
    store = FakeReservationStore(prepared().snapshot, authority=authority)
    assert store.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE)[0] is Result.DISPATCH_RISK
    return store


def admitted(fault=Fault.NONE):
    store = marked_correlated()
    status, _ = store.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, lambda *_: EVENT, fault)
    assert status is (Result.ADMITTED if fault is Fault.NONE else Result.UNKNOWN)
    return store


def confirmed():
    store = admitted()
    assert store.record_correlated_outcome(ACTION, 3, SETTLE, READING)[0] is Result.CONFIRMED
    return store


def test_correlated_mock_admission_reloads_without_a_handoff_permit():
    store = admitted(Fault.LOSE_ACK)
    recovered = FakeReservationStore(store.snapshot, authority=AUTHORITY)
    assert recovered.read_exact(ACTION).admission == EVENT
    assert recovered.with_correlated_dispatch_risk(
        ACTION, 2, ACQUISITION, lambda *_: pytest.fail("unexpected fake invocation"),
    ) == (Result.DENIED, None)
    status, row = recovered.record_correlated_outcome(ACTION, 3, SETTLE, READING, Fault.LOSE_ACK)
    assert status is Result.UNKNOWN and row is None
    persisted = FakeReservationStore(recovered.snapshot, authority=AUTHORITY).read_exact(ACTION)
    assert persisted.phase is Phase.CONFIRMED and persisted.confirmed_sequence == READING.sequence
    assert recovered.snapshot.in_flight == {OWNER.resource}


def test_unsaved_admitted_event_cannot_confirm_across_reload():
    store = admitted(Fault.BEFORE_COMMIT)
    recovered = FakeReservationStore(store.snapshot, authority=AUTHORITY)
    assert recovered.read_exact(ACTION).phase is Phase.DISPATCH_RISK
    assert recovered.record_correlated_outcome(ACTION, 2, SETTLE, READING)[0] is Result.UNRESOLVED


@pytest.mark.parametrize("clock", [stamp(9), stamp(11), stamp(float("nan")), MonotonicStamp("restart", 10.2)])
def test_mock_handoff_rejects_bad_clock_before_callback(clock):
    store = marked_correlated()
    assert store.with_correlated_dispatch_risk(
        ACTION, 2, replace(ACQUISITION, now=clock), lambda *_: pytest.fail("unexpected fake invocation"),
    ) == (Result.DENIED, None)


@pytest.mark.parametrize("event", [
    None, replace(EVENT, action=replace(ACTION, action_id="different")),
    replace(EVENT, binding=replace(BINDING, source_revision=8)),
    replace(EVENT, marker_revision=1), replace(EVENT, observed=stamp(999_999_999)),
    replace(EVENT, admission_id=""), replace(EVENT, sequence=True),
])
def test_bad_event_after_possible_fake_send_is_unknown_and_cannot_replay(event):
    store = marked_correlated(replace(AUTHORITY, admissions=(event,)))
    assert store.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, lambda *_: event) == (Result.UNKNOWN, None)
    assert store.read_exact(ACTION).phase is Phase.DISPATCH_RISK
    assert not store.with_current_dispatch_risk(ACTION, 2, lambda *_: pytest.fail("unexpected fake invocation"))


@pytest.mark.parametrize("reading", [
    None, replace(READING, independently_observed=False), replace(READING, admission_id="other"),
    replace(READING, admitted_sequence=18), replace(READING, sequence=19),
    replace(READING, observed=stamp(999_999_999)), replace(READING, observed=EVENT.observed),
    replace(READING, binding=replace(BINDING, source_revision=8)),
    replace(READING, action=replace(ACTION, fingerprint="changed")),
    replace(READING, value=ACTION.original),
])
def test_uncorrelated_or_future_readback_remains_fenced(reading):
    store = admitted()
    result, row = store.record_correlated_outcome(ACTION, 3, SETTLE, reading)
    assert result is Result.UNRESOLVED and row.confirmed_sequence is None
    assert store.snapshot.in_flight == {OWNER.resource}


def test_typed_restore_is_distinct_and_exact_with_durable_lost_ack():
    store = confirmed()
    snapshot = store.snapshot
    assert store.prepare_typed_restore(RESTORE, RESTORE_SELECTION, HELD_READ, Fault.BEFORE_COMMIT) == (
        Result.BEFORE_COMMIT_FAILURE, None,
    )
    assert store.snapshot is snapshot
    assert store.prepare_typed_restore(RESTORE, RESTORE_SELECTION, HELD_READ, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
    recovered = FakeReservationStore(store.snapshot, authority=AUTHORITY)
    row = recovered.read_exact(ACTION)
    assert row.restore.request == RESTORE and row.restore.independent_sequence == 21
    assert recovered.prepare_typed_restore(RESTORE, RESTORE_SELECTION, HELD_READ) == (Result.EXISTING, row)
    assert recovered.snapshot.claims == {ACTION.nonce, RESTORE.nonce}
    assert recovered.snapshot.in_flight == {OWNER.resource}


@pytest.mark.parametrize("reason", ["wrong_value", "same_value_external", "clock", "old_observation", "wrong_grant"])
def test_typed_restore_abstains_without_fresh_unchanged_held_state(reason):
    store = confirmed()
    request, selected, reading = RESTORE, RESTORE_SELECTION, HELD_READ
    if reason == "wrong_value":
        request = replace(request, value=ACTION.wanted)
        selected = replace(selected, request=request)
    elif reason == "same_value_external":
        reading = replace(reading, binding=replace(reading.binding, source_revision=8))
    elif reason == "clock":
        selected = replace(selected, scope=replace(selected.scope, now=MonotonicStamp("restart", 12)))
    elif reason == "old_observation":
        reading = READING
    else:
        selected = replace(selected, request=replace(request, nonce="unrelated"))
    before = store.snapshot
    assert store.prepare_typed_restore(request, selected, reading) == (Result.DENIED, None)
    assert store.snapshot is before
    assert store.read_exact(ACTION).restore is None


def test_correlated_evidence_rejects_corrupted_lineage_nonterminal_or_stale_revision():
    store = admitted()
    before = store.snapshot
    row = before.rows[0]
    corrupt = FakeReservationStore(replace(before, rows=(replace(row, marker_revision=1),)))
    assert corrupt.read_exact(ACTION) is None
    assert corrupt.record_correlated_outcome(ACTION, 3, SETTLE, READING) == (Result.DENIED, None)
    assert prepared().record_correlated_outcome(ACTION, 1, SETTLE, READING) == (Result.DENIED, None)
    assert store.record_correlated_outcome(ACTION, 2, SETTLE, READING) == (Result.DENIED, None)
    assert store.record_correlated_outcome(ACTION, 3, SETTLE, READING, Fault.BEFORE_COMMIT) == (
        Result.BEFORE_COMMIT_FAILURE, None,
    )
    assert store.snapshot is before
    settled = confirmed()
    status, read = settled.record_correlated_outcome(ACTION, 4, SETTLE, READING)
    assert status is Result.EXISTING and read.phase is Phase.CONFIRMED


def test_restore_id_and_nonce_can_never_be_used_as_new_admission():
    store = confirmed()
    assert admitted().prepare_typed_restore(RESTORE, RESTORE_SELECTION, HELD_READ) == (Result.DENIED, None)
    conflict = replace(RESTORE, nonce=ACTION.nonce)
    conflicting_selection = replace(RESTORE_SELECTION, request=conflict)
    conflicting = FakeReservationStore(store.snapshot, authority=replace(AUTHORITY, restore_permits=(conflicting_selection,)))
    assert conflicting.prepare_typed_restore(conflict, conflicting_selection, HELD_READ) == (Result.ACTION_CONFLICT, None)
    assert store.prepare_typed_restore(RESTORE, RESTORE_SELECTION, HELD_READ)[0] is Result.RESTORE_PREPARED
    duplicate = replace(ACTION, action_id=RESTORE.restore_action_id, nonce="unrelated")
    assert store.reserve(duplicate, replace(ELIGIBLE, selected_action=duplicate, expected_revision=5)) == (
        Result.ACTION_CONFLICT, None,
    )


def test_correlated_marker_cannot_choose_a_new_registry_route_after_ack():
    changed = replace(BINDING, endpoint=replace(BINDING.endpoint, registry_id="different-registry"))
    other_scope = replace(ACQUISITION, binding=changed)
    other_event = replace(EVENT, binding=changed)
    # An independently valid second route/event still cannot replace the marker.
    store = marked_correlated(replace(AUTHORITY, scopes=(*AUTHORITY.scopes, other_scope),
                                     admissions=(*AUTHORITY.admissions, other_event)))
    assert store.with_correlated_dispatch_risk(ACTION, 2, other_scope, lambda *_: other_event) == (
        Result.DENIED, None,
    )


def test_correlated_outcome_bad_current_clock_returns_withheld():
    store = admitted()
    status, row = store.record_correlated_outcome(ACTION, 3, replace(SETTLE, now=None), READING)
    assert status is Result.UNRESOLVED and row.phase is Phase.UNRESOLVED


def test_restore_observation_must_postdate_confirmed_observation():
    store = confirmed()
    backwards = replace(HELD_READ, observed=stamp(10.6))
    store = FakeReservationStore(store.snapshot, authority=replace(AUTHORITY, readings=(READING, backwards)))
    assert store.prepare_typed_restore(RESTORE, RESTORE_SELECTION, backwards) == (Result.DENIED, None)


def test_self_consistent_caller_readback_without_independent_fixture_is_withheld():
    store = FakeReservationStore(admitted().snapshot, authority=replace(AUTHORITY, readings=()))
    assert store.record_correlated_outcome(ACTION, 3, SETTLE, READING)[0] is Result.UNRESOLVED


def test_restore_selection_is_not_authority_and_corrupt_row_reloads_unknown():
    store = FakeReservationStore(confirmed().snapshot, authority=replace(AUTHORITY, restore_permits=()))
    assert store.prepare_typed_restore(RESTORE, RESTORE_SELECTION, HELD_READ) == (Result.DENIED, None)
    broken = FakeReservationStore(replace(store.snapshot, rows=(None,)))
    assert broken.read_exact(ACTION) is None


def test_correlated_mark_rejects_missing_ambiguous_or_malformed_independent_scope():
    for authority, scope in (
        (FixtureAuthority(), MARK_SCOPE),
        (replace(AUTHORITY, scopes=(MARK_SCOPE, MARK_SCOPE)), MARK_SCOPE),
        (AUTHORITY, replace(MARK_SCOPE, now=None)),
        (AUTHORITY, ACQUISITION),  # Independently selected for a different instant.
    ):
        store = FakeReservationStore(prepared().snapshot, authority=authority)
        before = store.snapshot
        assert store.mark_correlated_dispatch_risk(ACTION, MARK, scope) == (Result.DENIED, None)
        assert store.snapshot is before


RESTORE_MARK_SCOPE = replace(ACQUISITION, now=stamp(12.2))
RESTORE_FINAL_SCOPE = replace(ACQUISITION, now=stamp(12.5))
RESTORE_SETTLE_SCOPE = replace(ACQUISITION, now=stamp(13.2))
RESTORE_MARK_HELD = replace(HELD_READ, sequence=22, observed=stamp(12.1))
RESTORE_FINAL_HELD = replace(HELD_READ, sequence=23, observed=stamp(12.4))
RESTORE_ACTION = replace(
    ACTION, action_id=RESTORE.restore_action_id, nonce=RESTORE.nonce, fingerprint=RESTORE_SELECTION.permit_id,
    original=ACTION.wanted, wanted=ACTION.original,
)
RESTORE_EVENT = AdmittedEvent(RESTORE_ACTION, BINDING, 6, "independent-fake-restore-A", 24, stamp(12.5))
RESTORED = CorrelatedMockReadback(
    RESTORE_ACTION, BINDING, RESTORE_EVENT.admission_id, 24, 25, stamp(13), ACTION.original, True,
)
RESTORE_AUTH = replace(
    AUTHORITY, scopes=(*AUTHORITY.scopes, RESTORE_MARK_SCOPE, RESTORE_FINAL_SCOPE, RESTORE_SETTLE_SCOPE),
    admissions=(*AUTHORITY.admissions, RESTORE_EVENT),
    readings=(*AUTHORITY.readings, RESTORE_MARK_HELD, RESTORE_FINAL_HELD, RESTORED),
)


def restore_prepared(**kwargs):
    store = FakeReservationStore(confirmed().snapshot, authority=RESTORE_AUTH, **kwargs)
    assert store.prepare_typed_restore(RESTORE, RESTORE_SELECTION, HELD_READ)[0] is Result.RESTORE_PREPARED
    return store


def restore_marked():
    store = restore_prepared()
    assert store.mark_restore_risk(ACTION, 5, RESTORE_MARK_SCOPE, RESTORE_MARK_HELD)[0] is Result.RESTORE_RISK
    return store


def restore_admitted():
    store = restore_marked()
    def callback(_snapshot, _row, restore):
        assert restore == RESTORE_ACTION
        return RESTORE_EVENT
    assert store.with_current_restore_risk(
        ACTION, 6, RESTORE_FINAL_SCOPE, RESTORE_FINAL_HELD, callback,
    )[0] is Result.RESTORE_ADMITTED
    return store


def test_restore_end_to_end_atomically_releases_exact_fence_and_keeps_tombstones():
    store = restore_admitted()
    assert store.snapshot.in_flight == {OWNER.resource}
    assert store.settle_restore(ACTION, 7, RESTORE_SETTLE_SCOPE, RESTORED, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
    recovered = FakeReservationStore(store.snapshot, authority=RESTORE_AUTH)
    row = recovered.read_exact(ACTION)
    assert row.restore.phase is RestorePhase.RELEASED
    assert row.restore.released_reading == RESTORED
    assert not recovered.snapshot.in_flight
    assert recovered.snapshot.claims == {ACTION.nonce, RESTORE.nonce}
    assert recovered.reserve(ACTION, ELIGIBLE) == (Result.EXISTING, row)
    next_action = replace(ACTION, action_id="fresh-action", nonce="fresh-consent")
    next_gate = replace(ELIGIBLE, expected_revision=8, selected_action=next_action)
    assert recovered.reserve(next_action, next_gate)[0] is Result.PREPARED
    assert recovered.read_exact(ACTION).restore.phase is RestorePhase.RELEASED


@pytest.mark.parametrize("clock", [stamp(12.15), stamp(13), MonotonicStamp("restart", 12.5)])
def test_bad_post_marker_clock_does_not_invoke_restore(clock):
    store = restore_marked()
    scope = replace(RESTORE_FINAL_SCOPE, now=clock)
    status, _ = store.with_current_restore_risk(
        ACTION, 6, scope, RESTORE_FINAL_HELD, lambda *_: pytest.fail("unexpected fake invocation"),
    )
    assert status is Result.DENIED
    assert store.snapshot.in_flight == {OWNER.resource}


def test_pre_marker_failure_and_lost_ack_remain_distinct_without_retry():
    store = restore_prepared()
    initial = store.snapshot
    assert store.mark_restore_risk(ACTION, 5, RESTORE_MARK_SCOPE, RESTORE_MARK_HELD, Fault.BEFORE_COMMIT) == (
        Result.BEFORE_COMMIT_FAILURE, None,
    )
    assert store.snapshot is initial
    assert store.mark_restore_risk(ACTION, 5, RESTORE_MARK_SCOPE, RESTORE_MARK_HELD, Fault.LOSE_ACK) == (
        Result.UNKNOWN, None,
    )
    recovered = FakeReservationStore(store.snapshot, authority=RESTORE_AUTH)
    assert recovered.read_exact(ACTION).restore.phase is RestorePhase.RISK
    for target in (store, recovered):
        assert target.with_current_restore_risk(
            ACTION, 6, RESTORE_FINAL_SCOPE, RESTORE_FINAL_HELD, lambda *_: pytest.fail("unexpected fake invocation"),
        ) == (Result.DENIED, None)
    assert recovered.settle_restore(ACTION, 6, RESTORE_SETTLE_SCOPE, RESTORED)[0] is Result.RESTORE_UNRESOLVED
    assert recovered.snapshot.in_flight == {OWNER.resource}


@pytest.mark.parametrize("reading", [
    None, replace(RESTORED, value=ACTION.wanted), replace(RESTORED, observed=stamp(999_999_999)),
    replace(RESTORED, admission_id="other"), replace(RESTORED, binding=replace(BINDING, source_revision=8)),
])
def test_restore_readback_without_exact_independent_original_keeps_fence(reading):
    store = restore_admitted()
    assert store.settle_restore(ACTION, 7, RESTORE_SETTLE_SCOPE, reading)[0] is Result.RESTORE_UNRESOLVED
    assert store.snapshot.in_flight == {OWNER.resource}


def test_dynamic_source_does_not_fall_back_to_seeded_reading_or_admission():
    class EmptyEndpoint:
        def select_admission(self, *_):
            return None

        def select_readback(self, *_):
            return None

    store = FakeReservationStore(prepared().snapshot, authority=AUTHORITY, source=EmptyEndpoint())
    assert store.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE)[0] is Result.DISPATCH_RISK
    assert store.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, lambda *_: EVENT) == (Result.UNKNOWN, None)
    store = FakeReservationStore(admitted().snapshot, authority=AUTHORITY, source=EmptyEndpoint())
    assert store.record_correlated_outcome(ACTION, 3, SETTLE, READING)[0] is Result.UNRESOLVED


@pytest.mark.parametrize("error", [LookupError, ValueError, TimeoutError])
def test_dynamic_source_error_is_withheld_no_seed_fallback(error):
    class FailingEndpoint:
        def select_admission(self, *_):
            raise error("fixture unavailable")
        def select_readback(self, *_):
            raise error("fixture unavailable")

    store = FakeReservationStore(prepared().snapshot, authority=AUTHORITY, source=FailingEndpoint())
    assert store.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE)[0] is Result.DISPATCH_RISK
    assert store.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, lambda *_: EVENT) == (Result.UNKNOWN, None)
    store = FakeReservationStore(admitted().snapshot, authority=AUTHORITY, source=FailingEndpoint())
    assert store.record_correlated_outcome(ACTION, 3, SETTLE, READING)[0] is Result.UNRESOLVED


def test_restore_corrupt_phase_risk_or_event_lineage_never_releases():
    store = restore_admitted()
    snapshot = store.snapshot
    row = snapshot.rows[0]
    for corrupted in (
        replace(row.restore, phase="unrecognized"),
        replace(row.restore, mark_revision=999),
        replace(row.restore, event=replace(RESTORE_EVENT, marker_revision=1)),
    ):
        fake = FakeReservationStore(replace(snapshot, rows=(replace(row, restore=corrupted),)), authority=RESTORE_AUTH)
        assert fake.read_exact(ACTION) is None
        assert fake.settle_restore(ACTION, 7, RESTORE_SETTLE_SCOPE, RESTORED) == (Result.DENIED, None)
        assert fake.snapshot.in_flight == {OWNER.resource}


def test_restore_malformed_attempt_never_invokes_or_clears_the_held_parent():
    store = restore_prepared()
    for revision, proof in ((0, RESTORE_MARK_HELD), (5, None)):
        assert store.mark_restore_risk(ACTION, revision, RESTORE_MARK_SCOPE, proof) == (Result.DENIED, None)
    assert store.settle_restore(ACTION, 5, RESTORE_SETTLE_SCOPE, RESTORED) == (Result.DENIED, None)
    armed = restore_marked()
    altered = replace(ACTION, fingerprint="changed")
    assert armed.with_current_restore_risk(
        altered, 6, RESTORE_FINAL_SCOPE, RESTORE_FINAL_HELD, lambda *_: pytest.fail("unexpected fake invocation"),
    ) == (Result.DENIED, None)
    armed = restore_marked()
    for target in (armed, FakeReservationStore(armed.snapshot, authority=RESTORE_AUTH)):
        assert target.with_current_restore_risk(
            ACTION, 6, RESTORE_FINAL_SCOPE, RESTORE_MARK_HELD, lambda *_: pytest.fail("unexpected fake invocation"),
        ) == (Result.DENIED, None)
    assert armed.snapshot.in_flight == {OWNER.resource}


@pytest.mark.parametrize("kind", ["raises", "no_event", "admission_persist_failure"])
def test_failed_restore_callback_or_save_never_reopens_handoff(kind):
    store = restore_marked()
    def callback(*_):
        if kind == "raises":
            raise TimeoutError("synthetic transport loss")
        return None if kind == "no_event" else RESTORE_EVENT
    fault = Fault.BEFORE_COMMIT if kind == "admission_persist_failure" else Fault.NONE
    assert store.with_current_restore_risk(
        ACTION, 6, RESTORE_FINAL_SCOPE, RESTORE_FINAL_HELD, callback, fault,
    ) == (Result.UNKNOWN, None)
    assert store.with_current_restore_risk(
        ACTION, 6, RESTORE_FINAL_SCOPE, RESTORE_FINAL_HELD, lambda *_: pytest.fail("unexpected fake invocation"),
    ) == (Result.DENIED, None)
    assert store.settle_restore(ACTION, 6, RESTORE_SETTLE_SCOPE, RESTORED)[0] is Result.RESTORE_UNRESOLVED


def test_restore_confirm_write_failure_stays_fenced_until_durable_result():
    store = restore_admitted()
    initial = store.snapshot
    assert store.settle_restore(ACTION, 7, RESTORE_SETTLE_SCOPE, RESTORED, Fault.BEFORE_COMMIT) == (
        Result.BEFORE_COMMIT_FAILURE, None,
    )
    assert store.snapshot is initial
    status, row = store.settle_restore(ACTION, 7, RESTORE_SETTLE_SCOPE, RESTORED)
    assert status is Result.RELEASED
    assert store.settle_restore(ACTION, 8, RESTORE_SETTLE_SCOPE, RESTORED) == (Result.EXISTING, row)


def test_restore_permit_removed_on_reload_blocks_marker_despite_valid_hold():
    initial = restore_prepared().snapshot
    recovered = FakeReservationStore(initial, authority=replace(RESTORE_AUTH, restore_permits=()))
    assert recovered.mark_restore_risk(ACTION, 5, RESTORE_MARK_SCOPE, RESTORE_MARK_HELD) == (Result.DENIED, None)
    assert recovered.snapshot is initial


def test_correlated_final_refusal_consumes_live_permit_for_exact_marker():
    store = marked_correlated()
    wrong_scope = replace(ACQUISITION, now=MonotonicStamp("restart", 10.2))
    def unexpected(*_):
        pytest.fail("the refused live attempt must not reopen an invocation")
    assert store.with_correlated_dispatch_risk(ACTION, 2, wrong_scope, unexpected) == (Result.DENIED, None)
    assert store.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, unexpected) == (Result.DENIED, None)
    assert store.read_exact(ACTION).phase is Phase.DISPATCH_RISK
    assert store.snapshot.in_flight == {OWNER.resource}


def test_correlated_callback_value_error_is_unknown_without_retry():
    store = marked_correlated()
    def ordinary_error(*_):
        raise ValueError("synthetic transport result malformed")
    assert store.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, ordinary_error) == (Result.UNKNOWN, None)
    assert store.with_correlated_dispatch_risk(
        ACTION, 2, ACQUISITION, lambda *_: pytest.fail("unexpected fake invocation"),
    ) == (Result.DENIED, None)
    assert store.read_exact(ACTION).phase is Phase.DISPATCH_RISK


def test_restore_callback_value_error_is_unknown_and_keeps_fence():
    store = restore_marked()
    def ordinary_error(*_):
        raise ValueError("synthetic transport result malformed")
    assert store.with_current_restore_risk(
        ACTION, 6, RESTORE_FINAL_SCOPE, RESTORE_FINAL_HELD, ordinary_error,
    ) == (Result.UNKNOWN, None)
    assert store.with_current_restore_risk(
        ACTION, 6, RESTORE_FINAL_SCOPE, RESTORE_FINAL_HELD, lambda *_: pytest.fail("unexpected fake invocation"),
    ) == (Result.DENIED, None)
    assert store.settle_restore(ACTION, 6, RESTORE_SETTLE_SCOPE, RESTORED)[0] is Result.RESTORE_UNRESOLVED
    assert store.snapshot.in_flight == {OWNER.resource}


def test_wrong_action_does_not_consume_exact_correlated_marker_permit():
    store = marked_correlated()
    wrong = replace(ACTION, fingerprint="wrong")
    assert store.with_correlated_dispatch_risk(
        wrong, 2, ACQUISITION, lambda *_: pytest.fail("unexpected fake invocation"),
    ) == (Result.DENIED, None)
    assert store.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, lambda *_: EVENT)[0] is Result.ADMITTED


def test_reconstructed_stream_cannot_reuse_old_restore_event_id_for_normal_admission():
    settled = restore_admitted()
    assert settled.settle_restore(ACTION, 7, RESTORE_SETTLE_SCOPE, RESTORED)[0] is Result.RELEASED
    action = replace(ACTION, action_id="new-after-release", nonce="new-consent")
    selected = replace(ACQUISITION, now=stamp(15))
    event = replace(RESTORE_EVENT, action=action, marker_revision=10, observed=stamp(15))
    scope = replace(RESTORE_AUTH, scopes=(*RESTORE_AUTH.scopes, selected), admissions=(*RESTORE_AUTH.admissions, event))
    restarted = FakeReservationStore(settled.snapshot, authority=scope)
    gate = replace(ELIGIBLE, selected_action=action, expected_revision=8, now=15, expires_at=16)
    assert restarted.reserve(action, gate)[0] is Result.PREPARED
    assert restarted.mark_correlated_dispatch_risk(action, replace(gate, expected_revision=9), selected)[0] is Result.DISPATCH_RISK
    assert restarted.with_correlated_dispatch_risk(action, 10, selected, lambda *_: event) == (Result.UNKNOWN, None)
    assert restarted.read_exact(action).phase is Phase.DISPATCH_RISK
    assert restarted.read_exact(ACTION).restore.phase is RestorePhase.RELEASED
    assert restarted.snapshot.in_flight == {OWNER.resource}


def test_restore_mark_then_owner_turnover_does_not_invoke_or_drop_fence():
    armed = restore_marked()
    successor = replace(OWNER, fence=replace(OWNER.fence, generation=OWNER.fence.generation + 1))
    recovered = FakeReservationStore(replace(armed.snapshot, current_owners=(successor,)), authority=RESTORE_AUTH)
    assert recovered.with_current_restore_risk(
        ACTION, 6, RESTORE_FINAL_SCOPE, RESTORE_FINAL_HELD, lambda *_: pytest.fail("unexpected fake invocation"),
    ) == (Result.DENIED, None)
    assert recovered.settle_restore(ACTION, 6, RESTORE_SETTLE_SCOPE, RESTORED)[0] is Result.RESTORE_UNRESOLVED
    assert recovered.snapshot.in_flight == {OWNER.resource}


def test_process_interrupt_is_not_swallowed_and_handoff_remains_consumed():
    store = marked_correlated()
    def interrupted(*_):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        store.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, interrupted)
    assert store.with_correlated_dispatch_risk(
        ACTION, 2, ACQUISITION, lambda *_: pytest.fail("unexpected fake invocation"),
    ) == (Result.DENIED, None)


ACT = replace(ACTION, action_id="act-A", nonce=None, act_key=ActClaimKey(OWNER.resource, "act-A"))
ACT_SELECTION = ActSelection(ACT, BINDING, "mock-feature", 14, stamp(9), 2)
ACT_GATE = ActEligibility(ACT_SELECTION, 0, stamp(10))
ACT_AUTH = replace(AUTHORITY, act_selections=(ACT_SELECTION,))
ACT_EVENT = replace(EVENT, action=ACT, admission_id="act-fake-event-A")
ACT_READING = replace(READING, action=ACT, admission_id=ACT_EVENT.admission_id)


def test_act_uses_same_owned_journal_without_borrowing_ask_nonce():
    authority = replace(ACT_AUTH, admissions=(ACT_EVENT,), readings=(ACT_READING,))
    store = FakeReservationStore(BASE, authority=authority)
    assert store.reserve(ACT, ELIGIBLE) == (Result.DENIED, None)
    status, action_row = store.reserve_act(ACT, ACT_GATE)
    assert status is Result.PREPARED and action_row.act_selection == ACT_SELECTION
    assert store.snapshot.act_claims == {ACT.act_key}
    assert store.snapshot.claims == frozenset()
    assert store.reserve_act(ACT, ACT_GATE) == (Result.EXISTING, action_row)
    assert store.mark_correlated_dispatch_risk(ACT, replace(MARK, selected_action=ACT), MARK_SCOPE) == (
        Result.DENIED, None,
    )
    assert store.mark_act_dispatch_risk(ACT, replace(ACT_GATE, expected_revision=1), MARK_SCOPE)[0] is Result.DISPATCH_RISK
    assert not store.with_current_dispatch_risk(ACT, 2, lambda *_: pytest.fail("uncorrelated Act"))
    assert store.with_correlated_dispatch_risk(ACT, 2, ACQUISITION, lambda *_: ACT_EVENT)[0] is Result.ADMITTED
    assert store.record_correlated_outcome(ACT, 3, SETTLE, ACT_READING)[0] is Result.CONFIRMED
    assert store.snapshot.act_claims == {ACT.act_key}
    assert store.snapshot.claims == frozenset() and store.snapshot.in_flight == {OWNER.resource}


@pytest.mark.parametrize("selection,now,paused", [
    (replace(ACT_SELECTION, feature="*"), stamp(10), False),
    (replace(ACT_SELECTION, policy_revision=0), stamp(10), False),
    (ACT_SELECTION, stamp(11), False),
    (ACT_SELECTION, stamp(8), False),
    (ACT_SELECTION, MonotonicStamp("restart", 10), False),
    (ACT_SELECTION, stamp(10), True),
])
def test_act_missing_independent_scope_paused_or_old_clock_retains_no_claim(selection, now, paused):
    store = FakeReservationStore(BASE, authority=ACT_AUTH)
    assert store.reserve_act(ACT, ActEligibility(selection, 0, now, paused)) == (Result.DENIED, None)
    assert store.snapshot is BASE


def test_act_rejects_mixed_nonce_and_retains_claim_on_commit_ack_loss():
    bad = replace(ACT, nonce="borrowed-ask")
    fake = replace(ACT_SELECTION, action=bad)
    store = FakeReservationStore(BASE, authority=replace(ACT_AUTH, act_selections=(fake, ACT_SELECTION)))
    assert store.reserve_act(bad, replace(ACT_GATE, selection=fake)) == (Result.DENIED, None)
    assert store.reserve_act(ACT, ACT_GATE, Fault.BEFORE_COMMIT) == (Result.BEFORE_COMMIT_FAILURE, None)
    assert store.snapshot is BASE
    assert store.reserve_act(ACT, ACT_GATE, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
    recovered = FakeReservationStore(store.snapshot, authority=ACT_AUTH)
    assert recovered.read_exact(ACT).phase is Phase.PREPARED
    assert recovered.reserve_act(ACT, replace(ACT_GATE, now=MonotonicStamp("restart", 10))) == (Result.DENIED, None)
    assert recovered.snapshot.act_claims == {ACT.act_key}
    assert not recovered.snapshot.claims
    for damaged in (replace(store.snapshot, act_claims=frozenset()), replace(store.snapshot, retention_complete=False)):
        faulty = FakeReservationStore(damaged, authority=ACT_AUTH)
        assert faulty.read_exact(ACT) is None
        assert faulty.reserve_act(ACT, ACT_GATE) == (Result.DENIED, None)


def test_act_exact_intent_conflict_and_other_resource_can_proceed_separately():
    changed = replace(ACT, fingerprint="changed")
    changed_selection = replace(ACT_SELECTION, action=changed)
    other_owner = replace(OWNER, resource=replace(OWNER.resource, component_id="different-actuator"))
    other_binding = replace(BINDING, resource=other_owner.resource)
    other = replace(ACT, action_id="act-B", owner=other_owner, act_key=ActClaimKey(other_owner.resource, "act-B"))
    other_selection = replace(ACT_SELECTION, action=other, binding=other_binding)
    authority = replace(ACT_AUTH, act_selections=(ACT_SELECTION, changed_selection, other_selection))
    store = FakeReservationStore(replace(BASE, current_owners=(OWNER, other_owner)), authority=authority)
    assert store.reserve_act(ACT, ACT_GATE)[0] is Result.PREPARED
    assert store.reserve_act(changed, replace(ACT_GATE, selection=changed_selection, expected_revision=1)) == (
        Result.ACTION_CONFLICT, None,
    )
    assert store.reserve_act(other, replace(ACT_GATE, selection=other_selection, expected_revision=1))[0] is Result.PREPARED
    assert store.snapshot.in_flight == {OWNER.resource, other_owner.resource}
    assert store.snapshot.act_claims == {ACT.act_key, other.act_key} and not store.snapshot.claims


def test_act_marker_stays_fenced_after_permission_change_or_ack_loss():
    alternate_binding = replace(BINDING, source_revision=8)
    alt = replace(ACT_SELECTION, binding=alternate_binding)
    alt_scope = replace(MARK_SCOPE, binding=alternate_binding)
    authority = replace(ACT_AUTH, act_selections=(ACT_SELECTION, alt), scopes=(*ACT_AUTH.scopes, alt_scope))
    store = FakeReservationStore(BASE, authority=authority)
    assert store.reserve_act(ACT, ACT_GATE)[0] is Result.PREPARED
    gate = replace(ACT_GATE, expected_revision=1)
    assert store.mark_act_dispatch_risk(ACT, replace(gate, paused=True), MARK_SCOPE) == (Result.DENIED, None)
    assert store.mark_act_dispatch_risk(ACT, gate, alt_scope) == (Result.DENIED, None)
    assert store.mark_act_dispatch_risk(ACT, replace(gate, selection=alt), alt_scope) == (Result.DENIED, None)
    assert store.mark_act_dispatch_risk(ACT, gate, MARK_SCOPE, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
    assert store.read_exact(ACT).phase is Phase.DISPATCH_RISK
    recovered = FakeReservationStore(store.snapshot, authority=authority)
    assert recovered.with_correlated_dispatch_risk(
        ACT, 2, ACQUISITION, lambda *_: pytest.fail("unexpected fake invocation"),
    ) == (Result.DENIED, None)
    assert recovered.snapshot.act_claims == {ACT.act_key}
