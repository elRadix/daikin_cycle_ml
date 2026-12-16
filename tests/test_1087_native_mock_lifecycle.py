"""Lifecycle boundaries of the integrated fake gateway and temporary journal.

The state changes below are deterministic independent fixture selections or
cooperative temp-file lease transitions. They are not Home Assistant service,
shutdown, physical control, or production crash-recovery tests.
"""

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine.native_backend_contract import Writers
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import (
    GatewayStatus,
    run_integrated_mock_gateway,
    run_integrated_mock_restore,
)
from tests.native_mock_journal import (
    FakeReservationStore,
    Fault,
    FixtureAuthority,
    PersistStatus,
    Phase,
    RestorePhase,
    Result,
)
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.test_1087_native_mock_gateway_act import (
    ACT,
    ACT_BINDING,
    ACT_CONTEXT,
    ACT_EMPTY,
    ACT_KEY,
    ACT_REQUEST,
    SELECTION,
    _act_scope,
)
from tests.test_1087_native_mock_gateway_correlated import (
    PERMIT,
    RESTORE,
    _admit,
    _reading,
    _restore_contexts,
    _scope,
)
from tests.test_1087_native_mock_gateway_integration import (
    ACTION,
    BINDING,
    EMPTY,
    NOW,
    ORIGINAL,
    WANTED,
)

_ACT_AUTH = FixtureAuthority(scopes=(_act_scope(10),), act_selections=(SELECTION,))


def _act_source():
    return EndpointJournalSource(IndependentMockEndpoint(ACT_BINDING, "lifecycle-act", lambda: NOW))


def _run_act(journal, source, selector=lambda: ACT_CONTEXT, **faults):
    return run_integrated_mock_gateway(ACT_REQUEST, journal, selector, lambda *_: pytest.fail("separate invoke"),
                                       correlation=source, **faults)


def _act_process(directory: Path) -> dict:
    code = """
import json
import sys
from pathlib import Path
from tests.native_mock_gateway import run_integrated_mock_gateway
from tests.native_mock_journal import FakeReservationStore, Result
from tests.native_mock_journal_file import SnapshotFile
from tests.test_1087_native_mock_lifecycle import ACT, ACT_CONTEXT, ACT_REQUEST, _ACT_AUTH, _act_scope, _act_source

lease, snapshot = SnapshotFile.reopen_expected(Path(sys.argv[1]))
with lease:
    source = _act_source()
    journal = FakeReservationStore(snapshot, authority=_ACT_AUTH, source=source, persistence=lease)
    row = journal.read_exact(ACT)
    def denied_callback(*_):
        raise AssertionError("fresh process regained a volatile fake permit")
    result, _ = journal.with_correlated_dispatch_risk(ACT, snapshot.revision, _act_scope(10), denied_callback)
    assert result is Result.DENIED
    same_action = run_integrated_mock_gateway(ACT_REQUEST, journal, lambda: ACT_CONTEXT,
                                             denied_callback, correlation=source)
    print(json.dumps({"phase": row.phase.name, "revision": journal.snapshot.revision,
                      "claimed": len(journal.snapshot.act_claims),
                      "held": len(journal.snapshot.in_flight),
                      "retry": same_action.name, "calls": source.endpoint.invocations}))
"""
    paths = os.pathsep.join(str(Path(path or os.getcwd()).resolve()) for path in sys.path)
    env = dict(os.environ, PYTHONPATH=paths, PYTHONDONTWRITEBYTECODE="1")
    return json.loads(subprocess.check_output([sys.executable, "-c", code, str(directory)],
                                              env=env, text=True, timeout=20))


@pytest.mark.parametrize(("stage", "phase", "outcome"), [
    (1, Phase.PREPARED, GatewayStatus.DENIED),
    (3, Phase.DISPATCH_RISK, GatewayStatus.HANDOFF_OUTCOME_UNKNOWN),
])
@pytest.mark.parametrize("change", ["stop_or_pause", "generation"])
def test_file_gateway_lifecycle_fences_stage_before_marker_or_final_fake_call(tmp_path, stage, phase, outcome, change):
    source = _act_source()
    if change == "stop_or_pause":
        changed = replace(ACT_CONTEXT, stopped=True)
    else:
        new_owner = replace(ACT.owner, fence=replace(ACT.owner.fence, generation=ACT.owner.fence.generation + 1))
        changed = replace(ACT_CONTEXT, action=replace(ACT, owner=new_owner))
    contexts = [ACT_CONTEXT] * 4
    contexts[stage] = changed
    selector = iter(contexts).__next__
    with SnapshotFile.create_pristine(tmp_path, ACT_EMPTY) as lease:
        journal = FakeReservationStore(ACT_EMPTY, authority=_ACT_AUTH, source=source, persistence=lease)
        assert _run_act(journal, source, selector) is outcome
        row = journal.read_exact(ACT)
        assert row is not None and row.phase is phase and row.restore_original == ACT.original
        assert journal.snapshot.act_claims == {ACT_KEY} and not journal.snapshot.claims
        assert journal.snapshot.in_flight == {ACT.owner.resource}
        assert source.endpoint.invocations == 0 and lease.current(journal.snapshot)
        revision = journal.snapshot.revision
        result, _ = journal.with_correlated_dispatch_risk(
            ACT, revision, _act_scope(10), lambda *_: pytest.fail("stopped stage leaked fake permit"),
        )
        assert result is Result.DENIED
    assert _act_process(tmp_path) == {
        "phase": phase.name, "revision": revision, "claimed": 1, "held": 1, "retry": "EXISTING", "calls": 0,
    }


