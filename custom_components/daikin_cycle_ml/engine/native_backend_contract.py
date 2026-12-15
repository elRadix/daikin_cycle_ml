"""Pure qualification of synthetic native backend observations; no I/O."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .native_control_observation import BindingSnapshot, binding_matches
from .native_control_shapes import (
    MonotonicStamp,
    Quantity,
    QuantityLimits,
    sample_fresh,
    valid_quantity,
)


class Pairing(Enum):
    UNKNOWN = "unknown"
    MOCK_CORROBORATED = "mock_corroborated"


class Writers(Enum):
    UNKNOWN = "unknown"
    LEGACY_ACTIVE = "legacy_active"
    LEGACY_UNRESOLVED = "legacy_unresolved"
    EXTERNAL_OWNER = "external_owner"
    MOCK_EXCLUSIVE = "mock_exclusive"


@dataclass(frozen=True, slots=True)
class BackendEvidence:
    binding: BindingSnapshot
    limits: QuantityLimits
    observed: MonotonicStamp
    pairing: Pairing
    writers: Writers


def matches_mock_backend(
    selected: BindingSnapshot,
    evidence: BackendEvidence,
    desired: Quantity,
    *,
    now: MonotonicStamp,
    max_age_s: int | float,
) -> bool:
    return (
        type(evidence) is BackendEvidence
        and binding_matches(selected, evidence.binding)
        and evidence.pairing is Pairing.MOCK_CORROBORATED
        and evidence.writers is Writers.MOCK_EXCLUSIVE
        and sample_fresh(evidence.observed, max_age_s, now)
        and evidence.observed.epoch == selected.fence.epoch
        and valid_quantity(selected.endpoint.role, desired, evidence.limits)
    )


class ReadbackOrigin(Enum):
    ACK = "ack"
    OPTIMISTIC = "optimistic"
    SIBLING = "sibling"
    MOCK_INDEPENDENT = "mock_independent"


@dataclass(frozen=True, slots=True)
class Readback:
    binding: BindingSnapshot
    action_id: str
    observed: MonotonicStamp
    value: Quantity
    origin: ReadbackOrigin
    sequence: int


class ReadbackVerdict(Enum):
    UNKNOWN = "unknown"
    MISMATCH = "mismatch"
    MOCK_CORROBORATED = "mock_corroborated"


def assess_mock_readback(
    selected: BindingSnapshot,
    evidence: BackendEvidence,
    expected: Quantity,
    action_id: str,
    issued: MonotonicStamp,
    issued_sequence: int,
    reading: Readback,
    *,
    now: MonotonicStamp,
    max_age_s: int | float,
) -> ReadbackVerdict:
    if (
        type(reading) is not Readback
        or not matches_mock_backend(selected, evidence, expected, now=now, max_age_s=max_age_s)
        or not binding_matches(selected, reading.binding)
        or reading.origin is not ReadbackOrigin.MOCK_INDEPENDENT
        or type(action_id) is not str
        or not 1 <= len(action_id) <= 128
        or type(reading.action_id) is not str
        or reading.action_id != action_id
        or not sample_fresh(issued, max_age_s, now)
        or issued.epoch != selected.fence.epoch
        or not sample_fresh(reading.observed, max_age_s, now)
        or reading.observed.seconds <= issued.seconds
        or type(issued_sequence) is not int
        or type(reading.sequence) is not int
        or not 0 <= issued_sequence < reading.sequence <= 2**63 - 1
        or not valid_quantity(selected.endpoint.role, reading.value, evidence.limits)
    ):
        return ReadbackVerdict.UNKNOWN
    return (
        ReadbackVerdict.MOCK_CORROBORATED if reading.value == expected else ReadbackVerdict.MISMATCH
    )


class RestoreVerdict(Enum):
    UNRESOLVED = "unresolved"
    PRESERVE_EXTERNAL = "preserve_external"
    MOCK_RESTORE_CANDIDATE = "mock_restore_candidate"


@dataclass(frozen=True, slots=True)
class ScalarRestoreEvidence:
    original: Quantity
    held: Quantity
    action_id: str
    issued: MonotonicStamp
    issued_sequence: int
    binding: BindingSnapshot


def assess_mock_restore(
    selected: BindingSnapshot,
    evidence: BackendEvidence,
    hold: ScalarRestoreEvidence,
    reading: Readback,
    *,
    now: MonotonicStamp,
    max_age_s: int | float,
) -> RestoreVerdict:
    if type(evidence) is not BackendEvidence or not binding_matches(selected, evidence.binding):
        return RestoreVerdict.UNRESOLVED
    if (
        evidence.writers is Writers.EXTERNAL_OWNER
        and evidence.pairing is Pairing.MOCK_CORROBORATED
        and sample_fresh(evidence.observed, max_age_s, now)
        and evidence.observed.epoch == selected.fence.epoch
    ):
        return RestoreVerdict.PRESERVE_EXTERNAL
    if (
        type(hold) is not ScalarRestoreEvidence
        or not binding_matches(selected, hold.binding)
        or not valid_quantity(selected.endpoint.role, hold.original, evidence.limits)
        or hold.original == hold.held
        or assess_mock_readback(
            selected,
            evidence,
            hold.held,
            hold.action_id,
            hold.issued,
            hold.issued_sequence,
            reading,
            now=now,
            max_age_s=max_age_s,
        )
        is not ReadbackVerdict.MOCK_CORROBORATED
    ):
        return RestoreVerdict.UNRESOLVED
    return RestoreVerdict.MOCK_RESTORE_CANDIDATE
