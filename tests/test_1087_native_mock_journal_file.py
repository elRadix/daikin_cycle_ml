"""Fresh-process and cutpoint proof using a temporary fake journal file only."""

from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys

import pytest
from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import CommitDisposition
from custom_components.daikin_cycle_ml.storage import native_control_snapshot_io as snapshot_io

from tests.native_mock_journal import FakeReservationStore, Fault, Phase, RestorePhase, Result
from tests.native_mock_journal_file import FixtureUnavailable, SIZE_LIMIT, SnapshotFile
from tests.test_1087_native_mock_journal import (
    ACQUISITION, ACT, ACT_AUTH, ACT_GATE, AUTHORITY, EVENT, HELD_READ, MARK, MARK_SCOPE, READING, RESTORE,
    RESTORE_AUTH, RESTORE_EVENT, RESTORE_FINAL_HELD, RESTORE_FINAL_SCOPE, RESTORE_MARK_HELD, RESTORE_MARK_SCOPE,
    RESTORE_SELECTION, RESTORE_SETTLE_SCOPE, RESTORED, SETTLE,
)
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE, OWNER


def reopen_in_fresh_process(path: Path) -> str:
    code = """
import sys
from pathlib import Path
from tests.native_mock_journal import FakeReservationStore
from tests.native_mock_journal_file import SnapshotFile
from tests.test_nc0_fake_reservation import ACTION
from tests.test_1087_native_mock_journal import ACT
lease, snap = SnapshotFile.reopen_expected(Path(sys.argv[1]))
with lease:
    journal = FakeReservationStore(snap, persistence=lease)
    row = journal.read_exact(ACTION) or journal.read_exact(ACT)
    print(snap.revision, row.phase.name if row else 'EMPTY',
          row.restore.phase.name if row and row.restore else 'NO_RESTORE',
          len(snap.claims), len(snap.act_claims), len(snap.in_flight))
"""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.check_output([sys.executable, "-c", code, str(path)], env=env, text=True, timeout=15).strip()


def test_explicit_origin_lease_and_known_missing_are_not_pristine(tmp_path):
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        assert lease.current(BASE)
        with pytest.raises(FixtureUnavailable, match="already has a writer"):
            SnapshotFile.reopen_expected(tmp_path)
    assert reopen_in_fresh_process(tmp_path) == "0 EMPTY NO_RESTORE 0 0 0"
    lease.path.unlink()
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)
    with pytest.raises(FileExistsError):
        SnapshotFile.create_pristine(tmp_path, BASE)


def test_failed_replace_and_lost_marker_ack_survive_fresh_process(tmp_path):
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        journal = FakeReservationStore(BASE, authority=AUTHORITY, persistence=lease)
        before = lease.path.read_bytes()
        assert journal.reserve(ACTION, ELIGIBLE, Fault.BEFORE_COMMIT) == (Result.BEFORE_COMMIT_FAILURE, None)
        assert before == lease.path.read_bytes()
        assert journal.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
    assert reopen_in_fresh_process(tmp_path) == "1 PREPARED NO_RESTORE 1 0 1"
    lease, snap = SnapshotFile.reopen_expected(tmp_path)
    with lease:
        journal = FakeReservationStore(snap, authority=AUTHORITY, persistence=lease)
        assert journal.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
        assert journal.with_correlated_dispatch_risk(
            ACTION, 2, ACQUISITION, lambda *_: pytest.fail("lost marker acknowledgment must not invoke"),
        ) == (Result.DENIED, None)
    assert reopen_in_fresh_process(tmp_path) == "2 DISPATCH_RISK NO_RESTORE 1 0 1"
    lease, snap = SnapshotFile.reopen_expected(tmp_path)
    with lease:
        journal = FakeReservationStore(snap, authority=AUTHORITY, persistence=lease)
        assert journal.with_correlated_dispatch_risk(
            ACTION, 2, ACQUISITION, lambda *_: pytest.fail("reopened marker must not invoke"),
        ) == (Result.DENIED, None)


