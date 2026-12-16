"""Pure journal receipt shapes; no storage, authority, or dispatch."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .native_control_observation import BindingSnapshot, binding_matches
from .native_control_shapes import (
    _MAX_HEADER_IDENTIFIER,
    MonotonicStamp,
    ResourceKey,
    _header_counter,
    _identifier,
    _stamp_for_epoch,
    _valid_resource,
)

JOURNAL_SCHEMA_VERSION = 1


class CommitDisposition(Enum):
    """What the authoritative adapter knows about this specific compare-and-commit."""

    ACKED = "acked"
    BEFORE_COMMIT_FAILURE = "before_commit_failure"
    UNKNOWN = "unknown"


class ReadDisposition(Enum):
    """Read results do not authorize bootstrap or replay."""

    PRESENT = "present"
    MISSING = "missing"
    CORRUPT = "corrupt"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class JournalMarker:
    """Creation revision and process clock stamp, not the current CAS revision."""

    revision: int
    stamped: MonotonicStamp


@dataclass(frozen=True, slots=True)
class JournalSnapshot:
    """Exact revision and binding projection of a single authoritative resource claim.

    The journal generation identifier is independent of the process clock epoch.
    This is not a storage schema for claims, credentials, or complete action rows.
    """

    schema_version: int
    lineage: str
    revision: int
    binding: BindingSnapshot
    action_id: str
    marker: JournalMarker | None = None


@dataclass(frozen=True, slots=True)
class JournalCompare:
    """Selected same-claim update against an exact current snapshot."""

    before: JournalSnapshot
    after: JournalSnapshot


@dataclass(frozen=True, slots=True)
class CommitResult:
    """Immutable disposition returned directly by the committing adapter.

    An ACK echoes the exact committed snapshot. BEFORE_COMMIT_FAILURE means the
    adapter independently established this operation made no durable mutation.
    A timeout, missing acknowledgement, or read-after-error cannot supply it.
    """

    disposition: CommitDisposition
    committed: JournalSnapshot | None = None


@dataclass(frozen=True, slots=True)
class ReadResult:
    """Authoritative read projection, distinct from a commit acknowledgement."""

    disposition: ReadDisposition
    snapshot: JournalSnapshot | None = None


def _valid_snapshot(snapshot: JournalSnapshot) -> bool:
    if (
        type(snapshot) is not JournalSnapshot
        or type(snapshot.schema_version) is not int
        or snapshot.schema_version != JOURNAL_SCHEMA_VERSION
        or not _identifier(snapshot.lineage, _MAX_HEADER_IDENTIFIER)
        or not _header_counter(snapshot.revision)
        or snapshot.revision == 0
        or not binding_matches(snapshot.binding, snapshot.binding)
        or not _identifier(snapshot.action_id, _MAX_HEADER_IDENTIFIER)
    ):
        return False

    marker = snapshot.marker
    return marker is None or (
        type(marker) is JournalMarker
        and _header_counter(marker.revision)
        and 0 < marker.revision <= snapshot.revision
        and _stamp_for_epoch(marker.stamped, snapshot.binding.fence.epoch)
    )


def journal_compare_matches(
    selected: JournalCompare, authoritative_before: JournalSnapshot,
) -> bool:
    """Validate an exact next-revision update, not claims, policy, or durability."""
    if (
        type(selected) is not JournalCompare
        or not _valid_snapshot(selected.before)
        or not _valid_snapshot(selected.after)
        or not _valid_snapshot(authoritative_before)
    ):
        return False

    before, after = selected.before, selected.after
    return (
        before == authoritative_before
        and after.revision == before.revision + 1
        and after.lineage == before.lineage
        and after.binding == before.binding
        and after.action_id == before.action_id
        and (
            after.marker == before.marker
            or (
                before.marker is None
                and after.marker is not None
                and after.marker.revision == after.revision
            )
        )
    )


def commit_status(selected: JournalCompare, result: CommitResult) -> CommitDisposition:
    """Validate an adapter receipt against the selected write, never a recovered read."""
    if type(selected) is not JournalCompare or not journal_compare_matches(selected, selected.before):
        return CommitDisposition.UNKNOWN
    if type(result) is not CommitResult:
        return CommitDisposition.UNKNOWN
    if result.disposition is CommitDisposition.ACKED:
        if result.committed is not None and _valid_snapshot(result.committed) and result.committed == selected.after:
            return CommitDisposition.ACKED
    elif result.disposition is CommitDisposition.BEFORE_COMMIT_FAILURE and result.committed is None:
        return CommitDisposition.BEFORE_COMMIT_FAILURE
    return CommitDisposition.UNKNOWN


def read_status(lineage: str, resource: ResourceKey, result: ReadResult) -> ReadDisposition:
    """Classify a scoped read. No read, including PRESENT, recreates a permit."""
    if (
        not _identifier(lineage, _MAX_HEADER_IDENTIFIER)
        or not _valid_resource(resource, _MAX_HEADER_IDENTIFIER)
        or type(result) is not ReadResult
    ):
        return ReadDisposition.UNKNOWN

    if result.disposition is ReadDisposition.PRESENT:
        snapshot = result.snapshot
        if (
            snapshot is not None
            and _valid_snapshot(snapshot)
            and snapshot.lineage == lineage
            and snapshot.binding.resource == resource
        ):
            return ReadDisposition.PRESENT
    elif (
        (result.disposition is ReadDisposition.MISSING or result.disposition is ReadDisposition.CORRUPT)
        and result.snapshot is None
    ):
        return result.disposition
    return ReadDisposition.UNKNOWN
