"""Pure PREPARED, MARK, ADMITTED and CONFIRMED transitions shared by the NC0 test fixtures."""

from __future__ import annotations

from dataclasses import dataclass, replace

from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    MonotonicStamp,
    binding_matches,
    sample_fresh,
    valid_quantity,
)
from tests.native_mock_journal import (
    MAX_MOCK_EVENT_SEQ,
    MAX_MOCK_EVIDENCE_AGE_S,
    ActEligibility,
    Action,
    ActSelection,
    AdmittedEvent,
    ApplyOnceEligibility,
    ApplyOnceSelection,
    CorrelatedMockReadback,
    FakeReservationStore,
    FixtureEligibility,
    Phase,
    Reservation,
    RestorePhase,
    RestorePrepared,
    RestoreRequest,
    Result,
    SelectedMockScope,
    SelectedRestore,
    Snapshot,
)


@dataclass(frozen=True, slots=True)
class PlannedSnapshotTransition:
    """Exact immutable before/after pair; planning does not reserve anything."""

    before: Snapshot
    after: Snapshot
    row: Reservation


def plan_prepared(
    state: Snapshot, action: Action, gate: FixtureEligibility, act: ActSelection | None,
    *, apply_once: ApplyOnceSelection | None = None,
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
            or (action.apply_once_key is None) != (apply_once is None)
            or (apply_once is not None and (act is not None or not FakeReservationStore._apply_once_selection_valid(action, apply_once)
                or gate.expires_at != apply_once.expires_at or gate.now < apply_once.approved_at.seconds))
            or not 0 <= gate.now < gate.expires_at):
        return Result.DENIED, None

    for existing in state.rows:
        if existing.restore is not None and existing.restore.request.restore_action_id == action.action_id:
            return Result.ACTION_CONFLICT, None
        if existing.action.action_id == action.action_id:
            if (existing.action == action and existing.act_selection == act
                    and existing.apply_once_selection == apply_once):
                return Result.EXISTING, existing
            return Result.ACTION_CONFLICT, None
    if (action.nonce in state.claims or action.act_key in state.act_claims
            or action.apply_once_key in state.apply_once_claims):
        return Result.CLAIMED, None
    if (gate.expected_revision != state.revision
            or action.owner.resource in state.in_flight or len(state.rows) >= state.capacity):
        return Result.DENIED, None

    prepared = Reservation(action, action.original, gate.now, gate.expires_at, act_selection=act,
                           apply_once_selection=apply_once)
    pending = replace(
        state,
        revision=state.revision + 1,
        rows=(*state.rows, prepared),
        claims=state.claims | ({action.nonce} if action.nonce is not None else set()),
        act_claims=state.act_claims | ({action.act_key} if action.act_key is not None else set()),
        apply_once_claims=state.apply_once_claims | (
            {action.apply_once_key} if action.apply_once_key is not None else set()
        ),
        in_flight=state.in_flight | {action.owner.resource},
    )
    return PlannedSnapshotTransition(state, pending, prepared)


