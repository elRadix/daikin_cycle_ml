"""NC0 in-memory journal fixture. No Home Assistant, production storage, or dispatch."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum, auto
from threading import Lock

from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    Fence,
    Quantity,
    ResourceKey,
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



class Phase(Enum):
    PREPARED = auto()
    DISPATCH_RISK = auto()
    UNRESOLVED = auto()


@dataclass(frozen=True)
class Readback:
    """Independently selected fake evidence; adapter ACK is not evidence."""
    owner: Owner
    observed: Quantity
    observed_at: int
    independently_observed: bool


@dataclass(frozen=True)
class Reservation:
    """A PREPARED row; release obligation is to restore the typed original."""

    action: Action
    restore_original: Quantity
    reserved_at: int
    expires_at: int
    phase: Phase = Phase.PREPARED
    marked_at: int | None = None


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
    DISPATCH_RISK = auto()
    UNRESOLVED = auto()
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
        self._handoff_permits: dict[str, int] = {}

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
            if (not self._lineage_valid(state)
                    or owners != (action.owner,) or gate.current_owner != action.owner
                    or gate.selected_action != action
                    or type(gate.now) is not int or type(gate.expires_at) is not int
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

            prepared = Reservation(action, action.original, gate.now, gate.expires_at)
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

    @staticmethod
    def _lineage_valid(state: Snapshot) -> bool:
        if not state.lineage_known or not state.retention_complete or len(state.rows) > state.capacity:
            return False
        # The mock deliberately does not evict terminal or unresolved
        # records. Capacity pressure denies new admission rather than losing
        # an idempotency tombstone, claim or restore obligation.
        keys = {row.action.action_id for row in state.rows}
        nonces = {row.action.nonce for row in state.rows}
        resources = {row.action.owner.resource for row in state.rows}
        return (
            len(keys) == len(nonces) == len(resources) == len(state.rows)
            and nonces == state.claims and resources == state.in_flight
            and all(row.restore_original == row.action.original
                    and type(row.reserved_at) is int and type(row.expires_at) is int
                    and 0 <= row.reserved_at < row.expires_at
                    and isinstance(row.phase, Phase)
                    and (row.marked_at is None if row.phase is Phase.PREPARED
                         else type(row.marked_at) is int and row.reserved_at <= row.marked_at < row.expires_at)
                    for row in state.rows)
        )

    @staticmethod
    def _current_owner(state: Snapshot, action: Action) -> bool:
        return tuple(owner for owner in state.current_owners
                     if owner.resource == action.owner.resource) == (action.owner,)

    def _commit_row(
        self, state: Snapshot, previous: Reservation, row: Reservation, result: Result, fault: Fault,
    ) -> tuple[Result, Reservation | None]:
        if fault is Fault.BEFORE_COMMIT:
            return Result.BEFORE_COMMIT_FAILURE, None
        self._snapshot = replace(
            state, revision=state.revision + 1,
            rows=tuple(row if known is previous else known for known in state.rows),
        )
        return (Result.UNKNOWN, None) if fault is Fault.LOSE_ACK else (result, row)

    def mark_dispatch_risk(
        self, action: Action, gate: FixtureEligibility, fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        """Simulate durability before any fake I/O; no I/O method is provided."""
        with self._lock:
            state = self._snapshot
            if (not self._lineage_valid(state) or not self._current_owner(state, action)
                    or gate.current_owner != action.owner or gate.selected_action != action
                    or type(gate.now) is not int or type(gate.expires_at) is not int
                    or not 0 <= gate.now < gate.expires_at):
                return Result.DENIED, None
            previous = next((row for row in state.rows if row.action == action), None)
            if previous is None:
                return Result.DENIED, None
            if previous.phase is not Phase.PREPARED:
                return Result.EXISTING, previous
            if (gate.expected_revision != state.revision or gate.expires_at != previous.expires_at
                    or not previous.reserved_at <= gate.now < previous.expires_at):
                return Result.DENIED, None
            row = replace(previous, phase=Phase.DISPATCH_RISK, marked_at=gate.now)
            result = self._commit_row(state, previous, row, Result.DISPATCH_RISK, fault)
            if result[0] is Result.DISPATCH_RISK:
                self._handoff_permits[action.action_id] = self._snapshot.revision
            return result

    def with_current_dispatch_risk(
        self, action: Action, expected_revision: int, callback: Callable[[Snapshot, Reservation], bool],
    ) -> bool:
        """Consume this live fake acknowledgement exactly once under the same lock.

        Callback must be synchronous, non-reentrant and fake-only; it owns the
        final independent authority/policy/stopping checks. A decline or error
        does not reopen the consumed permit. Reload has no volatile permits.
        """
        with self._lock:
            state = self._snapshot
            permit = self._handoff_permits.get(action.action_id)
            if (permit is None or permit != expected_revision or state.revision != permit
                    or not self._lineage_valid(state) or not self._current_owner(state, action)):
                return False
            row = next((known for known in state.rows if known.action == action), None)
            if row is None or row.phase is not Phase.DISPATCH_RISK:
                return False
            del self._handoff_permits[action.action_id]
            return callback(state, row) is True

    def record_outcome(
        self, action: Action, expected_revision: int, proof: Readback | None,
        fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        """Withhold confirmation until durable action-correlated admission exists.

        A typed-looking readback is not tied to an actual admitted event
        or trusted bounded clock in this tranche, even after a fake handoff.
        Keep the proof parameter so callers can exercise the fail-closed seam.
        """
        del proof
        with self._lock:
            state = self._snapshot
            if not self._lineage_valid(state):
                return Result.DENIED, None
            previous = next((row for row in state.rows if row.action == action), None)
            if previous is None or previous.phase is Phase.PREPARED:
                return Result.DENIED, None
            if previous.phase is not Phase.DISPATCH_RISK:
                return Result.EXISTING, previous
            if expected_revision != state.revision:
                return Result.DENIED, None
            committed = self._commit_row(
                state, previous, replace(previous, phase=Phase.UNRESOLVED), Result.UNRESOLVED, fault,
            )
            if committed[0] is not Result.BEFORE_COMMIT_FAILURE:
                self._handoff_permits.pop(action.action_id, None)
            return committed

    def read_exact(self, action: Action) -> Reservation | None:
        """Reread known durable lineage only, never treat a row as a send permit."""
        state = self.snapshot
        if not self._lineage_valid(state):
            return None
        return next((row for row in state.rows if row.action == action), None)
