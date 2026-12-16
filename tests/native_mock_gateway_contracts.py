"""Join pure contracts to the existing journal, never a second journal."""

from dataclasses import dataclass

from custom_components.daikin_cycle_ml.engine.native_control_boundary import (
    AdmissionBoundary,
    BoundaryDisposition,
    BoundaryMarker,
    SelectedBoundaryContext,
    boundary_context_matches,
)
from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    JOURNAL_SCHEMA_VERSION,
    CommitDisposition,
    CommitResult,
    JournalCompare,
    JournalMarker,
    JournalSnapshot,
    commit_status,
    journal_compare_matches,
)

from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    BindingSnapshot,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    MonotonicStamp,
)
from tests.native_mock_journal import Reservation, Result, Snapshot


@dataclass(frozen=True)
class MockContractProjection:
    """One fixture-selected lineage; exact lock and claims remain journal-owned."""

    expected_lineage: str
    store_lineage: str

    def snapshot(self, state: Snapshot, row: Reservation, binding: BindingSnapshot) -> JournalSnapshot:
        """Project the authoritative supplied state; never call back into the store."""
        scope = row.marker_scope
        marker = (
            JournalMarker(row.marker_revision, MonotonicStamp(row.action.owner.fence.epoch, row.marked_at))
            if row.marker_revision is not None and row.marked_at is not None else None
        )
        return JournalSnapshot(
            JOURNAL_SCHEMA_VERSION, self.store_lineage, state.revision, binding if scope is None else scope.binding,
            row.action.action_id, marker,
        )

    def select_marker(
        self, expected_revision: int, row: Reservation, binding: BindingSnapshot, stamp: MonotonicStamp,
    ) -> JournalCompare:
        chosen = JournalSnapshot(
            JOURNAL_SCHEMA_VERSION, self.expected_lineage, expected_revision, binding, row.action.action_id,
        )
        revision = expected_revision + 1
        marked = JournalSnapshot(
            JOURNAL_SCHEMA_VERSION, self.expected_lineage, revision, binding, row.action.action_id,
            JournalMarker(revision, stamp),
        )
        return JournalCompare(chosen, marked)


def fresh_marker_receipt(
    intent: JournalCompare, result: Result, committed: JournalSnapshot,
) -> CommitDisposition:
    """Only direct success may carry exact commit evidence; reads never do."""
    if result is Result.DISPATCH_RISK:
        return commit_status(intent, CommitResult(CommitDisposition.ACKED, committed))
    return commit_status(intent, CommitResult(CommitDisposition.UNKNOWN))


def exact_final_boundary(
    intent: JournalCompare, locked: JournalSnapshot, row: Reservation, selected_policy: int,
    latest_policy: int, now: MonotonicStamp,
) -> bool:
    """Bind the final check to both newly ACKed and actual locked marker projections."""
    if not journal_compare_matches(intent, intent.before) or intent.after != locked:
        return False

    chosen_marker, actual_marker = intent.after.marker, locked.marker
    if chosen_marker is None or actual_marker is None:
        return False
    action = row.action
    selected_at = MonotonicStamp(action.owner.fence.epoch, row.reserved_at)
    ttl = row.expires_at - row.reserved_at
    return boundary_context_matches(
        SelectedBoundaryContext(
            AdmissionBoundary.FINAL, intent.after.action_id, action.fingerprint, intent.after.binding,
            selected_policy, intent.after.revision, selected_at, ttl,
            BoundaryMarker(intent.after.action_id, action.fingerprint, intent.after.binding,
                           chosen_marker.revision, chosen_marker.stamped),
        ),
        SelectedBoundaryContext(
            AdmissionBoundary.FINAL, locked.action_id, action.fingerprint, locked.binding,
            latest_policy, locked.revision, selected_at, ttl,
            BoundaryMarker(locked.action_id, action.fingerprint, locked.binding,
                           actual_marker.revision, actual_marker.stamped),
        ),
        now,
    ) is BoundaryDisposition.EXACT_CONTEXT_MATCH
