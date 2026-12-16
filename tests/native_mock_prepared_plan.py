"""One pure PREPARED transition shared by the NC0 test fixtures."""

from __future__ import annotations

from dataclasses import dataclass, replace

from tests.native_mock_journal import (
    Action, ActSelection, FakeReservationStore, FixtureEligibility, Reservation, Result, Snapshot,
)


@dataclass(frozen=True, slots=True)
class PlannedPrepared:
    """Exact immutable before/after pair; planning does not reserve anything."""

    before: Snapshot
    after: Snapshot
    row: Reservation


def plan_prepared(
    state: Snapshot, action: Action, gate: FixtureEligibility, act: ActSelection | None,
) -> PlannedPrepared | tuple[Result, Reservation | None]:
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
    return PlannedPrepared(state, pending, prepared)
