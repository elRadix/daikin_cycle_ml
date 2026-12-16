"""Read-only NC0 restore evidence for whole mock curves, caps and weekly schedules.

A candidate leaves the obligation intact. This module has no permission,
dispatch or release path. Pairing and latest capture selection are supplied
independently by a synthetic observer, never inferred from equal values.
"""

from __future__ import annotations

from dataclasses import dataclass

from .native_backend_contract import (
    MockWriterCapture,
    MockWriterCatalogue,
    Pairing,
    ReadbackOrigin,
    RestoreVerdict,
    Writers,
    derive_mock_writers,
)
from .native_control_compound_contracts import (
    CompoundDisposition,
    CompoundEvidence,
    CompoundValue,
    RelayDemand,
    _valid_pair,
    compound_evidence_matches,
)
from .native_control_observation import BindingSnapshot, EndpointObservationHeader, binding_matches
from .native_control_shapes import (
    MonotonicStamp,
    _header_counter,
    _identifier,
    _stamp_for_epoch,
    sample_fresh,
)


@dataclass(frozen=True, slots=True)
class CompoundHold:
    """One exact original and held value, with a sequence floor for each leg."""

    evidence: CompoundEvidence
    action_id: str
    source_revision: int
    issued_sequences: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class MemberReadback:
    header: EndpointObservationHeader
    capture_id: str
    action_id: str
    pairing: Pairing
    origin: ReadbackOrigin


@dataclass(frozen=True, slots=True)
class CompoundReadback:
    value: CompoundValue | None
    members: tuple[MemberReadback, ...]


@dataclass(frozen=True, slots=True)
class MemberWriters:
    catalogue: MockWriterCatalogue
    captures: tuple[MockWriterCapture, ...]


def _valid_correlation(hold: CompoundHold, count: int) -> bool:
    return (
        _identifier(hold.action_id, 128)
        and _header_counter(hold.source_revision)
        and type(hold.issued_sequences) is tuple
        and len(hold.issued_sequences) == count
        and all(_header_counter(sequence) for sequence in hold.issued_sequences)
    )


def _current(hold: CompoundHold, reading: CompoundReadback | None, now: MonotonicStamp) -> bool:
    record = hold.evidence
    scope = record.binding
    endpoints = scope.ordered_role_endpoints
    roles = tuple(endpoint.role for endpoint in endpoints)
    if (
        type(reading) is not CompoundReadback
        or reading.value is None
        or record.requested is None
        or not _valid_pair(record.requested, reading.value, roles)
        or reading.value != record.requested
        or type(reading.members) is not tuple
        or len(reading.members) != len(endpoints)
    ):
        return False

    for endpoint, floor, member in zip(endpoints, hold.issued_sequences, reading.members, strict=True):
        expected = BindingSnapshot(
            scope.resource, endpoint, scope.fence, scope.capability_fingerprint, hold.source_revision,
        )
        if (
            type(member) is not MemberReadback
            or member.pairing is not Pairing.MOCK_CORROBORATED
            or member.origin is not ReadbackOrigin.MOCK_INDEPENDENT
            or type(member.action_id) is not str
            or member.action_id != hold.action_id
            or not _identifier(member.capture_id, 128)
            or member.capture_id != reading.members[0].capture_id
            or type(member.header) is not EndpointObservationHeader
            or not binding_matches(expected, member.header.binding)
            or not _header_counter(member.header.sequence)
            or member.header.sequence <= floor
            or not _stamp_for_epoch(member.header.observed_at, scope.fence.epoch)
            or member.header.observed_at.seconds <= record.issued.seconds
            or not sample_fresh(member.header.observed_at, record.max_age_s, now)
            or member.header.observed_at != reading.members[0].header.observed_at
        ):
            return False
    return True


def assess_mock_compound_restore(
    selected: CompoundHold | None,
    recorded: CompoundHold | None,
    latest: CompoundReadback | None,
    reading: CompoundReadback | None,
    writers: tuple[MemberWriters, ...],
    *,
    policy_revision: int,
    now: MonotonicStamp,
) -> RestoreVerdict:
    """Require independent selection of the original, latest readback and all writers."""
    unresolved = RestoreVerdict.UNRESOLVED
    if (
        type(selected) is not CompoundHold
        or type(recorded) is not CompoundHold
        or compound_evidence_matches(selected.evidence, recorded.evidence, now)
        is not CompoundDisposition.EXACT_CONTEXT_MATCH
    ):
        return unresolved

    record = selected.evidence
    endpoints = record.binding.ordered_role_endpoints
    count = len(endpoints)
    first = endpoints[0]
    if (
        type(record.prior) is RelayDemand
        or record.prior == record.requested
        or not _valid_correlation(selected, count)
        or not _valid_correlation(recorded, count)
        or selected != recorded
        or latest is None
        or not _current(selected, latest, now)
        or not _current(selected, reading, now)
        or latest != reading
        or type(writers) is not tuple
        or len(writers) != count
    ):
        return unresolved

    # A two-leg cap must use distinct routes on the same selected mock device.
    if count == 2:
        second = endpoints[1]
        if (
            (first.backend, first.config_entry_id, first.device_id)
            != (second.backend, second.config_entry_id, second.device_id)
            or first.registry_id == second.registry_id
            or first.channel == second.channel
        ):
            return unresolved

    verdict = RestoreVerdict.MOCK_RESTORE_CANDIDATE
    for member, evidence in zip(latest.members, writers, strict=True):
        if type(evidence) is not MemberWriters:
            return unresolved
        status = derive_mock_writers(
            member.header.binding, policy_revision, evidence.catalogue, evidence.captures,
            now=now, max_age_s=record.max_age_s,
        )
        if status is Writers.UNKNOWN or evidence.catalogue.catalogue_revision != writers[0].catalogue.catalogue_revision:
            return unresolved
        if any(
            capture.observed.seconds < member.header.observed_at.seconds for capture in evidence.captures
        ):
            return unresolved
        if status is Writers.EXTERNAL_OWNER:
            verdict = RestoreVerdict.PRESERVE_EXTERNAL
        elif status is not Writers.MOCK_EXCLUSIVE:
            return unresolved
    return verdict
