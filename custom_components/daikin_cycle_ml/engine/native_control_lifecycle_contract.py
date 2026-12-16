"""Pure v1 scalar lifecycle evidence; never a grant or journal transition."""

from dataclasses import dataclass
from enum import Enum

from .native_backend_contract import Readback, ReadbackOrigin
from .native_control_admission_policy import ConfiguredMode
from .native_control_intent import (
    RequestedProposalMode,
    VersionedScalarProposal,
    scalar_proposal_matches,
)
from .native_control_journal_contract import (
    JournalSnapshot,
    ReadDisposition,
    ReadResult,
    read_status,
)
from .native_control_observation import (
    EndpointOperatingMode,
    OperatingModeStatus,
    SelectedEndpointScalarObservation,
    SelectedOperatingMode,
    VersionedScalarCapability,
    binding_matches,
    classify_operating_mode,
)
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
    within_window,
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


def _status(
    evidence: LifecycleEvidenceV1 | None, now: MonotonicStamp, role: Role = Role.LWT_ABSOLUTE,
) -> LifecycleEvidenceStatus:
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
            or journal.binding.endpoint.role is not role
            or not valid_quantity(role, command.original, command.limits)
            or not valid_quantity(role, command.wanted, command.limits)):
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
                or not valid_quantity(role, reading.value, command.limits) or reading.value != command.wanted):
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


class LiveLifecycleReason(Enum):
    MISSING_EVIDENCE = "missing_evidence"
    INVALID_CONTEXT = "invalid_context"
    UNSUPPORTED_MODE_ROLE = "unsupported_mode_role"
    OUTSIDE_RECORDED_WINDOW = "outside_recorded_window"
    DIFFERENT_EVIDENCE = "different_evidence"
    RECORDED_ONLY = "recorded_only"
    CORROBORATED = "corroborated"


@dataclass(frozen=True, slots=True)
class LiveAuthorityRef:
    """Guarded fixture audit facts, not a credential, grant or replay claim."""

    mode: ConfiguredMode
    principal_scope: str
    feature: str
    policy_revision: int
    checked_at: MonotonicStamp
    expires_at: MonotonicStamp


@dataclass(frozen=True, slots=True)
class LiveLifecycleEvidenceV1:
    schema_version: int
    lifecycle: LifecycleEvidenceV1
    capability: VersionedScalarCapability
    prior: SelectedEndpointScalarObservation
    proposal: VersionedScalarProposal
    authority: LiveAuthorityRef | None
    selected_report: SelectedOperatingMode | None = None
    reported: EndpointOperatingMode | None = None


@dataclass(frozen=True, slots=True)
class LiveLifecycleDecision:
    status: LifecycleEvidenceStatus
    reason: LiveLifecycleReason
    operating_mode: OperatingModeStatus = OperatingModeStatus.UNAVAILABLE


_LIVE_FIXTURE_PAIRS = {
    ConfiguredMode.ASK: (RequestedProposalMode.ASK, Role.DHW_TARGET),
    ConfiguredMode.ACT: (RequestedProposalMode.ACT, Role.LWT_ABSOLUTE),
}


