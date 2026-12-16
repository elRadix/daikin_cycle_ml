"""Read-only pending shape derived only from the scoped mock journal."""

from __future__ import annotations

import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    JOURNAL_SCHEMA_VERSION, JournalMarker, JournalSnapshot, ReadDisposition, ReadResult,
)
from tests.native_mock_journal import FakeReservationStore, Fault, PersistStatus, Phase, Result
from tests.native_mock_journal_file import (
    PendingActClaim, PendingAdmission, PendingAskClaim, ScopedEnrollment, ScopedPendingRow, SnapshotFile,
)
from tests.test_1087_native_mock_journal import (
    ACQUISITION, ACT, ACT_AUTH, ACT_EVENT, ACT_GATE, BINDING, EVENT, HELD_READ, MARK, MARK_SCOPE, READING, RESTORE,
    RESTORE_AUTH, RESTORE_SELECTION, SETTLE,
)
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE


def _pending(directory: Path, enrollment: ScopedEnrollment) -> ScopedPendingRow | None:
    return SnapshotFile.inspect_scoped_pending(directory, enrollment, ACTION.owner.resource, ACTION.action_id)


def _fingerprint(directory: Path) -> dict[str, tuple[bytes, int]]:
    return {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in directory.iterdir()}


def _enrolled(directory: Path, lifecycle: str) -> ScopedEnrollment:
    lease, enrollment = SnapshotFile.enroll_scoped_pristine(directory, BASE)
    with lease:
        fixture = FakeReservationStore(BASE, authority=RESTORE_AUTH, persistence=lease)
        assert fixture.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
        if lifecycle == "prepared":
            return enrollment
        if lifecycle == "unbound":
            assert fixture.mark_dispatch_risk(ACTION, MARK)[0] is Result.DISPATCH_RISK
            return enrollment
        if lifecycle == "risk":
            assert fixture.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
            assert fixture.with_correlated_dispatch_risk(
                ACTION, 2, ACQUISITION, lambda *_: pytest.fail("lost marker ACK must not admit"),
            ) == (Result.DENIED, None)
            return enrollment
        assert fixture.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE)[0] is Result.DISPATCH_RISK
        if lifecycle == "unresolved-risk":
            assert fixture.record_correlated_outcome(ACTION, 2, SETTLE, None)[0] is Result.UNRESOLVED
            return enrollment
        assert fixture.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, lambda *_: EVENT)[0] is Result.ADMITTED
        assert _pending(directory, enrollment) is None  # The live writer still owns the lease.
        if lifecycle == "admitted":
            return enrollment
        if lifecycle == "owner-change":
            old = fixture.snapshot
            changed = replace(ACTION.owner, principal_scope="another-actual-current-owner")
            updated = replace(old, revision=old.revision + 1, current_owners=(changed,))
            assert lease.save(old, updated, Fault.NONE) is PersistStatus.COMMITTED
            return enrollment
        if lifecycle == "unresolved-admission":
            assert fixture.record_correlated_outcome(ACTION, 3, SETTLE, None)[0] is Result.UNRESOLVED
            return enrollment
        assert fixture.record_correlated_outcome(ACTION, 3, SETTLE, READING)[0] is Result.CONFIRMED
        if lifecycle == "restore-prepared":
            assert fixture.prepare_typed_restore(RESTORE, RESTORE_SELECTION, HELD_READ)[0] is Result.RESTORE_PREPARED
    return enrollment


@pytest.mark.parametrize("lifecycle", ["risk", "admitted"])  # type: ignore[untyped-decorator]
def test_only_persisted_pending_facts_are_projected(tmp_path: Path, lifecycle: str) -> None:
    enrollment = _enrolled(tmp_path, lifecycle)
    before = _fingerprint(tmp_path)
    admitted = lifecycle == "admitted"
    expected = JournalSnapshot(
        JOURNAL_SCHEMA_VERSION, enrollment.lineage, 3 if admitted else 2, BINDING,
        ACTION.action_id, JournalMarker(2, MARK_SCOPE.now),
    )
    pending = _pending(tmp_path, enrollment)
    assert ACTION.nonce is not None
    assert ACTION.nonce not in repr(pending)
    assert pending == ScopedPendingRow(
        expected, Phase.ADMITTED if admitted else Phase.DISPATCH_RISK, ACTION.fingerprint, ACTION.owner,
        ACTION.original, ACTION.wanted, MARK_SCOPE.limits, MARK.expires_at,
        PendingAdmission(EVENT.admission_id, EVENT.sequence, EVENT.observed) if admitted else None,
        PendingAskClaim(ACTION.nonce),
    )
    assert SnapshotFile.inspect_scoped(
        tmp_path, enrollment, ACTION.owner.resource, ACTION.action_id,
    ) == ReadResult(ReadDisposition.PRESENT, expected)
    assert _fingerprint(tmp_path) == before


