"""One existing fixture codec with independently witnessed cold lineage."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    CommitDisposition, CommitResult, JournalCompare, JournalMarker, ReadDisposition, ReadResult, commit_status,
    read_status,
)
from tests.native_mock_journal import FakeReservationStore, Fault, Result
from tests.native_mock_journal_file import FixtureUnavailable, ScopedEnrollment, SnapshotFile
from tests.test_1087_native_mock_journal import ACQUISITION, AUTHORITY, BINDING, MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE


def _fingerprint(directory: Path) -> dict[str, tuple[bytes, int]]:
    return {str(path.relative_to(directory)): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in directory.rglob("*") if path.is_file()}


def _inspect(directory: Path, enrollment: ScopedEnrollment) -> ReadResult:
    return SnapshotFile.inspect_scoped(directory, enrollment, ACTION.owner.resource, ACTION.action_id)


def _enrolled(directory: Path, phase: str = "marker") -> ScopedEnrollment:
    lease, enrollment = SnapshotFile.enroll_scoped_pristine(directory, BASE)
    with lease:
        fixture = FakeReservationStore(BASE, authority=AUTHORITY, persistence=lease)
        assert _inspect(directory, enrollment) == ReadResult(ReadDisposition.UNKNOWN)
        assert fixture.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
        if phase == "marker":
            assert fixture.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
            assert fixture.with_correlated_dispatch_risk(
                ACTION, 2, ACQUISITION, lambda *_: pytest.fail("lost marker ACK must not admit"),
            ) == (Result.DENIED, None)
        elif phase == "unbound":
            assert fixture.mark_dispatch_risk(ACTION, MARK)[0] is Result.DISPATCH_RISK
    return enrollment


def test_after_physical_close_inspection_projects_decoded_lineage_and_never_acks(tmp_path: Path) -> None:
    enrollment = _enrolled(tmp_path)
    before = _fingerprint(tmp_path)
    # Child receives the witness retained from enrollment, not read from the volume.
    child = """
