"""Failure injection for the same in-memory admission journal. No adapters."""
from dataclasses import replace

import pytest

from tests.native_mock_journal import FakeReservationStore, Fault, Phase, Readback, Result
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