@pytest.mark.parametrize("lifecycle", [  # type: ignore[untyped-decorator]
    "prepared", "unbound", "owner-change", "unresolved-risk", "unresolved-admission", "confirmed", "restore-prepared",
])
def test_no_projection_does_not_mean_no_unresolved_obligation(tmp_path: Path, lifecycle: str) -> None:
    enrollment = _enrolled(tmp_path, lifecycle)
    before = _fingerprint(tmp_path)
    assert _pending(tmp_path, enrollment) is None
    ordinary = SnapshotFile.inspect_scoped(tmp_path, enrollment, ACTION.owner.resource, ACTION.action_id)
    if lifecycle in {"confirmed", "restore-prepared", "unresolved-risk", "unresolved-admission"}:
        assert ordinary.disposition is ReadDisposition.PRESENT
    else:
        assert ordinary.disposition is ReadDisposition.UNKNOWN
    assert _fingerprint(tmp_path) == before


def test_foreign_lineage_and_valid_checksum_on_inconsistent_event_do_not_project(tmp_path: Path) -> None:
    local = tmp_path / "local"
    foreign = tmp_path / "foreign"
    local.mkdir()
    foreign.mkdir()
    local_enrollment = _enrolled(local, "admitted")
    foreign_enrollment = _enrolled(foreign, "admitted")
    baseline = _fingerprint(foreign)
    assert _pending(foreign, local_enrollment) is None and _pending(foreign, foreign_enrollment) is not None
    assert _fingerprint(foreign) == baseline and local_enrollment != foreign_enrollment
    body = local / "mock-journal.json"
    changed = json.loads(body.read_bytes())
    changed["snapshot"]["rows"][0]["admission"]["observed"]["epoch"] = "different-event-epoch"
    del changed["sha256"]
    canonical = json.dumps(changed, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    changed["sha256"] = sha256(canonical).hexdigest()
    body.write_text(json.dumps(changed, sort_keys=True, separators=(",", ":"), allow_nan=False))
    wrong = _fingerprint(local)
    assert _pending(local, local_enrollment) is None
    assert SnapshotFile.inspect_scoped(
        local, local_enrollment, ACTION.owner.resource, ACTION.action_id,
    ) == ReadResult(ReadDisposition.CORRUPT)
    assert _fingerprint(local) == wrong


@pytest.mark.parametrize("admitted", [False, True])  # type: ignore[untyped-decorator]
def test_act_pending_claim_is_exact_typed_persisted_key_not_ask(tmp_path: Path, admitted: bool) -> None:
    lease, enrollment = SnapshotFile.enroll_scoped_pristine(tmp_path, BASE)
    with lease:
        fixture = FakeReservationStore(BASE, authority=replace(ACT_AUTH, admissions=(ACT_EVENT,)), persistence=lease)
        assert fixture.reserve_act(ACT, ACT_GATE)[0] is Result.PREPARED
        assert fixture.mark_act_dispatch_risk(
            ACT, replace(ACT_GATE, expected_revision=1), MARK_SCOPE,
        )[0] is Result.DISPATCH_RISK
        if admitted:
            assert fixture.with_correlated_dispatch_risk(ACT, 2, ACQUISITION, lambda *_: ACT_EVENT)[0] is Result.ADMITTED
        assert ACT.act_key is not None
        assert fixture.snapshot.act_claims == {ACT.act_key} and not fixture.snapshot.claims
    before = _fingerprint(tmp_path)
    projection = SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ACT.owner.resource, ACT.action_id)
    assert projection is not None and projection.claim == PendingActClaim(ACT.act_key)
    assert projection.action_fingerprint == ACTION.fingerprint  # Opaque fingerprint alone identifies no claim.
    assert projection.admission == (
        PendingAdmission(ACT_EVENT.admission_id, ACT_EVENT.sequence, ACT_EVENT.observed) if admitted else None
    )
    assert _fingerprint(tmp_path) == before
