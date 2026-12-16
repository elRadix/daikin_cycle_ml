"""Pure v1 scalar lifecycle evidence; never a grant or journal transition."""

from dataclasses import dataclass
from enum import Enum

from .native_backend_contract import Readback, ReadbackOrigin
from .native_control_journal_contract import (
    JournalSnapshot,
    ReadDisposition,
    ReadResult,
    read_status,
)
from .native_control_observation import binding_matches
from .native_control_shapes import (
    MonotonicStamp,
    Quantity,
    QuantityLimits,
    Role,
    _header_counter,
    _header_seconds,
    _identifier,
    _stamp_for_epoch,
    sample_fresh,
    valid_quantity,
)


class TransportFact(Enum):
    NONE = "none"
    ACK = "ack"
    UNKNOWN = "unknown"


class LifecycleEvidenceStatus(Enum):
    INCOMPLETE = "incomplete"
    INVALID = "invalid"
    DIFFERENT = "different"
    EXACT_RECORDED = "exact_recorded"
    EXACT_CORROBORATED = "exact_corroborated"


@dataclass(frozen=True, slots=True)
class CommandRef:
    fingerprint: str
    original: Quantity
    wanted: Quantity
    limits: QuantityLimits


@dataclass(frozen=True, slots=True)
class AdmissionRef:
    admission_id: str
    marker_revision: int
    sequence: int
    observed_at: MonotonicStamp


@dataclass(frozen=True, slots=True)
class CausalReadbackRef:
    admission_id: str
    admitted_sequence: int
    reading: Readback


@dataclass(frozen=True, slots=True)
class LifecycleEvidenceV1:
    schema_version: int
    journal: JournalSnapshot
    command: CommandRef | None
    admission: AdmissionRef | None
    readback: CausalReadbackRef | None
    transport: TransportFact
    observed_at: MonotonicStamp
    max_age_s: int | float
    audit_utc_s: int


def _status(evidence: LifecycleEvidenceV1 | None, now: MonotonicStamp) -> LifecycleEvidenceStatus:
    invalid, incomplete = LifecycleEvidenceStatus.INVALID, LifecycleEvidenceStatus.INCOMPLETE
    if evidence is None:
        return incomplete
    if (type(evidence) is not LifecycleEvidenceV1 or type(evidence.schema_version) is not int
            or evidence.schema_version != 1 or type(evidence.journal) is not JournalSnapshot
            or type(evidence.transport) is not TransportFact or not _header_counter(evidence.audit_utc_s)):
        return invalid
    journal = evidence.journal
    # Shape checking only. The caller independently selects journal provenance.
    if (not binding_matches(journal.binding, journal.binding)
            or read_status(journal.lineage, journal.binding.resource, ReadResult(ReadDisposition.PRESENT, journal))
            is not ReadDisposition.PRESENT):
        return invalid
    epoch = journal.binding.fence.epoch
    if (not _header_seconds(evidence.max_age_s) or not _stamp_for_epoch(evidence.observed_at, epoch)
            or not _stamp_for_epoch(now, epoch) or not sample_fresh(evidence.observed_at, evidence.max_age_s, now)):
        return invalid
    command, admission, readback = evidence.command, evidence.admission, evidence.readback
    if command is not None and (
            type(command) is not CommandRef or not _identifier(command.fingerprint, 128)
            or journal.binding.endpoint.role is not Role.LWT_ABSOLUTE
            or not valid_quantity(Role.LWT_ABSOLUTE, command.original, command.limits)
            or not valid_quantity(Role.LWT_ABSOLUTE, command.wanted, command.limits)):
        return invalid
    marker = journal.marker
    if admission is not None and (
            type(admission) is not AdmissionRef or marker is None or journal.revision <= marker.revision
            or not _identifier(admission.admission_id, 128) or not _header_counter(admission.marker_revision)
            or admission.marker_revision != marker.revision or not _header_counter(admission.sequence)
            or not _stamp_for_epoch(admission.observed_at, epoch)
            or not sample_fresh(marker.stamped, evidence.max_age_s, admission.observed_at)
            or not sample_fresh(admission.observed_at, evidence.max_age_s, evidence.observed_at)):
        return invalid
    if readback is not None:
        if (type(readback) is not CausalReadbackRef or type(readback.reading) is not Readback
                or command is None or admission is None):
            return invalid
        reading = readback.reading
        if (not _identifier(readback.admission_id, 128) or readback.admission_id != admission.admission_id
                or not _header_counter(readback.admitted_sequence) or readback.admitted_sequence != admission.sequence
                or not binding_matches(journal.binding, reading.binding)
                or not _identifier(reading.action_id, 128) or reading.action_id != journal.action_id
                or reading.origin is not ReadbackOrigin.MOCK_INDEPENDENT
                or not _header_counter(reading.sequence) or reading.sequence <= admission.sequence
                or not _stamp_for_epoch(reading.observed, epoch) or reading.observed.seconds <= admission.observed_at.seconds
                or not sample_fresh(reading.observed, evidence.max_age_s, evidence.observed_at)
                or not valid_quantity(Role.LWT_ABSOLUTE, reading.value, command.limits) or reading.value != command.wanted):
            return invalid
    if command is None or admission is None:
        return incomplete
    return LifecycleEvidenceStatus.EXACT_RECORDED if readback is None else LifecycleEvidenceStatus.EXACT_CORROBORATED


def compare_lifecycle_evidence(
    selected: LifecycleEvidenceV1 | None, declared: LifecycleEvidenceV1 | None, now: MonotonicStamp,
) -> LifecycleEvidenceStatus:
    """Compare independently selected facts; never settle, grant or dispatch."""
    expected, candidate = _status(selected, now), _status(declared, now)
    if LifecycleEvidenceStatus.INVALID in (expected, candidate):
        return LifecycleEvidenceStatus.INVALID
    if LifecycleEvidenceStatus.INCOMPLETE in (expected, candidate):
        return LifecycleEvidenceStatus.INCOMPLETE
    return expected if selected == declared else LifecycleEvidenceStatus.DIFFERENT
