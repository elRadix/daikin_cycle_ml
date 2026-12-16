"""Independently selected, mock-only authority and reserve for scalar restore."""

from __future__ import annotations

from dataclasses import dataclass

from custom_components.daikin_cycle_ml.engine.native_backend_contract import BackendEvidence, matches_mock_backend
from custom_components.daikin_cycle_ml.engine.native_control_contracts import BindingSnapshot, MonotonicStamp, binding_matches, sample_fresh
from tests.native_mock_journal import (
    MAX_MOCK_EVIDENCE_AGE_S, MAX_MOCK_EVENT_SEQ, CorrelatedMockReadback, FakeReservationStore, Owner, Reservation, RestoreRequest, SelectedRestore,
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


def restore_prepared_eligibility(
    selection: DetachedRestoreSelection, row: Reservation, request: RestoreRequest,
) -> bool:
    """Check selected ownership, exact earmark, and exclusive mock capability."""
    permit, reserve = selection.permit, selection.reserve
    event, confirmed_at = row.admission, row.confirmed_at
    if (
        selection.stopped is not False
        or type(permit) is not SelectedRestore or permit.request != request or selection.current_owner != row.action.owner
        or not FakeReservationStore._scope_valid(row.action, permit.scope)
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
        or not sample_fresh(reserve.observed, reserve.max_age_s, permit.scope.now)
        or not sample_fresh(confirmed_at, MAX_MOCK_EVIDENCE_AGE_S, reserve.observed)
        or type(selection.backend_max_age_s) is not int
        or not 0 < selection.backend_max_age_s <= MAX_MOCK_EVIDENCE_AGE_S
    ):
        return False

    return (
        matches_mock_backend(
            permit.scope.binding, selection.backend, request.value,
            now=permit.scope.now, max_age_s=selection.backend_max_age_s,
        )
        and selection.backend.limits == permit.scope.limits
    )
