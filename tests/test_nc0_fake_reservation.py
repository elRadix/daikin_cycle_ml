"""NC0 PREPARED reservation specification, using only an in-memory test fake.

The single locked snapshot replacement stands in for atomic persistence. It
provides no evidence of real durability, crash recovery, principal permissions,
alias resolution, or equipment safety. This fixture implements no dispatch.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    Fence,
    Quantity,
    ResourceKey,
    Unit,
)
from tests.native_mock_journal import (
    Action,
    FakeReservationStore,
    Fault,
    FixtureEligibility,
    Owner,
    Reservation,
    Result,
    Snapshot,
)

OWNER = Owner(ResourceKey("fixture-installation", "fixture-tank", "tank"), "scope-A", Fence("epoch-A", 3, 5))
ACTION = Action("action-A", "consent-nonce-A", "fingerprint-A", OWNER, Quantity(40, Unit.CELSIUS),
                Quantity(45, Unit.CELSIUS))
BASE = Snapshot(current_owners=(OWNER,), capacity=3)
ELIGIBLE = FixtureEligibility(ACTION, OWNER, expected_revision=0, now=10, expires_at=11)
ROW = Reservation(ACTION, ACTION.original, ELIGIBLE.now, ELIGIBLE.expires_at)


def _assert_committed(store):
    assert store.snapshot == Snapshot(
        revision=1, current_owners=(OWNER,), rows=(ROW,), claims=frozenset({ACTION.nonce}),
        in_flight=frozenset({OWNER.resource}), capacity=3,
    )


def test_nc0_reservation_commits_original_restore_claim_and_in_flight_together():
    store = FakeReservationStore(BASE)
    assert store.reserve(ACTION, ELIGIBLE) == (Result.PREPARED, ROW)
    _assert_committed(store)
    assert store.reserve(ACTION, ELIGIBLE) == (Result.EXISTING, ROW)
    _assert_committed(store)


def test_nc0_failure_before_commit_does_not_consume_or_save_a_partial_row():
    store = FakeReservationStore(BASE)
    assert store.reserve(ACTION, ELIGIBLE, Fault.BEFORE_COMMIT) == (Result.BEFORE_COMMIT_FAILURE, None)
    assert store.snapshot is BASE
    assert store.read_exact(ACTION) is None


def test_nc0_lost_ack_recovers_by_exact_read_without_retry_or_reopening_claim():
    store = FakeReservationStore(BASE)
    assert store.reserve(ACTION, ELIGIBLE, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
    recovered = FakeReservationStore(store.snapshot)
    assert recovered.read_exact(ACTION) == ROW
    assert recovered.read_exact(replace(ACTION, fingerprint="changed")) is None
    other = replace(ACTION, action_id="different-action")
    gate = replace(ELIGIBLE, selected_action=other, expected_revision=1)
    assert recovered.reserve(other, gate) == (Result.CLAIMED, None)
    _assert_committed(recovered)


@pytest.mark.parametrize("change", [
    {"fingerprint": "fingerprint-B"},
    {"wanted": Quantity(46, Unit.CELSIUS)},
    {"owner": replace(OWNER, principal_scope="scope-B")},
    {"nonce": "nonce-B"},
])
def test_nc0_same_action_id_with_changed_payload_scope_fingerprint_or_nonce_conflicts(change):
    store = FakeReservationStore(BASE)
    store.reserve(ACTION, ELIGIBLE)
    altered = replace(ACTION, **change)
    gate = replace(ELIGIBLE, selected_action=altered, current_owner=altered.owner, expected_revision=1)
    if altered.owner != OWNER:
        store = FakeReservationStore(replace(store.snapshot, current_owners=(altered.owner,)))
    assert store.reserve(altered, gate) == (Result.ACTION_CONFLICT, None)
    assert store.snapshot.rows == (ROW,)
    assert store.snapshot.claims == {ACTION.nonce}
    assert store.snapshot.revision == 1


@pytest.mark.parametrize("gate", [
    replace(ELIGIBLE, selected_action=None),
    replace(ELIGIBLE, current_owner=replace(OWNER, principal_scope="scope-B")),
    replace(ELIGIBLE, current_owner=replace(OWNER, fence=replace(OWNER.fence, generation=4))),
    replace(ELIGIBLE, current_owner=replace(OWNER, fence=replace(OWNER.fence, epoch="epoch-B"))),
    replace(ELIGIBLE, current_owner=replace(OWNER, fence=replace(OWNER.fence, owner_revision=6))),
    replace(ELIGIBLE, current_owner=replace(OWNER, resource=replace(OWNER.resource, component_id="alias"))),
    replace(ELIGIBLE, now=11),
    replace(ELIGIBLE, now=-1),
    replace(ELIGIBLE, expected_revision=1),
])
def test_nc0_ineligible_stale_wrong_owner_alias_or_expired_reserve_nothing(gate):
    store = FakeReservationStore(BASE)
    assert store.reserve(ACTION, gate) == (Result.DENIED, None)
    assert store.snapshot is BASE


@pytest.mark.parametrize("snapshot", [
    replace(BASE, lineage_known=False), replace(BASE, retention_complete=False),
    replace(BASE, capacity=0), replace(BASE, in_flight=frozenset({OWNER.resource})),
])
def test_nc0_unsafe_snapshot_capacity_or_existing_in_flight_owner_never_mutates(snapshot):
    store = FakeReservationStore(snapshot)
    assert store.reserve(ACTION, ELIGIBLE) == (Result.DENIED, None)
    assert store.snapshot is snapshot


@pytest.mark.parametrize("change", [{"lineage_known": False}, {"retention_complete": False}])
def test_nc0_unknown_recovery_lineage_is_not_treated_as_an_empty_new_store(change):
    store = FakeReservationStore(BASE)
    store.reserve(ACTION, ELIGIBLE)
    recovered = FakeReservationStore(replace(store.snapshot, **change))
    assert recovered.read_exact(ACTION) is None
    assert recovered.reserve(ACTION, ELIGIBLE) == (Result.DENIED, None)
    assert recovered.snapshot.claims == {ACTION.nonce}


def test_nc0_two_concurrent_same_actions_make_one_synthetic_reservation():
    store = FakeReservationStore(BASE)
    barrier = Barrier(2, timeout=5)

    def compete():
        barrier.wait()
        return store.reserve(ACTION, ELIGIBLE)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(compete) for _ in range(2)]
        answers = {future.result(timeout=5) for future in results}
    assert answers == {(Result.PREPARED, ROW), (Result.EXISTING, ROW)}
    _assert_committed(store)


def test_nc0_two_concurrent_actions_sharing_nonce_make_one_reservation():
    store = FakeReservationStore(BASE)
    barrier = Barrier(2, timeout=5)
    alternate = replace(ACTION, action_id="action-B", fingerprint="fingerprint-B")

    def compete(action):
        barrier.wait()
        return store.reserve(action, replace(ELIGIBLE, selected_action=action))

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(compete, action) for action in (ACTION, alternate)]
        answers = [future.result(timeout=5) for future in futures]
    assert {status for status, _ in answers} == {Result.PREPARED, Result.CLAIMED}
    snapshot = store.snapshot
    assert (snapshot.revision, len(snapshot.rows), snapshot.claims, snapshot.in_flight) == (
        1, 1, {ACTION.nonce}, {OWNER.resource},
    )
    assert all(row is None or row is snapshot.rows[0] for _, row in answers)


def test_nc0_fresh_ledger_revision_does_not_override_existing_resource_claim():
    store = FakeReservationStore(BASE)
    store.reserve(ACTION, ELIGIBLE)
    alternate = replace(ACTION, action_id="action-B", nonce="consent-nonce-B", fingerprint="fingerprint-B")
    gate = replace(ELIGIBLE, selected_action=alternate, expected_revision=1)
    assert store.reserve(alternate, gate) == (Result.DENIED, None)
    _assert_committed(store)



def test_nc0_authoritative_owner_turnover_rejects_old_self_consistent_gate_at_current_ledger_revision():
    successor = replace(OWNER, fence=replace(OWNER.fence, generation=4, owner_revision=6))
    snapshot = replace(BASE, revision=4, current_owners=(successor,))
    store = FakeReservationStore(snapshot)
    stale = replace(ELIGIBLE, expected_revision=4)
    assert store.reserve(ACTION, stale) == (Result.DENIED, None)
    assert store.snapshot is snapshot

    new = replace(ACTION, action_id="new-action", nonce="new-consent", owner=successor)
    successor_gate = replace(stale, selected_action=new, current_owner=successor)
    assert store.reserve(new, successor_gate) == (Result.PREPARED, Reservation(new, new.original, successor_gate.now, successor_gate.expires_at))
    assert store.snapshot.revision == 5
    assert store.snapshot.current_owners == (successor,)


@pytest.mark.parametrize("revision", [0, 4])
def test_nc0_caller_selected_owner_cannot_seize_authoritative_resource(revision):
    impostor = replace(OWNER, principal_scope="other-scope", fence=replace(OWNER.fence, owner_revision=6))
    altered = replace(ACTION, owner=impostor)
    snapshot = replace(BASE, revision=revision)
    gate = replace(ELIGIBLE, selected_action=altered, current_owner=impostor, expected_revision=revision)
    store = FakeReservationStore(snapshot)
    assert store.reserve(altered, gate) == (Result.DENIED, None)
    assert store.snapshot is snapshot


@pytest.mark.parametrize("owners", [(), (OWNER, OWNER),
                                    (OWNER, replace(OWNER, principal_scope="other-scope"))])
def test_nc0_missing_or_ambiguous_authoritative_owner_is_denied(owners):
    snapshot = replace(BASE, current_owners=owners)
    store = FakeReservationStore(snapshot)
    assert store.reserve(ACTION, ELIGIBLE) == (Result.DENIED, None)
    assert store.snapshot is snapshot
