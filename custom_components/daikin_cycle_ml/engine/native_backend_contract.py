"""Pure qualification of synthetic native backend observations; no I/O."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .native_control_observation import BindingSnapshot, binding_matches
from .native_control_shapes import (
    MonotonicStamp,
    Quantity,
    QuantityLimits,
    ResourceKey,
    Role,
    _header_counter,
    _header_seconds,
    _identifier,
    _stamp_for_epoch,
    _valid_resource,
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


class WriterObserver(Enum):
    """Two independent synthetic observation sources with different semantics."""

    LEGACY_LEDGER = "legacy_ledger"
    EXTERNAL_OWNER = "external_owner"


class WriterFactKind(Enum):
    """Observed conflict types. A quiet source has no facts, not an idle flag."""

    LEGACY_ACTIVE = "legacy_active"
    LEGACY_UNRESOLVED = "legacy_unresolved"
    EXTERNAL_TAKEOVER = "external_takeover"
    UNRESOLVED_FOOTPRINT = "unresolved_footprint"


@dataclass(frozen=True, slots=True)
class WriterWatch:
    identifier: str
    observer: WriterObserver
    latest_sequence: int
    latest_observed: MonotonicStamp
    latest_facts: tuple[WriterFact, ...]


@dataclass(frozen=True, slots=True)
class MockWriterCatalogue:
    """An independently selected complete fixture inventory and capture heads."""

    binding: BindingSnapshot
    catalogue_revision: int
    policy_revision: int
    watches: tuple[WriterWatch, ...]


@dataclass(frozen=True, slots=True)
class WriterFact:
    kind: WriterFactKind
    resource: ResourceKey | None


@dataclass(frozen=True, slots=True)
class MockWriterCapture:
    watch_id: str
    observer: WriterObserver
    binding: BindingSnapshot
    catalogue_revision: int
    policy_revision: int
    sequence: int
    observed: MonotonicStamp
    facts: tuple[WriterFact, ...]


_WRITER_FACT_SOURCE = {
    WriterFactKind.LEGACY_ACTIVE: WriterObserver.LEGACY_LEDGER,
    WriterFactKind.LEGACY_UNRESOLVED: WriterObserver.LEGACY_LEDGER,
    WriterFactKind.EXTERNAL_TAKEOVER: WriterObserver.EXTERNAL_OWNER,
}


def _valid_fact_vector(observer: WriterObserver, facts: tuple[WriterFact, ...]) -> bool:
    """Require the complete source vector in one exact canonical order."""
    if type(facts) is not tuple or len(facts) > 16:
        return False
    last: tuple[str, str, str, str] | None = None
    for fact in facts:
        if type(fact) is not WriterFact or type(fact.kind) is not WriterFactKind:
            return False
        resource = fact.resource
        if fact.kind is WriterFactKind.UNRESOLVED_FOOTPRINT:
            if resource is not None:
                return False
            key = (fact.kind.value, "", "", "")
        else:
            if _WRITER_FACT_SOURCE[fact.kind] is not observer or resource is None or not _valid_resource(resource, 128):
                return False
            key = (fact.kind.value, resource.installation_id, resource.component_id, resource.mutex_group)
        if last is not None and key <= last:
            return False
        last = key
    return True


def _valid_capture(
    selected: MockWriterCatalogue, watch: WriterWatch, capture: MockWriterCapture,
    now: MonotonicStamp, max_age_s: int | float,
) -> bool:
    return (
        type(watch) is WriterWatch and _identifier(watch.identifier, 128)
        and type(watch.observer) is WriterObserver and _header_counter(watch.latest_sequence)
        and type(capture) is MockWriterCapture and type(capture.watch_id) is str
        and capture.watch_id == watch.identifier and capture.observer is watch.observer
        and _header_counter(capture.catalogue_revision) and _header_counter(capture.policy_revision)
        and capture.catalogue_revision == selected.catalogue_revision
        and capture.policy_revision == selected.policy_revision
        and _header_counter(capture.sequence) and capture.sequence == watch.latest_sequence
        and binding_matches(selected.binding, capture.binding)
        and _stamp_for_epoch(watch.latest_observed, selected.binding.fence.epoch)
        and _stamp_for_epoch(capture.observed, selected.binding.fence.epoch)
        and capture.observed == watch.latest_observed
        and sample_fresh(watch.latest_observed, max_age_s, now)
        and _valid_fact_vector(watch.observer, watch.latest_facts)
        and _valid_fact_vector(watch.observer, capture.facts)
        and watch.latest_facts == capture.facts
    )


def derive_mock_writers(
    expected_binding: BindingSnapshot,
    expected_policy_revision: int,
    selected: MockWriterCatalogue | None,
    captures: tuple[MockWriterCapture, ...],
    *,
    now: MonotonicStamp,
    max_age_s: int | float,
) -> Writers:
    """Veto based on complete, independently selected synthetic evidence only.

    The caller must know the fixture catalogue and capture heads independently.
    Empty or idle HA state is not a capture, these shapes do not attest source
    coverage, and a quiet fixture result is not a grant or an installed monitor.
    """
    if (
        type(selected) is not MockWriterCatalogue
        or not binding_matches(expected_binding, selected.binding)
        or not _header_counter(selected.catalogue_revision) or not _header_counter(selected.policy_revision)
        or not _header_counter(expected_policy_revision) or selected.policy_revision != expected_policy_revision
        or type(selected.watches) is not tuple or not 2 <= len(selected.watches) <= 16
        or type(captures) is not tuple or len(captures) != len(selected.watches)
        or not _header_seconds(max_age_s)
        or not _stamp_for_epoch(now, selected.binding.fence.epoch)
    ):
        return Writers.UNKNOWN

    seen: set[str] = set()
    observers: set[WriterObserver] = set()
    conflicts: set[WriterFactKind] = set()
    for watch, capture in zip(selected.watches, captures, strict=True):
        if not _valid_capture(selected, watch, capture, now, max_age_s) or watch.identifier in seen:
            return Writers.UNKNOWN
        seen.add(watch.identifier)
        observers.add(watch.observer)
        for fact in watch.latest_facts:
            if fact.kind is WriterFactKind.UNRESOLVED_FOOTPRINT:
                return Writers.UNKNOWN
            if fact.resource == selected.binding.resource:
                conflicts.add(fact.kind)

    if observers != set(WriterObserver):
        return Writers.UNKNOWN
    if WriterFactKind.EXTERNAL_TAKEOVER in conflicts:
        return Writers.EXTERNAL_OWNER
    if WriterFactKind.LEGACY_UNRESOLVED in conflicts:
        return Writers.LEGACY_UNRESOLVED
    if WriterFactKind.LEGACY_ACTIVE in conflicts:
        return Writers.LEGACY_ACTIVE
    return Writers.MOCK_EXCLUSIVE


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
        # A numeric limit alone omits the independently held enable switch.
        selected.endpoint.role is Role.CAP_VALUE
        or type(hold) is not ScalarRestoreEvidence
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