def test_durable_marker_precedes_mock_invocation_and_restore_proof_releases(tmp_path):
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        journal = FakeReservationStore(BASE, authority=RESTORE_AUTH, persistence=lease)
        assert journal.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
        assert journal.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE)[0] is Result.DISPATCH_RISK

        def invoke(snapshot, _row):
            assert lease.current(snapshot)
            assert snapshot.rows[0].phase is Phase.DISPATCH_RISK
            return EVENT

        assert journal.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, invoke)[0] is Result.ADMITTED
    assert reopen_in_fresh_process(tmp_path) == "3 ADMITTED NO_RESTORE 1 0 1"
    lease, snap = SnapshotFile.reopen_expected(tmp_path)
    with lease:
        journal = FakeReservationStore(snap, authority=RESTORE_AUTH, persistence=lease)
        assert journal.record_correlated_outcome(ACTION, 3, SETTLE, READING)[0] is Result.CONFIRMED
        assert journal.prepare_typed_restore(RESTORE, RESTORE_SELECTION, HELD_READ)[0] is Result.RESTORE_PREPARED
        assert journal.mark_restore_risk(ACTION, 5, RESTORE_MARK_SCOPE, RESTORE_MARK_HELD)[0] is Result.RESTORE_RISK

        def restore(snapshot, _row, action):
            assert lease.current(snapshot) and action == RESTORE_EVENT.action
            assert snapshot.rows[0].restore.phase is RestorePhase.RISK
            return RESTORE_EVENT

        assert journal.with_current_restore_risk(
            ACTION, 6, RESTORE_FINAL_SCOPE, RESTORE_FINAL_HELD, restore,
        )[0] is Result.RESTORE_ADMITTED
        assert journal.settle_restore(ACTION, 7, RESTORE_SETTLE_SCOPE, RESTORED, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
    assert reopen_in_fresh_process(tmp_path) == "8 CONFIRMED RELEASED 2 0 0"


def test_act_claim_from_file_remains_separate_and_no_recovered_permit(tmp_path):
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        journal = FakeReservationStore(BASE, authority=ACT_AUTH, persistence=lease)
        assert journal.reserve_act(ACT, ACT_GATE, Fault.LOSE_ACK) == (Result.UNKNOWN, None)
    assert reopen_in_fresh_process(tmp_path) == "1 PREPARED NO_RESTORE 0 1 1"
    lease, snap = SnapshotFile.reopen_expected(tmp_path)
    with lease:
        journal = FakeReservationStore(snap, authority=ACT_AUTH, persistence=lease)
        assert journal.read_exact(ACT).act_selection == ACT_GATE.selection
        assert journal.snapshot.act_claims == {ACT.act_key}
        assert journal.snapshot.in_flight == {OWNER.resource}


@pytest.mark.parametrize("data", [b"{", b'{"version":2}', b"x" * (SIZE_LIMIT + 1)])
def test_corrupt_or_overbound_file_is_not_accepted(tmp_path, data):
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        path = lease.path
    path.write_bytes(data)
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)


def test_stale_backing_file_revokes_volatile_permit(tmp_path):
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        journal = FakeReservationStore(BASE, authority=AUTHORITY, persistence=lease)
        assert journal.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
        assert journal.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE)[0] is Result.DISPATCH_RISK
        saved = lease.path.read_bytes()
        lease.path.write_bytes(b"corrupt")
        assert journal.with_correlated_dispatch_risk(
            ACTION, 2, ACQUISITION, lambda *_: pytest.fail("corrupt backing file must fence"),
        ) == (Result.DENIED, None)
        lease.path.write_bytes(saved)
        assert journal.with_correlated_dispatch_risk(
            ACTION, 2, ACQUISITION, lambda *_: pytest.fail("a poisoned lease must stay fenced"),
        ) == (Result.DENIED, None)


def test_uncertain_after_replace_never_grants_live_marker_permit(tmp_path, monkeypatch):
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        journal = FakeReservationStore(BASE, authority=AUTHORITY, persistence=lease)
        assert journal.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED

        def uncertain(_directory):
            raise OSError("injected post-replace failure")

        monkeypatch.setattr(snapshot_io, "sync_directory", uncertain)
        assert journal.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE) == (Result.UNKNOWN, None)
        assert journal.read_exact(ACTION) is None
        assert journal.with_correlated_dispatch_risk(
            ACTION, 2, ACQUISITION, lambda *_: pytest.fail("uncertain durability must fence"),
        ) == (Result.DENIED, None)
    assert reopen_in_fresh_process(tmp_path) == "2 DISPATCH_RISK NO_RESTORE 1 0 1"