import json
import sys
from pathlib import Path
from tests.native_mock_journal_file import ScopedEnrollment, SnapshotFile
from tests.test_nc0_fake_reservation import ACTION
result = SnapshotFile.inspect_scoped(
    Path(sys.argv[1]), ScopedEnrollment(sys.argv[2]), ACTION.owner.resource, ACTION.action_id,
)
assert result.snapshot is not None
print(json.dumps([result.disposition.value, result.snapshot.lineage, result.snapshot.revision]))
"""
    got = subprocess.check_output(
        [sys.executable, "-c", child, str(tmp_path), enrollment.lineage], timeout=15,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, text=True,
    )
    assert json.loads(got) == ["present", enrollment.lineage, 2]
    observed = _inspect(tmp_path, enrollment)
    assert read_status(enrollment.lineage, ACTION.owner.resource, observed) is ReadDisposition.PRESENT
    pic = observed.snapshot
    assert pic is not None and pic.lineage == enrollment.lineage
    assert pic.binding == BINDING and pic.action_id == ACTION.action_id
    assert pic.marker == JournalMarker(2, MARK_SCOPE.now)
    transition = JournalCompare(replace(pic, revision=1, marker=None), pic)
    assert commit_status(transition, cast(CommitResult, observed)) is CommitDisposition.UNKNOWN
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)
    with pytest.raises(FixtureUnavailable, match="unused slot"):
        SnapshotFile.enroll_scoped_pristine(tmp_path, BASE)
    assert _fingerprint(tmp_path) == before


def test_same_resource_same_action_foreign_valid_body_or_origin_is_not_local(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    local, foreign = _enrolled(a), _enrolled(b)
    assert local != foreign
    assert _inspect(b, foreign).disposition is ReadDisposition.PRESENT
    body, origin = "mock-journal.json", "mock-journal.initialized"
    (a / body).write_bytes((b / body).read_bytes())
    before = _fingerprint(a)
    assert _inspect(a, local) == ReadResult(ReadDisposition.UNKNOWN)
    assert _inspect(a, foreign) == ReadResult(ReadDisposition.UNKNOWN)
    assert _fingerprint(a) == before
    # Even coherent foreign bytes and their marker cannot replace the anchor.
    (a / origin).write_bytes((b / origin).read_bytes())
    before = _fingerprint(a)
    assert _inspect(a, local) == ReadResult(ReadDisposition.UNKNOWN)
    assert _fingerprint(a) == before


@pytest.mark.parametrize(("damage", "expected"), [  # type: ignore[untyped-decorator]
    ("legacy-format", ReadDisposition.UNKNOWN), ("future-format", ReadDisposition.UNKNOWN),
    ("bad-digest", ReadDisposition.CORRUPT), ("overflow", ReadDisposition.CORRUPT),
    ("missing-data", ReadDisposition.MISSING), ("missing-origin", ReadDisposition.UNKNOWN),
    ("missing-lock", ReadDisposition.UNKNOWN),
])
def test_bad_unknown_or_missing_known_fixture_is_not_rewritten(
    tmp_path: Path, damage: str, expected: ReadDisposition,
) -> None:
    enrollment = _enrolled(tmp_path)
    body = tmp_path / "mock-journal.json"
    if damage == "missing-data":
        body.unlink()
    elif damage == "missing-origin":
        (tmp_path / "mock-journal.initialized").unlink()
    elif damage == "missing-lock":
        (tmp_path / "mock-journal.lock").unlink()
    elif damage == "overflow":
        body.write_bytes(b"x" * (256 * 1024 + 1))
    elif damage == "legacy-format":
        legacy = tmp_path / "legacy"
        legacy.mkdir()
        with SnapshotFile.create_pristine(legacy, BASE) as lease:
            body.write_bytes(lease.path.read_bytes())
        assert _inspect(legacy, enrollment) == ReadResult(ReadDisposition.UNKNOWN)
    else:
        envelope = json.loads(body.read_bytes())
        if damage == "future-format":
            envelope["version"] = 3
        else:
            envelope["sha256"] = "0" * 64
        body.write_text(json.dumps(envelope, sort_keys=True, separators=(",", ":")))
    before = _fingerprint(tmp_path)
    assert _inspect(tmp_path, enrollment) == ReadResult(expected)
    assert _fingerprint(tmp_path) == before


@pytest.mark.parametrize("phase", ["prepared", "unbound", "marker"])  # type: ignore[untyped-decorator]
def test_claim_label_without_exact_persisted_binding_is_not_a_scoped_observation(
    tmp_path: Path, phase: str,
) -> None:
    enrollment = _enrolled(tmp_path, phase)
    before = _fingerprint(tmp_path)
    if phase == "marker":
        sibling = replace(ACTION.owner.resource, component_id="same-apparent-tank-not-same-resource")
        assert SnapshotFile.inspect_scoped(tmp_path, enrollment, sibling, ACTION.action_id) == ReadResult(ReadDisposition.UNKNOWN)
        assert SnapshotFile.inspect_scoped(
            tmp_path, enrollment, ACTION.owner.resource, "other-claim",
        ) == ReadResult(ReadDisposition.UNKNOWN)
        assert _inspect(tmp_path, ScopedEnrollment("not-an-enrolled-id")) == ReadResult(ReadDisposition.UNKNOWN)
    else:
        assert _inspect(tmp_path, enrollment) == ReadResult(ReadDisposition.UNKNOWN)
    assert _fingerprint(tmp_path) == before


def test_inspection_never_initializes_a_missing_slot(tmp_path: Path) -> None:
    known = tmp_path / "known"
    empty = tmp_path / "empty"
    known.mkdir()
    empty.mkdir()
    enrollment = _enrolled(known)
    assert _inspect(empty, enrollment) == ReadResult(ReadDisposition.UNKNOWN)
    assert not list(empty.iterdir())
