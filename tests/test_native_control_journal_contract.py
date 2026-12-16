"""Pure journal receipt validation; these tests do not persist or dispatch."""

from dataclasses import replace
from typing import Any, cast

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    CommitDisposition,
    CommitResult,
    JournalCompare,
    JournalMarker,
    JournalSnapshot,
    ReadDisposition,
    ReadResult,
    commit_status,
    journal_compare_matches,
    read_status,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import BindingSnapshot
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    EndpointRef,
    Fence,
    MonotonicStamp,
    ResourceKey,
    Role,
)

_RESOURCE = ResourceKey("installation", "component", "thermal")
_OTHER = ResourceKey("other-installation", "component", "thermal")
_BINDING = BindingSnapshot(
    _RESOURCE, EndpointRef("fake", "registry", "entry", "device", "main", Role.LWT_ABSOLUTE),
    Fence("process", 1, 2), "a" * 64, 3,
)
_BEFORE = JournalSnapshot(1, "lineage", 4, _BINDING, "action")
_MARKER = JournalMarker(5, MonotonicStamp("process", 10))
_AFTER = replace(_BEFORE, revision=5, marker=_MARKER)
_COMPARE = JournalCompare(_BEFORE, _AFTER)


def test_commit_and_read_are_distinct() -> None:
    assert journal_compare_matches(_COMPARE, _BEFORE)
    assert commit_status(_COMPARE, CommitResult(CommitDisposition.ACKED, _AFTER)) is CommitDisposition.ACKED
    recovered: Any = ReadResult(ReadDisposition.PRESENT, _AFTER)
    assert read_status("lineage", _RESOURCE, recovered) is ReadDisposition.PRESENT
    assert commit_status(_COMPARE, recovered) is CommitDisposition.UNKNOWN
    assert commit_status(_COMPARE, CommitResult(CommitDisposition.UNKNOWN)) is CommitDisposition.UNKNOWN
    assert commit_status(_COMPARE, CommitResult(CommitDisposition.BEFORE_COMMIT_FAILURE)) is (
        CommitDisposition.BEFORE_COMMIT_FAILURE
    )


@pytest.mark.parametrize("snapshot", [
    None, replace(_AFTER, schema_version=True), replace(_AFTER, schema_version=2),
    replace(_AFTER, lineage="bad lineage"), replace(_AFTER, revision=True),
    replace(_AFTER, revision=0), replace(_AFTER, binding=replace(_BINDING, resource=_OTHER)),
    replace(_AFTER, binding=replace(_BINDING, capability_fingerprint="malformed")),
    replace(_AFTER, action_id="x" * 129), replace(_AFTER, marker=cast(JournalMarker, "marker")),
    replace(_AFTER, marker=replace(_MARKER, revision=0)),
    replace(_AFTER, marker=replace(_MARKER, revision=6)),
    replace(_AFTER, marker=replace(_MARKER, revision=False)),
    replace(_AFTER, marker=replace(_MARKER, stamped=MonotonicStamp("old-process", 10))),
    replace(_AFTER, marker=replace(_MARKER, stamped=MonotonicStamp("process", float("inf")))),
    replace(_AFTER, action_id="different-action"),
])
def test_ack_requires_exact_well_formed_snapshot(snapshot: Any) -> None:
    assert commit_status(_COMPARE, CommitResult(CommitDisposition.ACKED, snapshot)) is CommitDisposition.UNKNOWN


@pytest.mark.parametrize("result, expected", [
    (ReadResult(ReadDisposition.MISSING), ReadDisposition.MISSING),
    (ReadResult(ReadDisposition.CORRUPT), ReadDisposition.CORRUPT),
    (ReadResult(ReadDisposition.UNKNOWN), ReadDisposition.UNKNOWN),
    (ReadResult(ReadDisposition.PRESENT), ReadDisposition.UNKNOWN),
    (ReadResult(ReadDisposition.MISSING, _AFTER), ReadDisposition.UNKNOWN),
    (ReadResult(ReadDisposition.CORRUPT, _AFTER), ReadDisposition.UNKNOWN),
    (ReadResult(cast(ReadDisposition, "present"), _AFTER), ReadDisposition.UNKNOWN),
    (ReadResult(ReadDisposition.PRESENT, replace(_AFTER, schema_version=2)), ReadDisposition.UNKNOWN),
    (ReadResult(ReadDisposition.PRESENT, replace(_AFTER, lineage="elsewhere")), ReadDisposition.UNKNOWN),
    (ReadResult(ReadDisposition.PRESENT, replace(_AFTER, binding=replace(_BINDING, resource=_OTHER))),
     ReadDisposition.UNKNOWN),
    (CommitResult(CommitDisposition.ACKED, _AFTER), ReadDisposition.UNKNOWN),
])
def test_read_classification_is_scoped(result: Any, expected: ReadDisposition) -> None:
    assert read_status("lineage", _RESOURCE, result) is expected


def test_bad_expected_scope() -> None:
    result = ReadResult(ReadDisposition.PRESENT, _AFTER)
    assert read_status("", _RESOURCE, result) is ReadDisposition.UNKNOWN
    assert read_status("lineage", replace(_RESOURCE, mutex_group=""), result) is ReadDisposition.UNKNOWN


@pytest.mark.parametrize("before, after, actual", [
    (replace(_BEFORE, schema_version=2), _AFTER, _BEFORE),
    (_BEFORE, replace(_AFTER, schema_version=2), _BEFORE),
    (_BEFORE, _AFTER, replace(_BEFORE, schema_version=2)),
    (_BEFORE, _AFTER, replace(_BEFORE, revision=3)),
    (_BEFORE, replace(_AFTER, revision=6), _BEFORE),
    (_BEFORE, replace(_AFTER, lineage="other-lineage"), _BEFORE),
    (_BEFORE, replace(_AFTER, binding=replace(_BINDING, resource=_OTHER)), _BEFORE),
    (_BEFORE, replace(_AFTER, binding=replace(_BINDING, endpoint=replace(_BINDING.endpoint, channel="alternate"))),
     _BEFORE),
    (_BEFORE, replace(_AFTER, binding=replace(_BINDING, fence=replace(_BINDING.fence, generation=2))), _BEFORE),
    (_BEFORE, replace(_AFTER, action_id="another"), _BEFORE),
    (_BEFORE, replace(_AFTER, marker=replace(_MARKER, revision=4)), _BEFORE),
    (_AFTER, replace(_AFTER, revision=6, marker=None), _AFTER),
    (_AFTER, replace(_AFTER, revision=6, marker=replace(_MARKER, stamped=MonotonicStamp("process", 11))), _AFTER),
])
def test_compare_rejects_stale_malformed_or_swapped_claims(
    before: JournalSnapshot, after: JournalSnapshot, actual: JournalSnapshot,
) -> None:
    assert not journal_compare_matches(JournalCompare(before, after), actual)


def test_later_claim_update_keeps_original_marker() -> None:
    latest = replace(_AFTER, revision=6)
    assert journal_compare_matches(JournalCompare(_AFTER, latest), _AFTER)
    assert latest.marker == _MARKER and latest.revision != _MARKER.revision


def test_malformed_compare_and_before_failure_receipt() -> None:
    malformed: Any = None
    assert not journal_compare_matches(malformed, _BEFORE)
    assert commit_status(malformed, CommitResult(CommitDisposition.UNKNOWN)) is CommitDisposition.UNKNOWN
    result = CommitResult(CommitDisposition.BEFORE_COMMIT_FAILURE, _AFTER)
    assert commit_status(_COMPARE, result) is CommitDisposition.UNKNOWN