def test_closed_or_corrupt_fixture_never_reports_current_row(tmp_path):
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        journal = FakeReservationStore(BASE, persistence=lease)
        assert journal.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
        assert journal.read_exact(ACTION) is not None
        lease.path.unlink()
        assert journal.read_exact(ACTION) is None
    lease.close()
    assert journal.read_exact(ACTION) is None


def test_pristine_marker_and_invalid_ledger_bounds_fail_closed(tmp_path):
    with pytest.raises(FixtureUnavailable, match="unused slot"):
        SnapshotFile.create_pristine(tmp_path, replace(BASE, revision=1))
    with pytest.raises(FixtureUnavailable, match="unknown fixture lineage"):
        SnapshotFile.create_pristine(tmp_path, replace(BASE, capacity=65))
    with SnapshotFile.create_pristine(tmp_path, BASE):
        pass
    with pytest.raises(FixtureUnavailable, match="unused slot"):
        SnapshotFile.create_pristine(tmp_path, BASE)
    (tmp_path / "mock-journal.initialized").write_bytes(b"corrupt")
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)


def test_typed_reopen_rejects_malformed_shapes_duplicates_and_checksum(tmp_path):
    import json
    from tests.native_mock_journal_file import _json
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        journal = FakeReservationStore(BASE, persistence=lease)
        assert journal.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
        path = lease.path
    raw = path.read_bytes()
    for change in (
        lambda body: body["snapshot"]["rows"][0]["action"].update(nonce=["wrong type"]),
        lambda body: body["snapshot"].update(claims="not a list"),
        lambda body: body["snapshot"].update(claims=[ACTION.nonce, ACTION.nonce]),
        lambda body: body["snapshot"]["rows"][0].update(phase="NOT_A_PHASE"),
        lambda body: body.update(sha256="wrong"),
    ):
        body = json.loads(raw)
        change(body)
        path.write_bytes(_json(body))
        with pytest.raises(FixtureUnavailable, match="known fixture"):
            SnapshotFile.reopen_expected(tmp_path)


def test_file_commit_refuses_bad_revision_or_invalid_next_claims(tmp_path):
    from tests.native_mock_journal import PersistStatus
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        assert lease.save(BASE, replace(BASE, revision=3), Fault.NONE) is PersistStatus.UNKNOWN
        assert lease.save(
            BASE, replace(BASE, revision=1, claims=frozenset({"unbound"})), Fault.NONE,
        ) is PersistStatus.REFUSED_BEFORE_COMMIT
        assert lease.current(BASE)


def test_fixture_typed_encoder_rejects_unknown_objects_and_byte_bound(monkeypatch):
    from tests import native_mock_journal_file as file_module
    with pytest.raises(FixtureUnavailable, match="unknown fixture field"):
        file_module._encode(object())
    monkeypatch.setattr(file_module, "SIZE_LIMIT", 4)
    with pytest.raises(FixtureUnavailable, match="byte bound"):
        file_module._pack(BASE)


def test_failed_initial_file_replace_still_reserves_known_origin(tmp_path, monkeypatch):
    from tests.native_mock_journal import PersistStatus
    monkeypatch.setattr(SnapshotFile, "_replace", lambda *_: PersistStatus.REFUSED_BEFORE_COMMIT)
    with pytest.raises(FixtureUnavailable, match="initialization uncertain"):
        SnapshotFile.create_pristine(tmp_path, BASE)
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)


def test_temporary_cleanup_failure_poisons_fixture_instead_of_granting_a_handoff(tmp_path, monkeypatch):
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        journal = FakeReservationStore(BASE, authority=AUTHORITY, persistence=lease)
        assert journal.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
        unlink = Path.unlink

        def failed_cleanup(path, **kwargs):
            if path.name.startswith(".mock-journal-"):
                raise OSError("injected fixture cleanup failure")
            return unlink(path, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", failed_cleanup)
            assert journal.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE)[0] is Result.DISPATCH_RISK
        assert journal.read_exact(ACTION) is None
        assert journal.with_correlated_dispatch_risk(
            ACTION, 2, ACQUISITION, lambda *_: pytest.fail("poisoned lease must fence"),
        ) == (Result.DENIED, None)


