"""NC0 PREPARED reservation specification, using only an in-memory test fake.

The single locked snapshot replacement stands in for atomic persistence. It
provides no evidence of real durability, crash recovery, principal permissions,
alias resolution, or equipment safety. This fixture implements no dispatch.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from enum import Enum, auto
from threading import Barrier, Lock

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    Fence,
    Quantity,
    ResourceKey,
    Unit,
)


@dataclass(frozen=True)
class Owner:
    resource: ResourceKey
    principal_scope: str
    fence: Fence


@dataclass(frozen=True)
class Action:
    action_id: str
    nonce: str
    fingerprint: str
    owner: Owner
    original: Quantity
    wanted: Quantity


@dataclass(frozen=True)
class Reservation:
    """A PREPARED row; release obligation is to restore the typed original."""

    action: Action
    restore_original: Quantity


@dataclass(frozen=True)
class Snapshot:
    revision: int = 0
    current_owners: tuple[Owner, ...] = ()
    rows: tuple[Reservation, ...] = ()
    claims: frozenset[str] = frozenset()
    in_flight: frozenset[ResourceKey] = frozenset()
    lineage_known: bool = True
    retention_complete: bool = True
    capacity: int = 1


@dataclass(frozen=True)
class FixtureEligibility:
    """Independent sample input, not a pure-preflight match or permission proof."""

    selected_action: Action | None
    current_owner: Owner
    expected_revision: int
    now: int
    expires_at: int


class Fault(Enum):
    NONE = auto()
    BEFORE_COMMIT = auto()
    LOSE_ACK = auto()


class Result(Enum):
    PREPARED = auto()
    EXISTING = auto()
    ACTION_CONFLICT = auto()
    CLAIMED = auto()
    DENIED = auto()
    BEFORE_COMMIT_FAILURE = auto()
    UNKNOWN = auto()


class FakeReservationStore:
    """Test-side model only: all rows and indices share one immutable snapshot."""

    def __init__(self, snapshot: Snapshot):
        self._snapshot = snapshot
        self._lock = Lock()

    @property
    def snapshot(self) -> Snapshot:
        with self._lock:
            return self._snapshot

    def reserve(
        self, action: Action, gate: FixtureEligibility, fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        with self._lock:
            state = self._snapshot
            owners = tuple(owner for owner in state.current_owners if owner.resource == action.owner.resource)
            if (not state.lineage_known or not state.retention_complete
                    or owners != (action.owner,) or gate.current_owner != action.owner
                    or gate.selected_action != action
                    or not 0 <= gate.now < gate.expires_at):
                return Result.DENIED, None

            for existing in state.rows:
                if existing.action.action_id == action.action_id:
                    if existing.action == action:
                        return Result.EXISTING, existing
                    return Result.ACTION_CONFLICT, None
            if action.nonce in state.claims:
                return Result.CLAIMED, None
            if (gate.expected_revision != state.revision
                    or action.owner.resource in state.in_flight or len(state.rows) >= state.capacity):
                return Result.DENIED, None

            prepared = Reservation(action, action.original)
            pending = replace(
                state,
                revision=state.revision + 1,
                rows=(*state.rows, prepared),
                claims=state.claims | {action.nonce},
                in_flight=state.in_flight | {action.owner.resource},
            )
            if fault is Fault.BEFORE_COMMIT:
                return Result.BEFORE_COMMIT_FAILURE, None
            self._snapshot = pending
            if fault is Fault.LOSE_ACK:
                return Result.UNKNOWN, None
            return Result.PREPARED, prepared

    def read_exact(self, action: Action) -> Reservation | None:
        """Reconcile using the authoritative snapshot, not by issuing a retry."""

        state = self.snapshot
        if not state.lineage_known or not state.retention_complete:
            return None
        return next((row for row in state.rows if row.action == action), None)


OWNER = Owner(ResourceKey("fixture-installation", "fixture-tank", "tank"), "scope-A", Fence("epoch-A", 3, 5))
ACTION = Action("action-A", "consent-nonce-A", "fingerprint-A", OWNER, Quantity(40, Unit.CELSIUS),
                Quantity(45, Unit.CELSIUS))
BASE = Snapshot(current_owners=(OWNER,), capacity=3)
ELIGIBLE = FixtureEligibility(ACTION, OWNER, expected_revision=0, now=10, expires_at=11)
ROW = Reservation(ACTION, ACTION.original)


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
    assert store.reserve(new, successor_gate) == (Result.PREPARED, Reservation(new, new.original))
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
