"""Pure PREPARED, MARK and ADMITTED transitions shared by the NC0 test fixtures."""

from __future__ import annotations

from dataclasses import dataclass, replace

from custom_components.daikin_cycle_ml.engine.native_control_contracts import binding_matches, sample_fresh
from tests.native_mock_journal import (
    Action, ActSelection, AdmittedEvent, FakeReservationStore, FixtureEligibility, Phase, Reservation, Result, SelectedMockScope, Snapshot,
)


@dataclass(frozen=True, slots=True)
class PlannedSnapshotTransition:
    """Exact immutable before/after pair; planning does not reserve anything."""

    before: Snapshot
    after: Snapshot
    row: Reservation


def plan_prepared(
    state: Snapshot, action: Action, gate: FixtureEligibility, act: ActSelection | None,
) -> PlannedSnapshotTransition | tuple[Result, Reservation | None]:
    """Apply the existing reservation guards without persistence or permits.

    The caller first validates the Ask or Act authority using the existing
    admission rules. There is deliberately no dispatch or later phase here.
    """
    owners = tuple(owner for owner in state.current_owners if owner.resource == action.owner.resource)
    if (not FakeReservationStore._lineage_valid(state)
            or owners != (action.owner,) or gate.current_owner != action.owner
            or gate.selected_action != action
            or type(gate.now) is not int or type(gate.expires_at) is not int
            or not 0 <= gate.now < gate.expires_at):
        return Result.DENIED, None

    for existing in state.rows:
        if existing.restore is not None and existing.restore.request.restore_action_id == action.action_id:
            return Result.ACTION_CONFLICT, None
        if existing.action.action_id == action.action_id:
            if existing.action == action and existing.act_selection == act:
                return Result.EXISTING, existing
            return Result.ACTION_CONFLICT, None
    if action.nonce in state.claims or action.act_key in state.act_claims:
        return Result.CLAIMED, None
    if (gate.expected_revision != state.revision
            or action.owner.resource in state.in_flight or len(state.rows) >= state.capacity):
        return Result.DENIED, None

    prepared = Reservation(action, action.original, gate.now, gate.expires_at, act_selection=act)
    pending = replace(
        state,
        revision=state.revision + 1,
        rows=(*state.rows, prepared),
        claims=state.claims | ({action.nonce} if action.nonce is not None else set()),
        act_claims=state.act_claims | ({action.act_key} if action.act_key is not None else set()),
        in_flight=state.in_flight | {action.owner.resource},
    )
    return PlannedSnapshotTransition(state, pending, prepared)


def plan_mark(
    state: Snapshot, action: Action, gate: FixtureEligibility,
    selected: SelectedMockScope | None, act: ActSelection | None,
) -> PlannedSnapshotTransition | tuple[Result, Reservation | None]:
    """Pin the exact MARK row without persisting it or granting a permit."""
    if (not FakeReservationStore._lineage_valid(state) or not FakeReservationStore._current_owner(state, action)
            or gate.current_owner != action.owner or gate.selected_action != action
            or type(gate.now) is not int or type(gate.expires_at) is not int
            or not 0 <= gate.now < gate.expires_at):
        return Result.DENIED, None
    previous = next((row for row in state.rows if row.action == action), None)
    if previous is None or previous.act_selection != act:
        return Result.DENIED, None
    if previous.phase is not Phase.PREPARED:
        return Result.EXISTING, previous
    if (gate.expected_revision != state.revision or gate.expires_at != previous.expires_at
            or not previous.reserved_at <= gate.now < previous.expires_at):
        return Result.DENIED, None

    row = replace(previous, phase=Phase.DISPATCH_RISK, marked_at=gate.now, marker_revision=state.revision + 1,
                  marker_scope=selected)
    pending = replace(
        state, revision=state.revision + 1,
        rows=tuple(row if known is previous else known for known in state.rows),
    )
    return PlannedSnapshotTransition(state, pending, row)


def plan_admission(
    state: Snapshot, previous: Reservation, selected: SelectedMockScope, event: AdmittedEvent,
) -> PlannedSnapshotTransition | None:
    """Check exact event lineage after the caller corroborates its independent source."""
    if (
        previous.phase is not Phase.DISPATCH_RISK or previous.marker_revision != state.revision
        or not any(known is previous for known in state.rows)
        or not FakeReservationStore._lineage_valid(state)
        or not FakeReservationStore._current_owner(state, previous.action)
        or not binding_matches(selected.binding, event.binding)
        or event.marker_revision != state.revision or not sample_fresh(event.observed, 0, selected.now)
        or event.admission_id in FakeReservationStore._admission_ids(state)
    ):
        return None
    row = replace(previous, phase=Phase.ADMITTED, admission=event, admission_limits=selected.limits)
    if not FakeReservationStore._admission_valid(row):
        return None
    pending = replace(
        state, revision=state.revision + 1,
        rows=tuple(row if known is previous else known for known in state.rows),
    )
    return PlannedSnapshotTransition(state, pending, row)