@pytest.mark.parametrize("origin", [None, b"wrong version", b"nc0-mock-journal-v1\n" + b"x" * 1000],
                         ids=["missing", "wrong-version", "oversized"])
@pytest.mark.parametrize("read_first", [False, True])
def test_live_lost_or_invalid_origin_fences_even_with_unchanged_snapshot(tmp_path, origin, read_first):
    with SnapshotFile.create_pristine(tmp_path, BASE) as lease:
        journal = FakeReservationStore(BASE, authority=AUTHORITY, persistence=lease)
        assert journal.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
        assert journal.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE)[0] is Result.DISPATCH_RISK
        saved_snapshot = lease.path.read_bytes()
        sentinel = tmp_path / "mock-journal.initialized"
        expected_origin = sentinel.read_bytes()
        if origin is None:
            sentinel.unlink()
        else:
            sentinel.write_bytes(origin)
        def unexpected(*_):
            pytest.fail("lost known origin must fence")

        if read_first:
            assert journal.read_exact(ACTION) is None
        else:
            assert journal.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, unexpected) == (Result.DENIED, None)
        sentinel.write_bytes(expected_origin)
        assert journal.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, unexpected) == (Result.DENIED, None)
        assert lease.path.read_bytes() == saved_snapshot


def test_snapshot_byte_bound_checked_before_disk_and_read_is_capped(tmp_path):
    disk = tmp_path / "snapshot.json"
    assert snapshot_io.replace_bytes(disk, b"x" * (SIZE_LIMIT + 1)).disposition is (
        CommitDisposition.BEFORE_COMMIT_FAILURE
    )
    assert not disk.exists()
    disk.write_bytes(b"0123456789")
    assert snapshot_io.read_capped(disk, 4) == b"01234"
    with pytest.raises(ValueError, match="byte bound"):
        snapshot_io.read_capped(disk, SIZE_LIMIT + 1)


@pytest.mark.parametrize(("cut", "disposition", "observed"), [
    ("temp-open", CommitDisposition.BEFORE_COMMIT_FAILURE, b"old"),
    ("file-sync", CommitDisposition.BEFORE_COMMIT_FAILURE, b"old"),
    ("replace", CommitDisposition.UNKNOWN, b"old"),
    ("directory-sync", CommitDisposition.UNKNOWN, b"new"),
    ("none", CommitDisposition.ACKED, b"new"),
])
def test_atomic_bytes_at_real_io_boundaries(tmp_path, monkeypatch, cut, disposition, observed):
    disk = tmp_path / "snapshot.json"
    disk.write_bytes(b"old")
    sync, replace_file = os.fsync, os.replace
    milestones = []

    def tracked_sync(fd):
        stage = "directory-sync" if milestones else "file-sync"
        milestones.append(stage)
        assert disk.read_bytes() == (b"new" if stage == "directory-sync" else b"old")
        if cut == stage:
            raise OSError("injected fixture sync failure")
        sync(fd)

    def tracked_replace(source, destination):
        milestones.append("replace")
        assert source.parent == destination.parent == tmp_path
        assert disk.read_bytes() == b"old" and source.read_bytes() == b"new"
        if cut == "replace":
            raise OSError("injected fixture replace failure")
        replace_file(source, destination)

    def unavailable_temp(*_args, **_kwargs):
        raise OSError("injected fixture open failure")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", tracked_sync)
        patch.setattr(os, "replace", tracked_replace)
        if cut == "temp-open":
            patch.setattr(snapshot_io, "NamedTemporaryFile", unavailable_temp)
        assert snapshot_io.replace_bytes(disk, b"new") == snapshot_io.ByteReplaceResult(disposition, True)
    phases = ["file-sync", "replace", "directory-sync"]
    expected = [] if cut == "temp-open" else phases if cut == "none" else phases[:phases.index(cut) + 1]
    assert milestones == expected
    assert disk.read_bytes() == observed
    assert list(tmp_path.iterdir()) == [disk]
