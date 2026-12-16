"""Existing mock callbacks see exact durable intent and undo before counted handoff."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_shapes import Role
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, GatewayStatus, MockEnvelope, run_integrated_mock_restore
from tests.native_mock_journal import (
    Action, FakeReservationStore, Fault, FixtureAuthority, PersistStatus, Phase, RestorePhase, Result,
)
from tests.native_mock_journal_file import SnapshotFile, _unpack_record
from tests.test_1087_native_mock_gateway_correlated import PERMIT, RESTORE, _admit, _reading, _restore_contexts, _scope
from tests.test_1087_native_mock_gateway_integration import ACTION, BINDING, EMPTY, LIMITS, NOW, ORIGINAL, WANTED


@pytest.mark.parametrize("fail_mark", [False, True], ids=["original-and-restore", "known-failed-save"])
def test_callback_requires_exact_file_backed_intent_and_undo(tmp_path: Path, fail_mark: bool) -> None:
    checkpoint_bytes: list[bytes] = []
    failed_image: list[bytes] = []

    class ExaminedFile(SnapshotFile):
        def _replace(self, blob: bytes, fault: Fault) -> PersistStatus:
            if fault is Fault.BEFORE_COMMIT:
                before = self.path.read_bytes()
                _, persisted = _unpack_record(before)
                _, candidate = _unpack_record(blob)
                assert persisted.revision == 1 and persisted.rows[0].phase is Phase.PREPARED
                assert candidate.revision == 2 and candidate.rows[0].phase is Phase.DISPATCH_RISK
                assert candidate.rows[0].action == persisted.rows[0].action == ACTION
                result = super()._replace(blob, fault)
                assert result is PersistStatus.REFUSED_BEFORE_COMMIT
                assert self.path.read_bytes() == before
                failed_image.append(before)
                return result
            return super()._replace(blob, fault)

    class ExactBeforeCount(IndependentMockEndpoint):
        def invoke(self, envelope: MockEnvelope) -> FakeReceipt:
            assert not fail_mark  # A failed durable marker must not even reach this boundary.
            assert self.invocations == len(checkpoint_bytes) < 2
            image = lease.path.read_bytes()
            _, persisted = _unpack_record(image)
            assert lease.current(persisted)
            row, = persisted.rows
            assert type(row.action) is Action and row.action == ACTION
            assert row.action.action_id == ACTION.action_id and row.action.owner == ACTION.owner
            assert row.action.owner.fence.generation == ACTION.owner.fence.generation
            assert persisted.current_owners == (ACTION.owner,)
            assert row.restore_original == ACTION.original == ORIGINAL and row.action.wanted == WANTED
            assert row.marker_scope == _scope(10) and row.marker_scope.limits == LIMITS
            assert row.marker_scope.binding == envelope.binding == BINDING
            assert row.marker_scope.binding.endpoint.role is Role.DHW_TARGET  # Existing inert synthetic role only.
            assert persisted.in_flight == {ACTION.owner.resource}
            if not checkpoint_bytes:
                assert row.phase is Phase.DISPATCH_RISK and row.admission is None and row.restore is None
                assert envelope.action == ACTION
                assert persisted.revision == envelope.marker_revision == row.marker_revision == 2
                assert persisted.claims == {ACTION.nonce}
            else:
                saved = row.restore
                assert row.phase is Phase.CONFIRMED and row.admission is not None
                assert saved is not None and saved.phase is RestorePhase.RISK and saved.event is None
                assert saved.request == RESTORE and saved.authorization == PERMIT
                assert saved.binding == BINDING and saved.marked == _scope(14) and saved.marked.limits == LIMITS
                assert saved.request.value == row.restore_original == ORIGINAL
                restore_action = Action(
                    RESTORE.restore_action_id, RESTORE.nonce, PERMIT.permit_id, ACTION.owner, WANTED, ORIGINAL,
                )
                assert saved.action == envelope.action == restore_action and saved.action != ACTION
                assert persisted.revision == envelope.marker_revision == saved.mark_revision == 6
                assert persisted.claims == {ACTION.nonce, RESTORE.nonce}
            checkpoint_bytes.append(image)
            return super().invoke(envelope)

    clock = [NOW]
    source = EndpointJournalSource(ExactBeforeCount(BINDING, "persisted-before-count", lambda: clock[0]))
    authority = FixtureAuthority(scopes=tuple(_scope(seconds) for seconds in range(10, 18)), restore_permits=(PERMIT,))
    with ExaminedFile.create_pristine(tmp_path, EMPTY) as lease:
        journal = FakeReservationStore(EMPTY, authority=authority, source=source, persistence=lease)
        if fail_mark:
            assert _admit(journal, source, mark_fault=Fault.BEFORE_COMMIT) is GatewayStatus.DENIED
            assert _admit(journal, source) is GatewayStatus.EXISTING  # no implicit reattempt
            assert failed_image == [lease.path.read_bytes()] and not checkpoint_bytes
            assert source.endpoint.invocations == 0
            expected_rev, expected_phase = 1, Phase.PREPARED
        else:
            assert _admit(journal, source) is GatewayStatus.MOCK_ADMISSION_RECORDED
            row = journal.read_exact(ACTION)
            assert row is not None and row.admission is not None
            observed = _reading(clock, source, row.admission, 11, WANTED)
            assert journal.record_correlated_outcome(ACTION, 3, _scope(12), observed)[0] is Result.CONFIRMED
            stages = _restore_contexts(clock, source, row.admission)
            assert run_integrated_mock_restore(RESTORE, journal, stages.__next__, source) is GatewayStatus.MOCK_ADMISSION_RECORDED
            assert source.endpoint.invocations == 2 and len(checkpoint_bytes) == 2 and not failed_image
            assert checkpoint_bytes[0] != checkpoint_bytes[1]
            expected_rev, expected_phase = 7, Phase.CONFIRMED
        final_bytes = lease.path.read_bytes()
        assert lease.current(journal.snapshot)

    reopened, recovered = SnapshotFile.reopen_expected(tmp_path)
    with reopened:
        row, = recovered.rows
        assert reopened.path.read_bytes() == final_bytes and recovered.revision == expected_rev and row.phase is expected_phase
        assert row.restore_original == ORIGINAL and recovered.in_flight == {ACTION.owner.resource}
        if fail_mark:
            assert row.marker_scope is None and row.admission is None and recovered.claims == {ACTION.nonce}
        else:
            assert row.restore is not None and row.restore.phase is RestorePhase.ADMITTED
            assert row.restore.action.wanted == ORIGINAL and recovered.claims == {ACTION.nonce, RESTORE.nonce}
