"""Independently selected, mock-only authority and reserve for scalar restore."""

from __future__ import annotations

from dataclasses import dataclass

from custom_components.daikin_cycle_ml.engine.native_backend_contract import BackendEvidence, matches_mock_backend
from custom_components.daikin_cycle_ml.engine.native_control_contracts import BindingSnapshot, MonotonicStamp, binding_matches, sample_fresh
from tests.native_mock_journal import (
    MAX_MOCK_EVIDENCE_AGE_S, MAX_MOCK_EVENT_SEQ, CorrelatedMockReadback, FakeReservationStore, Owner, Reservation, RestoreRequest, SelectedMockScope, SelectedRestore,
)


@dataclass(frozen=True, slots=True)
class SelectedRestoreReserve:
    """Synthetic earmark, not a balance, a debit, or an execution receipt."""

    request: RestoreRequest
    permit_id: str
    binding: BindingSnapshot
    admission_id: str
    confirmed_sequence: int
    confirmed_at: MonotonicStamp
    policy_revision: int
    budget_revision: int
    observed: MonotonicStamp
    max_age_s: int
    protected_ticks: int
    required_ticks: int
    earmarked: bool


@dataclass(frozen=True, slots=True)
class DetachedRestoreSelection:
    """Current independent fixture selection; no caller-supplied authority."""

    permit: SelectedRestore | None
    held: CorrelatedMockReadback | None
    current_owner: Owner
    backend: BackendEvidence
    backend_max_age_s: int
    policy_revision: int
    budget_revision: int
    reserve: SelectedRestoreReserve | None
    stopped: bool = False
    scope: SelectedMockScope | None = None
    current_revision: int | None = None

    @property
    def current_scope(self) -> SelectedMockScope | None:
        if self.scope is not None:
            return self.scope
        return self.permit.scope if type(self.permit) is SelectedRestore else None


def restore_eligibility(
    selection: DetachedRestoreSelection, row: Reservation, request: RestoreRequest,
) -> bool:
    """Check selected ownership, exact earmark, and exclusive mock capability."""
    permit, reserve, scope = selection.permit, selection.reserve, selection.current_scope
    event, confirmed_at = row.admission, row.confirmed_at
    if (
        selection.stopped is not False
        or type(permit) is not SelectedRestore or permit.request != request or selection.current_owner != row.action.owner
        or not FakeReservationStore._scope_valid(row.action, permit.scope)
        or scope is None or not FakeReservationStore._scope_valid(row.action, scope)
        or not binding_matches(permit.scope.binding, scope.binding) or permit.scope.limits != scope.limits
        or type(permit.expires_at) is not int or not permit.scope.now.seconds <= scope.now.seconds < permit.expires_at
        or type(reserve) is not SelectedRestoreReserve or reserve.earmarked is not True
        or reserve.request != request or reserve.permit_id != permit.permit_id
        or event is None or confirmed_at is None or reserve.admission_id != event.admission_id
        or type(reserve.confirmed_sequence) is not int or reserve.confirmed_sequence != row.confirmed_sequence
        or type(reserve.confirmed_at) is not MonotonicStamp or reserve.confirmed_at != confirmed_at
        or not binding_matches(permit.scope.binding, reserve.binding)
        or type(selection.policy_revision) is not int or type(reserve.policy_revision) is not int
        or not 0 <= selection.policy_revision == reserve.policy_revision <= MAX_MOCK_EVENT_SEQ
        or type(selection.budget_revision) is not int or type(reserve.budget_revision) is not int
        or not 0 <= selection.budget_revision == reserve.budget_revision <= MAX_MOCK_EVENT_SEQ
        or type(reserve.required_ticks) is not int or type(reserve.protected_ticks) is not int
        or not 0 < reserve.required_ticks <= reserve.protected_ticks <= MAX_MOCK_EVENT_SEQ
        or type(reserve.max_age_s) is not int or not 0 < reserve.max_age_s <= MAX_MOCK_EVIDENCE_AGE_S
        or not sample_fresh(reserve.observed, reserve.max_age_s, scope.now)
        or not sample_fresh(confirmed_at, MAX_MOCK_EVIDENCE_AGE_S, reserve.observed)
        or type(selection.backend_max_age_s) is not int
        or not 0 < selection.backend_max_age_s <= MAX_MOCK_EVIDENCE_AGE_S
    ):
        return False

    return (
        matches_mock_backend(
            scope.binding, selection.backend, request.value,
            now=scope.now, max_age_s=selection.backend_max_age_s,
        )
        and selection.backend.limits == scope.limits
    )


def renewed_restore_selection(
    previous: DetachedRestoreSelection, current: DetachedRestoreSelection, *, revision: int,
) -> bool:
    """Require a newly observed earmark under the original restore-only permit."""
    old, new = previous.reserve, current.reserve
    prior_scope, scope = previous.current_scope, current.scope
    return (
        old is not None and type(new) is SelectedRestoreReserve
        and prior_scope is not None and type(scope) is SelectedMockScope
        and type(current.current_revision) is int and current.current_revision == revision
        and current.permit == previous.permit and current.current_owner == previous.current_owner
        and type(current.policy_revision) is int and current.policy_revision == previous.policy_revision
        and type(current.budget_revision) is int and current.budget_revision >= previous.budget_revision
        and type(new.required_ticks) is int and new.required_ticks >= old.required_ticks
        and sample_fresh(prior_scope.now, MAX_MOCK_EVIDENCE_AGE_S, scope.now)
        and scope.now.seconds > prior_scope.now.seconds
        and sample_fresh(old.observed, MAX_MOCK_EVIDENCE_AGE_S, new.observed)
        and new.observed.seconds > old.observed.seconds
    )
