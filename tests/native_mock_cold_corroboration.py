"""Read-only interpretation of an exact cold mock hold; no settlement or writer."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from tests.native_mock_journal import (
    MAX_MOCK_EVENT_SEQ,
    MAX_MOCK_EVIDENCE_AGE_S,
    ActClaimKey,
    Action,
    AdmittedEvent,
    CorrelatedMockReadback,
    FakeReservationStore,
    Owner,
    Phase,
    SelectedMockScope,
)

from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    ReadDisposition,
    ReadResult,
    read_status,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import binding_matches
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    Role,
    _header_counter,
    _identifier,
    _stamp_for_epoch,
    _valid_resource,
    sample_fresh,
    valid_quantity,
)
from tests.native_mock_journal_file import (
    PendingActClaim,
    PendingAdmission,
    PendingAskClaim,
    ScopedPendingRow,
)


class MockBootContinuity(Enum):
    """Fixture-selected clock history, not inference from equal epoch strings."""

    EXACT_SAME_BOOT = auto()
    UNPROVEN = auto()


class ColdCorroboration(Enum):
    """Historical diagnostic only; the journal keeps its as-read phase and hold."""

    UNKNOWN = auto()
    MOCK_ADMISSION_CORROBORATED = auto()
    MOCK_READBACK_CORROBORATED = auto()


@dataclass(frozen=True)
class SelectedColdEvidence:
    """One independent fixture source view, never populated from a caller's sequence.

    The source provides all exact-marker matches, so duplicates are ambiguous,
    and chooses its own latest causal reading (including a contradictory one).
    """

    scope: SelectedMockScope
    owner: Owner
    continuity: MockBootContinuity
    minimum_revision: int
    admissions: tuple[AdmittedEvent, ...]
    latest: CorrelatedMockReadback | None


def _exact_claim_matches(
    claim: PendingAskClaim | PendingActClaim, action: Action,
) -> bool:
    """Compare decoded claim facts without looking up or recreating a permit."""
    if type(claim) is PendingAskClaim:
        return (
            _identifier(claim.nonce, 128) and type(action.nonce) is str
            and action.nonce == claim.nonce and action.act_key is None
        )
    if type(claim) is PendingActClaim:
        selected, event = claim.key, action.act_key
        return (
            type(selected) is ActClaimKey and type(event) is ActClaimKey
            and _valid_resource(selected.resource, 128) and _valid_resource(event.resource, 128)
            and action.nonce is None and selected.resource == action.owner.resource
            and _identifier(selected.server_action_id, 128)
            and selected.server_action_id == action.action_id
            and type(event.server_action_id) is str
            and event == selected
        )
    return False


def corroborate_cold_mock(
    pending: ScopedPendingRow | None,
    expected_lineage: str,
    selected: SelectedColdEvidence | None,
) -> ColdCorroboration:
    """Describe corroboration as of the selected snapshot, never change the hold."""
    unknown = ColdCorroboration.UNKNOWN
    if (
        type(pending) is not ScopedPendingRow or type(selected) is not SelectedColdEvidence
        or type(selected.scope) is not SelectedMockScope
        or selected.continuity is not MockBootContinuity.EXACT_SAME_BOOT
        or not _header_counter(selected.minimum_revision) or selected.minimum_revision == 0
        or type(selected.owner) is not Owner or type(pending.owner) is not Owner
        or pending.owner != selected.owner
        or type(selected.admissions) is not tuple or len(selected.admissions) != 1
        or pending.phase is not Phase.ADMITTED
        or type(pending.expires_at) is not int or not 0 < pending.expires_at <= MAX_MOCK_EVENT_SEQ
    ):
        return unknown
    snapshot = pending.snapshot
    scope = selected.scope
    if (
        read_status(expected_lineage, pending.owner.resource, ReadResult(ReadDisposition.PRESENT, snapshot))
        is not ReadDisposition.PRESENT
        or snapshot.marker is None or not binding_matches(snapshot.binding, scope.binding)
        or snapshot.revision < selected.minimum_revision
        or snapshot.binding.fence != pending.owner.fence
        or snapshot.binding.endpoint.role is not Role.LWT_ABSOLUTE
        or pending.limits != scope.limits
        or not valid_quantity(Role.LWT_ABSOLUTE, pending.original, pending.limits)
        or not valid_quantity(Role.LWT_ABSOLUTE, pending.wanted, pending.limits)
        or not _identifier(pending.action_fingerprint, 128)
    ):
        return unknown
    event, = selected.admissions
    if (
        type(event) is not AdmittedEvent or type(event.action) is not Action
        or not _identifier(event.admission_id, 128)
        or type(event.sequence) is not int or not 0 <= event.sequence <= MAX_MOCK_EVENT_SEQ
        or type(event.marker_revision) is not int or event.marker_revision != snapshot.marker.revision
        or not binding_matches(snapshot.binding, event.binding)
        or not _identifier(event.action.action_id, 128) or not _identifier(event.action.fingerprint, 128)
        or event.action.action_id != snapshot.action_id
        or event.action.fingerprint != pending.action_fingerprint
        or type(event.action.owner) is not Owner
        or event.action.owner != pending.owner
        or not _exact_claim_matches(pending.claim, event.action)
        or not valid_quantity(Role.LWT_ABSOLUTE, event.action.original, pending.limits)
        or not valid_quantity(Role.LWT_ABSOLUTE, event.action.wanted, pending.limits)
        or event.action.original != pending.original or event.action.wanted != pending.wanted
        or not _stamp_for_epoch(event.observed, pending.owner.fence.epoch)
        or not _stamp_for_epoch(scope.now, pending.owner.fence.epoch)
        or not sample_fresh(snapshot.marker.stamped, MAX_MOCK_EVIDENCE_AGE_S, event.observed)
        or not event.observed.seconds < pending.expires_at
        or not sample_fresh(event.observed, MAX_MOCK_EVIDENCE_AGE_S, scope.now)
    ):
        return unknown
    persisted = pending.admission
    if (
        type(persisted) is not PendingAdmission
        or type(persisted.sequence) is not int
        or not _stamp_for_epoch(persisted.observed, pending.owner.fence.epoch)
        or persisted != PendingAdmission(event.admission_id, event.sequence, event.observed)
    ):
        return unknown
    reading = selected.latest
    if reading is None:
        return ColdCorroboration.MOCK_ADMISSION_CORROBORATED
    if (
        type(reading) is CorrelatedMockReadback and reading.independently_observed is True
        and _stamp_for_epoch(reading.observed, pending.owner.fence.epoch)
        and sample_fresh(reading.observed, MAX_MOCK_EVIDENCE_AGE_S, scope.now)
        and FakeReservationStore._value_links_to_event(event, reading, pending.limits)
    ):
        return ColdCorroboration.MOCK_READBACK_CORROBORATED
    return unknown