@pytest.mark.parametrize(("fault", "phase", "revision"), [
    (Fault.BEFORE_COMMIT, Phase.DISPATCH_RISK, 2),
    (Fault.LOSE_ACK, Phase.ADMITTED, 3),
])
def test_file_gateway_fresh_process_never_reinvokes_after_possible_handoff(tmp_path, fault, phase, revision):
    source = _act_source()
    with SnapshotFile.create_pristine(tmp_path, ACT_EMPTY) as lease:
        journal = FakeReservationStore(ACT_EMPTY, authority=_ACT_AUTH, source=source, persistence=lease)
        assert _run_act(journal, source, admission_fault=fault) is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
        row = journal.read_exact(ACT)
        assert row is not None and row.phase is phase and row.restore_original == ACT.original
        assert source.endpoint.invocations == 1
        assert journal.snapshot.in_flight == {ACT.owner.resource}
        assert lease.current(journal.snapshot)
    assert _act_process(tmp_path) == {
        "phase": phase.name, "revision": revision, "claimed": 1, "held": 1, "retry": "EXISTING", "calls": 0,
    }


def test_file_gateway_authoritative_owner_turnover_still_denies_old_matching_act_request(tmp_path):
    source = _act_source()
    # Persist a marker while acknowledging it ambiguously; next fixture owner
    # then advances the authoritative generation without clearing the old hold.
    with SnapshotFile.create_pristine(tmp_path, ACT_EMPTY) as lease:
        journal = FakeReservationStore(ACT_EMPTY, authority=_ACT_AUTH, source=source, persistence=lease)
        assert _run_act(journal, source, mark_fault=Fault.LOSE_ACK) is GatewayStatus.MARKER_UNKNOWN
        previous = journal.snapshot
        new_owner = replace(ACT.owner, fence=replace(ACT.owner.fence, generation=ACT.owner.fence.generation + 1))
        moved = replace(previous, revision=previous.revision + 1, current_owners=(new_owner,))
        assert lease.save(previous, moved, Fault.NONE) is PersistStatus.COMMITTED
    assert source.endpoint.invocations == 0
    assert _act_process(tmp_path) == {
        "phase": "DISPATCH_RISK", "revision": 3, "claimed": 1, "held": 1, "retry": "DENIED", "calls": 0,
    }


def test_file_gateway_same_value_external_takeover_after_restore_marker_retains_exact_hold(tmp_path):
    clock = [NOW]
    source = EndpointJournalSource(IndependentMockEndpoint(BINDING, "lifecycle-restore", lambda: clock[0]))
    authority = FixtureAuthority(scopes=tuple(_scope(seconds) for seconds in range(10, 18)), restore_permits=(PERMIT,))
    with SnapshotFile.create_pristine(tmp_path, EMPTY) as lease:
        journal = FakeReservationStore(EMPTY, authority=authority, source=source, persistence=lease)
        assert _admit(journal, source) is GatewayStatus.MOCK_ADMISSION_RECORDED
        row = journal.read_exact(ACTION)
        assert row is not None and row.admission is not None
        evidence = _reading(clock, source, row.admission, 11, WANTED)
        assert journal.record_correlated_outcome(ACTION, 3, _scope(12), evidence)[0] is Result.CONFIRMED
        def external_current(owning_same_value):
            assert owning_same_value.held_reading is not None and owning_same_value.held_reading.value == WANTED
            return replace(owning_same_value, backend=replace(owning_same_value.backend, writers=Writers.EXTERNAL_OWNER))

        contexts = _restore_contexts(clock, source, row.admission, final=external_current)
        selector = contexts.__next__
        assert run_integrated_mock_restore(RESTORE, journal, selector, source) is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
        assert source.endpoint.invocations == 1  # only original Ask invocation
        assert lease.current(journal.snapshot)

    lease, persisted = SnapshotFile.reopen_expected(tmp_path)
    with lease:
        recovered = FakeReservationStore(persisted, authority=authority, source=source, persistence=lease)
        row = recovered.read_exact(ACTION)
        assert row is not None and row.restore is not None and row.restore.phase is RestorePhase.RISK
        assert row.restore.event is None and row.restore_original == ORIGINAL
        assert persisted.claims == {ACTION.nonce, RESTORE.nonce}
        assert persisted.in_flight == {ACTION.owner.resource}
        assert not persisted.act_claims


def test_file_gateway_lost_known_origin_before_final_callback_revokes_live_fixture(tmp_path):
    source = _act_source()
    with SnapshotFile.create_pristine(tmp_path, ACT_EMPTY) as lease:
        journal = FakeReservationStore(ACT_EMPTY, authority=_ACT_AUTH, source=source, persistence=lease)
        calls = 0

        def current():
            nonlocal calls
            calls += 1
            if calls == 3:  # After acknowledged risk; before final locked callback.
                (tmp_path / "mock-journal.initialized").unlink()
            return ACT_CONTEXT

        assert _run_act(journal, source, current) is GatewayStatus.DENIED
        assert calls == 3 and source.endpoint.invocations == 0
        assert journal.read_exact(ACT) is None
        assert lease.path.exists()
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)
