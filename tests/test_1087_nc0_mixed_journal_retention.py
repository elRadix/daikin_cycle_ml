"""Existing capped offline journal preserves terminal audit and unresolved obligations."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, run_integrated_mock_restore
from tests.native_mock_journal import Action, FakeReservationStore, FixtureAuthority, Phase, RestorePhase, Result, Snapshot
from tests.native_mock_journal_file import ROWS_LIMIT, SIZE_LIMIT, SnapshotFile
from tests.test_1087_native_mock_gateway_correlated import PERMIT, RESTORE, _admit, _reading, _restore_contexts, _scope
from tests.test_1087_native_mock_gateway_integration import ACTION, BINDING, NOW, ORIGINAL, WANTED
from tests.test_1087_nc0_journal_bounds import _gate


def test_full_file_journal_refuses_new_work_without_evicting_exact_terminal_or_unresolved_rows(tmp_path: Path) -> None:
    def separate(index: int) -> Action:
        resource = replace(ACTION.owner.resource, installation_id=f"retention-install-{index}")
        return replace(ACTION, action_id=f"retention-action-{index}", nonce=f"retention-claim-{index}",
                       owner=replace(ACTION.owner, resource=resource))

    actions = [ACTION, *(separate(i) for i in range(1, ROWS_LIMIT))]
    base = Snapshot(capacity=ROWS_LIMIT, current_owners=tuple(action.owner for action in actions))
    clock = [NOW]
    source = EndpointJournalSource(IndependentMockEndpoint(BINDING, "bounded-retention-mock", lambda: clock[0]))
    authority = FixtureAuthority(scopes=tuple(_scope(seconds) for seconds in range(10, 18)), restore_permits=(PERMIT,))
    candidate = replace(ACTION, action_id="fresh-on-released-resource", nonce="fresh-on-released-claim")

    with SnapshotFile.create_pristine(tmp_path, base) as lease:
        journal = FakeReservationStore(base, authority=authority, source=source, persistence=lease)
        assert _admit(journal, source) is GatewayStatus.MOCK_ADMISSION_RECORDED
        row = journal.read_exact(ACTION)
        assert row is not None and row.admission is not None
        observation = _reading(clock, source, row.admission, 11, WANTED)
        assert journal.record_correlated_outcome(ACTION, 3, _scope(12), observation)[0] is Result.CONFIRMED
        stages = _restore_contexts(clock, source, row.admission)
        assert run_integrated_mock_restore(RESTORE, journal, stages.__next__, source) is GatewayStatus.MOCK_ADMISSION_RECORDED
        restored = journal.read_exact(ACTION)
        assert restored is not None and restored.restore is not None and restored.restore.event is not None
        restored_sample = _reading(clock, source, restored.restore.event, 16, ORIGINAL)
        status, terminal = journal.settle_restore(ACTION, 7, _scope(17), restored_sample)
        assert status is Result.RELEASED and terminal is not None and terminal.restore is not None
        assert terminal.restore.phase is RestorePhase.RELEASED and terminal.restore.released_reading == restored_sample
        assert terminal.restore_original == ORIGINAL and ACTION.owner.resource not in journal.snapshot.in_flight
        assert source.endpoint.invocations == 2  # one original, one separately permitted inert restore

        held_action = actions[1]
        assert journal.reserve(held_action, _gate(held_action, journal.snapshot.revision))[0] is Result.PREPARED
        assert journal.mark_dispatch_risk(held_action, _gate(held_action, journal.snapshot.revision))[0] is Result.DISPATCH_RISK
        status, unresolved = journal.record_outcome(held_action, journal.snapshot.revision, None)
        assert status is Result.UNRESOLVED and unresolved is not None and unresolved.admission is None

        for action in actions[2:-1]:
            assert journal.reserve(action, _gate(action, journal.snapshot.revision))[0] is Result.PREPARED
        before_last = journal.snapshot
        assert len(before_last.rows) == ROWS_LIMIT - 1
        assert candidate.owner.resource not in before_last.in_flight and candidate.nonce not in before_last.claims
        # Identical intent, held-owner and claim conditions, but one remaining
        # row slot. No second persistence or external attempt in this control.
        control = FakeReservationStore(before_last)
        assert control.reserve(candidate, _gate(candidate, before_last.revision))[0] is Result.PREPARED
        assert lease.current(before_last)

        last = actions[-1]
        assert journal.reserve(last, _gate(last, before_last.revision))[0] is Result.PREPARED
        full = journal.snapshot
        assert len(full.rows) == ROWS_LIMIT == len(full.current_owners)
        assert full.rows[:2] == (terminal, unresolved)
        assert len(full.claims) == ROWS_LIMIT + 1 and len(full.in_flight) == ROWS_LIMIT - 1
        assert not full.act_claims
        assert full.in_flight == {action.owner.resource for action in actions[1:]}
        assert full.claims == {action.nonce for action in actions} | {RESTORE.nonce}
        payload = lease.path.read_bytes()
        assert 0 < len(payload) <= SIZE_LIMIT
        assert journal.reserve(candidate, _gate(candidate, full.revision)) == (Result.DENIED, None)
        assert journal.snapshot is full and lease.path.read_bytes() == payload
        assert source.endpoint.invocations == 2

    reopened, recovered = SnapshotFile.reopen_expected(tmp_path)
    with reopened:
        same = FakeReservationStore(recovered, authority=authority, source=source, persistence=reopened)
        assert recovered == full and reopened.current(full)
        assert same.read_exact(ACTION) == terminal and same.read_exact(held_action) == unresolved
        assert same.reserve(ACTION, _gate(ACTION, full.revision)) == (Result.EXISTING, terminal)
        assert same.reserve(held_action, _gate(held_action, full.revision)) == (Result.EXISTING, unresolved)
        for consumed in (ACTION.nonce, RESTORE.nonce):
            substituted = replace(candidate, nonce=consumed)
            assert same.reserve(substituted, _gate(substituted, full.revision)) == (Result.CLAIMED, None)
        assert same.reserve(candidate, _gate(candidate, full.revision)) == (Result.DENIED, None)
        assert reopened.path.read_bytes() == payload and same.snapshot is recovered
        assert source.endpoint.invocations == 2