def plan_mark(
    state: Snapshot, action: Action, gate: FixtureEligibility,
    selected: SelectedMockScope | None, act: ActSelection | None,
    *, apply_once: ApplyOnceSelection | None = None,
) -> PlannedSnapshotTransition | tuple[Result, Reservation | None]:
    """Pin the exact MARK row without persisting it or granting a permit."""
    if ((action.apply_once_key is None) != (apply_once is None)
            or not FakeReservationStore._lineage_valid(state) or not FakeReservationStore._current_owner(state, action)
            or gate.current_owner != action.owner or gate.selected_action != action
            or type(gate.now) is not int or type(gate.expires_at) is not int
            or not 0 <= gate.now < gate.expires_at):
        return Result.DENIED, None
    previous = next((row for row in state.rows if row.action == action), None)
    if previous is None or previous.act_selection != act or previous.apply_once_selection != apply_once:
        return Result.DENIED, None
    if apply_once is not None and (
        act is not None or not FakeReservationStore._apply_once_selection_valid(action, apply_once)
        or type(selected) is not SelectedMockScope or not FakeReservationStore._scope_valid(action, selected)
        or selected.binding != apply_once.binding or selected.limits != apply_once.limits
        or selected.now.seconds != gate.now or gate.expires_at != apply_once.expires_at
    ):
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
    *, apply_once: ApplyOnceSelection | None = None,
) -> PlannedSnapshotTransition | None:
    """Check exact event lineage after the caller corroborates its independent source."""
    if (
        previous.phase is not Phase.DISPATCH_RISK or previous.apply_once_selection != apply_once
        or (apply_once is not None and (
            selected.binding != apply_once.binding or selected.limits != apply_once.limits
            or previous.action.apply_once_key not in state.apply_once_claims
        ))
        or previous.marker_revision != state.revision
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


def correlated_reading_matches(
    row: Reservation, selected: SelectedMockScope, reading: CorrelatedMockReadback | None,
) -> bool:
    """Check exact causal linkage and chronology, not independent source authority."""
    event = row.admission
    return (
        event is not None and type(reading) is CorrelatedMockReadback and reading.independently_observed is True
        and FakeReservationStore._scope_valid(row.action, selected)
        and row.admission_limits == selected.limits
        and reading.action == row.action and binding_matches(selected.binding, event.binding)
        and binding_matches(selected.binding, reading.binding)
        and reading.admission_id == event.admission_id and type(reading.admitted_sequence) is int
        and reading.admitted_sequence == event.sequence and type(reading.sequence) is int
        and event.sequence < reading.sequence <= MAX_MOCK_EVENT_SEQ
        and selected.now.epoch == row.action.owner.fence.epoch
        and sample_fresh(event.observed, MAX_MOCK_EVIDENCE_AGE_S, selected.now)
        and sample_fresh(reading.observed, MAX_MOCK_EVIDENCE_AGE_S, selected.now)
        and reading.observed.seconds > event.observed.seconds
        and valid_quantity(selected.binding.endpoint.role, reading.value, selected.limits)
        and reading.value == row.action.wanted
    )


def plan_confirmed(
    state: Snapshot, previous: Reservation, selected: SelectedMockScope, reading: CorrelatedMockReadback | None,
) -> PlannedSnapshotTransition | None:
    """Plan one exact confirmation without changing the existing hold."""
    if (
        previous.phase is not Phase.ADMITTED or not any(known is previous for known in state.rows)
        or not FakeReservationStore._lineage_valid(state)
        or not FakeReservationStore._current_owner(state, previous.action)
        or not correlated_reading_matches(previous, selected, reading)
    ):
        return None
    assert reading is not None
    row = replace(previous, phase=Phase.CONFIRMED, confirmed_sequence=reading.sequence, confirmed_at=reading.observed)
    pending = replace(
        state, revision=state.revision + 1,
        rows=tuple(row if known is previous else known for known in state.rows),
    )
    return PlannedSnapshotTransition(state, pending, row)


def plan_restore_prepared(
    state: Snapshot, request: RestoreRequest, selected: SelectedRestore, held: CorrelatedMockReadback | None,
) -> PlannedSnapshotTransition | tuple[Result, Reservation | None]:
    """Reserve the exact original/nonce under the existing hold, without a marker."""
    action = request.held_action
    if (not FakeReservationStore._lineage_valid(state) or not FakeReservationStore._current_owner(state, action)
            or type(selected) is not SelectedRestore or selected.request != request
            or not FakeReservationStore._scope_valid(action, selected.scope)
            or type(selected.permit_id) is not str or not 1 <= len(selected.permit_id) <= 128
            or type(selected.expires_at) is not int or not selected.scope.now.seconds < selected.expires_at
            or type(request.restore_action_id) is not str or not 1 <= len(request.restore_action_id) <= 128
            or type(request.nonce) is not str or not 1 <= len(request.nonce) <= 128):
        return Result.DENIED, None
    row = next((known for known in state.rows if known.action == action), None)
    if row is None or row.phase is not Phase.CONFIRMED or row.confirmed_sequence is None:
        return Result.DENIED, None
    if row.restore is not None:
        return (Result.EXISTING, row) if row.restore.request == request else (Result.ACTION_CONFLICT, None)
    if (request.nonce in state.claims or any(
            known.action.action_id == request.restore_action_id
            or (known.restore is not None and (
                known.restore.request.restore_action_id == request.restore_action_id
                or known.restore.permit_id == selected.permit_id
            ))
            for known in state.rows)):
        return Result.ACTION_CONFLICT, None
    if (selected.expected_revision != state.revision or request.value != row.restore_original
            or request.value == action.wanted
            or not valid_quantity(selected.scope.binding.endpoint.role, request.value, selected.scope.limits)
            or not correlated_reading_matches(row, selected.scope, held)
            or held is None or held.sequence <= row.confirmed_sequence
            or row.confirmed_at is None or held.observed.seconds <= row.confirmed_at.seconds):
        return Result.DENIED, None

    restore = RestorePrepared(request, selected.scope.binding, held.sequence, held.observed,
                              selected.expires_at, selected.permit_id, selected)
    prepared = replace(row, restore=restore)
    pending = replace(
        state, revision=state.revision + 1, claims=state.claims | {request.nonce},
        rows=tuple(prepared if known is row else known for known in state.rows),
    )
    return PlannedSnapshotTransition(state, pending, prepared)


def plan_restore_mark(
    state: Snapshot, row: Reservation, expected_revision: int, selected: SelectedMockScope,
    held: CorrelatedMockReadback | None,
) -> PlannedSnapshotTransition | None:
    """Persist risk for a prepared restore; this does not arm a handoff."""
    saved = row.restore
    if (
        saved is None or saved.phase is not RestorePhase.PREPARED or row.phase is not Phase.CONFIRMED
        or not any(known is row for known in state.rows)
        or not FakeReservationStore._lineage_valid(state) or not FakeReservationStore._current_owner(state, row.action)
        or state.revision != expected_revision or not correlated_reading_matches(row, selected, held)
        or held is None or held.sequence <= saved.independent_sequence or held.observed.seconds <= saved.checked_at.seconds
        or not selected.now.seconds < saved.expires_at
    ):
        return None

    marked = replace(row, restore=replace(saved, phase=RestorePhase.RISK, marked=selected, mark_revision=state.revision + 1))
    pending = replace(
        state, revision=state.revision + 1,
        rows=tuple(marked if known is row else known for known in state.rows),
    )
    return PlannedSnapshotTransition(state, pending, marked)


def plan_restore_admission(
    state: Snapshot, row: Reservation, selected: SelectedMockScope, held: CorrelatedMockReadback,
    event: AdmittedEvent,
) -> PlannedSnapshotTransition | None:
    """Pin independently selected restore-event lineage without releasing the hold."""
    saved = row.restore
    if (
        saved is None or saved.phase is not RestorePhase.RISK or saved.marked is None
        or saved.mark_revision != state.revision or not any(known is row for known in state.rows)
        or not FakeReservationStore._lineage_valid(state) or not FakeReservationStore._current_owner(state, row.action)
        or type(event) is not AdmittedEvent or event.action != saved.action
        or not binding_matches(event.binding, saved.binding) or event.marker_revision != state.revision
        or type(event.sequence) is not int or not held.sequence < event.sequence <= MAX_MOCK_EVENT_SEQ
        or type(event.admission_id) is not str or not 1 <= len(event.admission_id) <= 128
        or not sample_fresh(event.observed, 0, selected.now)
        or event.admission_id in FakeReservationStore._admission_ids(state)
    ):
        return None
    admitted = replace(row, restore=replace(saved, phase=RestorePhase.ADMITTED, event=event))
    pending = replace(
        state, revision=state.revision + 1,
        rows=tuple(admitted if known is row else known for known in state.rows),
    )
    return PlannedSnapshotTransition(state, pending, admitted)


def restore_readback_matches(
    row: Reservation, selected: SelectedMockScope, reading: CorrelatedMockReadback | None,
) -> bool:
    """Check exact strictly later reading of the restore event, not the held event."""
    saved = row.restore
    return (
        saved is not None and saved.phase is RestorePhase.ADMITTED and saved.event is not None
        and saved.marked is not None and FakeReservationStore._scope_valid(saved.action, selected)
        and binding_matches(saved.binding, selected.binding) and saved.marked.limits == selected.limits
        and type(reading) is CorrelatedMockReadback and reading.independently_observed is True
        and reading.value == row.restore_original
        and FakeReservationStore._value_links_to_event(saved.event, reading, selected.limits)
        and sample_fresh(saved.event.observed, MAX_MOCK_EVIDENCE_AGE_S, selected.now)
        and sample_fresh(reading.observed, MAX_MOCK_EVIDENCE_AGE_S, selected.now)
    )


def plan_restore_released(
    state: Snapshot, row: Reservation, selected: SelectedMockScope, reading: CorrelatedMockReadback | None,
) -> PlannedSnapshotTransition | None:
    """Release only the exact current hold and retain every consumed claim."""
    saved = row.restore
    if (
        saved is None or row.phase is not Phase.CONFIRMED or not any(known is row for known in state.rows)
        or not FakeReservationStore._lineage_valid(state) or not FakeReservationStore._current_owner(state, row.action)
        or row.action.owner.resource not in state.in_flight or not restore_readback_matches(row, selected, reading)
    ):
        return None
    outcome = replace(row, restore=replace(saved, phase=RestorePhase.RELEASED, released_reading=reading))
    pending = replace(
        state, revision=state.revision + 1,
        rows=tuple(outcome if known is row else known for known in state.rows),
        in_flight=state.in_flight - {row.action.owner.resource},
    )
    return PlannedSnapshotTransition(state, pending, outcome)


def act_fixture_eligibility(action: Action, gate: ActEligibility) -> FixtureEligibility | None:
    """Project typed Act selection into the shared planner, without granting authority."""
    if (
        type(gate) is not ActEligibility or gate.paused is not False
        or not FakeReservationStore._act_selection_valid(action, gate.selection)
        or type(gate.now) is not MonotonicStamp or type(gate.now.seconds) is not int
        or not sample_fresh(gate.selection.issued, gate.selection.ttl_s, gate.now)
    ):
        return None
    expiry = int(gate.selection.issued.seconds) + gate.selection.ttl_s
    if gate.now.seconds >= expiry:
        return None
    return FixtureEligibility(action, action.owner, gate.expected_revision, gate.now.seconds, expiry)


def apply_once_fixture_eligibility(action: Action, gate: ApplyOnceEligibility) -> FixtureEligibility | None:
    """Shared bounded projection of checked mock-only reservation and MARK facts."""
    if (type(gate) is not ApplyOnceEligibility or gate.paused is not False
            or type(gate.expected_revision) is not int or gate.expected_revision < 0
            or not FakeReservationStore._apply_once_selection_valid(action, gate.selection)
            or type(gate.now) is not MonotonicStamp or type(gate.now.seconds) is not int
            or gate.now.epoch != gate.selection.approved_at.epoch
            or not gate.selection.approved_at.seconds <= gate.now.seconds < gate.selection.expires_at):
        return None
    return FixtureEligibility(action, action.owner, gate.expected_revision, gate.now.seconds, gate.selection.expires_at)