def _live_status(record: LiveLifecycleEvidenceV1 | None, now: MonotonicStamp) -> LiveLifecycleDecision:
    invalid = LiveLifecycleDecision(LifecycleEvidenceStatus.INVALID, LiveLifecycleReason.INVALID_CONTEXT)
    incomplete = LiveLifecycleDecision(LifecycleEvidenceStatus.INCOMPLETE, LiveLifecycleReason.MISSING_EVIDENCE)
    if record is None:
        return incomplete
    if (
        type(record) is not LiveLifecycleEvidenceV1 or type(record.schema_version) is not int
        or record.schema_version != 1 or type(record.lifecycle) is not LifecycleEvidenceV1
        or type(record.lifecycle.journal) is not JournalSnapshot
    ):
        return invalid
    authority, journal = record.authority, record.lifecycle.journal
    if authority is None:
        return incomplete
    if (
        type(authority) is not LiveAuthorityRef or type(authority.mode) is not ConfiguredMode
        or not _identifier(authority.principal_scope, 128) or not _identifier(authority.feature, 128)
        or not _header_counter(authority.policy_revision) or not binding_matches(journal.binding, journal.binding)
    ):
        return invalid
    pair = _LIVE_FIXTURE_PAIRS.get(authority.mode)
    if pair is None or journal.binding.endpoint.role is not pair[1]:
        return LiveLifecycleDecision(LifecycleEvidenceStatus.INVALID, LiveLifecycleReason.UNSUPPORTED_MODE_ROLE)
    mode, role = pair
    status = _status(record.lifecycle, now, role)
    if status is LifecycleEvidenceStatus.INVALID:
        return invalid
    if status is LifecycleEvidenceStatus.INCOMPLETE:
        return incomplete
    command, admission = record.lifecycle.command, record.lifecycle.admission
    marker = journal.marker
    assert command is not None and admission is not None and marker is not None  # Validated by _status.
    epoch = journal.binding.fence.epoch
    if (
        not _stamp_for_epoch(authority.checked_at, epoch) or not _stamp_for_epoch(authority.expires_at, epoch)
        or not marker.stamped.seconds <= authority.checked_at.seconds <= admission.observed_at.seconds
        < authority.expires_at.seconds
    ):
        return LiveLifecycleDecision(LifecycleEvidenceStatus.INVALID, LiveLifecycleReason.OUTSIDE_RECORDED_WINDOW)
    proposal = record.proposal
    if (
        not scalar_proposal_matches(proposal, proposal, record.capability, record.prior, authority.checked_at)
        or proposal.mode is not mode or proposal.proposal_id != journal.action_id
        or not binding_matches(journal.binding, record.capability.capability.binding)
        or record.prior.value != command.original or record.prior.limits != command.limits
        or proposal.requested != command.wanted
    ):
        return invalid
    if not within_window(proposal.issued, proposal.ttl_s, admission.observed_at):
        return LiveLifecycleDecision(LifecycleEvidenceStatus.INVALID, LiveLifecycleReason.OUTSIDE_RECORDED_WINDOW)
    operating = OperatingModeStatus.UNAVAILABLE
    selected_report, reported = record.selected_report, record.reported
    if selected_report is not None or reported is not None:
        operating = classify_operating_mode(selected_report, reported, now)
        if operating is OperatingModeStatus.INVALID_OR_UNSELECTED or selected_report is None:
            return invalid
        mode_binding = selected_report.header.binding
        # A reporting endpoint may differ from the controlled endpoint;
        # observation must still belong to the same selected installation and epoch.
        if (mode_binding.resource.installation_id != journal.binding.resource.installation_id
                or mode_binding.fence.epoch != epoch):
            return invalid
    reason = LiveLifecycleReason.CORROBORATED if status is LifecycleEvidenceStatus.EXACT_CORROBORATED else LiveLifecycleReason.RECORDED_ONLY
    return LiveLifecycleDecision(status, reason, operating)


def compare_live_mock_lifecycle(
    selected: LiveLifecycleEvidenceV1 | None, declared: LiveLifecycleEvidenceV1 | None, now: MonotonicStamp,
) -> LiveLifecycleDecision:
    """Compare a whole live diagnostic, not create authority or transition the journal.

    Callers independently capture the original guarded context and match the
    persisted typed claim, causal event and latest readback before projecting.
    """
    expected, candidate = _live_status(selected, now), _live_status(declared, now)
    for result in (expected, candidate):
        if result.status is LifecycleEvidenceStatus.INVALID:
            return result
    if LifecycleEvidenceStatus.INCOMPLETE in (expected.status, candidate.status):
        return LiveLifecycleDecision(LifecycleEvidenceStatus.INCOMPLETE, LiveLifecycleReason.MISSING_EVIDENCE)
    if selected != declared:
        return LiveLifecycleDecision(LifecycleEvidenceStatus.DIFFERENT, LiveLifecycleReason.DIFFERENT_EVIDENCE)
    return expected
