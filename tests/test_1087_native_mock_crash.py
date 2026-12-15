"""Controlled abrupt exits for the existing simulated gateway and temp file.

Only test-owned children exit. Each fresh child has a fresh endpoint and no
recovered volatile permit. This is not a power-loss, HA, or equipment test.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.native_mock_journal_file import SnapshotFile
from tests.test_1087_native_mock_gateway_act import ACT_EMPTY

_CRASH_CHILD = r"""
import os
import sys
from pathlib import Path
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, run_integrated_mock_gateway
from tests.native_mock_journal import FakeReservationStore, Phase
from tests.native_mock_journal_file import SnapshotFile
from tests.test_1087_native_mock_gateway_act import ACT, ACT_BINDING, ACT_CONTEXT, ACT_KEY, ACT_REQUEST, NOW
from tests.test_1087_native_mock_lifecycle import _ACT_AUTH

directory, cut = Path(sys.argv[1]), sys.argv[2]

class CrashLease(SnapshotFile):
    def save(self, before, after, fault):
        if cut == "before_reservation":
            assert before.revision == 0 and not before.rows
            assert after.revision == 1 and after.rows[0].phase is Phase.PREPARED
            assert after.act_claims == {ACT_KEY} and self.current(before)
            os._exit(71)
        return super().save(before, after, fault)

class CrashEndpoint(IndependentMockEndpoint):
    def invoke(self, envelope):
        assert cut == "after_fake_handoff"
        result = super().invoke(envelope)
        assert result is FakeReceipt.ACK and self.invocations == 1
        issued = self.select_admission(envelope)
        assert issued is not None and issued.action == ACT and issued.marker_revision == 2
        # Evidence of an actual counted test invocation, not journal lineage.
        with (directory / "synthetic-handoff-count").open("xb") as count:
            count.write(b"1\n")
            count.flush()
            os.fsync(count.fileno())
        # No return to the gateway: no durable admission or outcome can be written.
        os._exit(73)

lease, initial = CrashLease.reopen_expected(directory)
with lease:
    endpoint = CrashEndpoint(ACT_BINDING, "crash-child-act", lambda: NOW)
    source = EndpointJournalSource(endpoint)
    journal = FakeReservationStore(initial, authority=_ACT_AUTH, source=source, persistence=lease)
    selections = 0

    def current():
        global selections
        selections += 1
        if cut == "after_durable_risk" and selections == 3:
            recorded = journal.snapshot
            assert recorded.revision == 2 and recorded.act_claims == {ACT_KEY}
            assert recorded.rows[0].phase is Phase.DISPATCH_RISK and recorded.rows[0].admission is None
            assert lease.current(recorded) and endpoint.invocations == 0
            os._exit(72)
        return ACT_CONTEXT

    run_integrated_mock_gateway(ACT_REQUEST, journal, current, endpoint.invoke, correlation=source)
raise AssertionError("configured cutpoint did not execute")
"""

_FRESH_CHILD = """
import json
import sys
from pathlib import Path
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import run_integrated_mock_gateway
from tests.native_mock_journal import FakeReservationStore, Result
from tests.native_mock_journal_file import SnapshotFile
from tests.test_1087_native_mock_gateway_act import ACT, ACT_BINDING, ACT_CONTEXT, ACT_REQUEST, NOW, _act_scope
from tests.test_1087_native_mock_lifecycle import _ACT_AUTH

lease, initial = SnapshotFile.reopen_expected(Path(sys.argv[1]))
with lease:
    endpoint = IndependentMockEndpoint(ACT_BINDING, "fresh-child-act", lambda: NOW)
    source = EndpointJournalSource(endpoint)
    journal = FakeReservationStore(initial, authority=_ACT_AUTH, source=source, persistence=lease)
    row = journal.read_exact(ACT)
    old_guard_calls = []

    def should_not_run(*_):
        old_guard_calls.append(True)
        raise AssertionError("an old volatile permit was recreated")

    denied, _ = journal.with_correlated_dispatch_risk(ACT, 2, _act_scope(10), should_not_run)
    assert denied is Result.DENIED and not old_guard_calls
    denied, _ = journal.settle_restore(ACT, initial.revision, _act_scope(10), None)
    assert denied is Result.DENIED
    # Without a previously persisted reservation this is just a read-only
    # startup check; there is no justified automatic issuance of a new Act.
    retry = "NOT_ISSUED"
    if row is not None:
        retry = run_integrated_mock_gateway(ACT_REQUEST, journal, lambda: ACT_CONTEXT,
                                            endpoint.invoke, correlation=source).name
    assert journal.snapshot == initial and lease.current(initial)
    print(json.dumps({"phase": row.phase.name if row else "EMPTY", "revision": initial.revision,
                      "claimed": len(initial.act_claims), "held": len(initial.in_flight),
                      "retry": retry, "calls": endpoint.invocations, "admitted": bool(row and row.admission)}))
"""


def _run_child(program: str, *args: str) -> subprocess.CompletedProcess[str]:
    path = os.pathsep.join(str(Path(item or os.getcwd()).resolve()) for item in sys.path)
    env = dict(os.environ, PYTHONPATH=path, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-c", program, *args], env=env, text=True,
                          capture_output=True, timeout=20, check=False)


@pytest.mark.parametrize(("cut", "code", "invocations"), [
    ("before_reservation", 71, 0),
    ("after_durable_risk", 72, 0),
    ("after_fake_handoff", 73, 1),
])
def test_controlled_abrupt_exit_leaves_prior_bytes_or_non_replayable_risk(tmp_path, cut, code, invocations):
    with SnapshotFile.create_pristine(tmp_path, ACT_EMPTY) as lease:
        previous = lease.path.read_bytes()
        path = lease.path

    child = _run_child(_CRASH_CHILD, str(tmp_path), cut)
    assert child.returncode == code, child.stderr
    cut_bytes = path.read_bytes()
    marker = tmp_path / "synthetic-handoff-count"
    if invocations:
        assert marker.read_bytes() == b"1\n"
    else:
        assert not marker.exists()
    assert (cut_bytes == previous) is (cut == "before_reservation")

    recovery = _run_child(_FRESH_CHILD, str(tmp_path))
    assert recovery.returncode == 0, recovery.stderr
    expected = (
        {"phase": "EMPTY", "revision": 0, "claimed": 0, "held": 0, "retry": "NOT_ISSUED", "calls": 0, "admitted": False}
        if cut == "before_reservation" else
        {"phase": "DISPATCH_RISK", "revision": 2, "claimed": 1, "held": 1, "retry": "EXISTING", "calls": 0, "admitted": False}
    )
    assert json.loads(recovery.stdout) == expected
    assert path.read_bytes() == cut_bytes
