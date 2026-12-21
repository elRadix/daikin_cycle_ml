"""One real mock admission, later durable confirmation, and a coherent cold rollback."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from tests.native_mock_cold_corroboration import (
    ColdCorroboration,
    MockBootContinuity,
    SelectedColdEvidence,
    corroborate_cold_mock,
)
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, GatewayStatus, MockEnvelope, run_integrated_mock_gateway
from tests.native_mock_journal import FakeReservationStore, FixtureAuthority, FixtureEligibility, Phase, Result
from tests.native_mock_journal_file import PendingAskClaim, SnapshotFile, _unpack_record
from tests.test_1087_native_mock_gateway_act import ACT_BINDING as BINDING, ACT_CONTEXT, _act_scope as _scope
from tests.test_1087_native_mock_gateway_correlated import _reading
from tests.test_1087_native_mock_gateway_integration import (
    ACTION as _ASK_ACTION,
    CONSENT,
    CONTEXT as _ASK_CONTEXT,
    EMPTY as _ASK_EMPTY,
    GRANT,
    NOW,
    REPLAY,
    REQUEST as _ASK_REQUEST,
    WANTED,
)

# Rebind the existing Ask fixture to the same supported inert LWT capability
# used by the Act fixture; do not broaden the cold reducer to other roles.
ACTION = replace(_ASK_ACTION, owner=replace(_ASK_ACTION.owner, resource=BINDING.resource))
PROPOSAL = replace(_ASK_REQUEST.proposal, capability=ACT_CONTEXT.proposal.capability, prior=ACT_CONTEXT.proposal.prior)
ASK_GRANT = replace(GRANT, consent=replace(CONSENT, proposal=PROPOSAL))
REQUEST = replace(_ASK_REQUEST, action=ACTION, proposal=PROPOSAL, grant=ASK_GRANT)
CONTEXT = replace(
    _ASK_CONTEXT, action=ACTION, proposal=PROPOSAL, grant=ASK_GRANT, replay=replace(REPLAY, binding=BINDING),
    backend=ACT_CONTEXT.backend, facts=replace(
        _ASK_CONTEXT.facts, capability=ACT_CONTEXT.facts.capability, current_prior=ACT_CONTEXT.facts.current_prior,
        guards=ACT_CONTEXT.facts.guards,
    ),
)
EMPTY = replace(_ASK_EMPTY, current_owners=(ACTION.owner,))


def test_joined_ask_valid_old_bytes_need_independent_floor_and_cannot_replay(tmp_path: Path) -> None:
    receipts: list[FakeReceipt] = []
    clock = [NOW]

    class CountedEndpoint(IndependentMockEndpoint):
        def invoke(self, envelope: MockEnvelope) -> FakeReceipt:
            receipt = super().invoke(envelope)
            receipts.append(receipt)
            return receipt

    endpoint = CountedEndpoint(BINDING, "rollback-single-source", lambda: clock[0], lose_transport_ack=True)
    source = EndpointJournalSource(endpoint)
    authority = FixtureAuthority(scopes=(_scope(10), _scope(12)))
    lease, enrollment = SnapshotFile.enroll_scoped_pristine(tmp_path, EMPTY)
    with lease:
        journal = FakeReservationStore(EMPTY, authority=authority, source=source, persistence=lease)
        def submit(request=REQUEST):
            return run_integrated_mock_gateway(
                request, journal, lambda: CONTEXT, lambda *_: pytest.fail("separate callback bypass"),
                correlation=source,
            )

        assert submit() is GatewayStatus.MOCK_ADMISSION_RECORDED
        row = journal.read_exact(ACTION)
        assert row is not None and row.phase is Phase.ADMITTED and row.admission is not None
        assert receipts == [FakeReceipt.UNKNOWN] and source.select_latest_readback(row.admission) is None
        assert lease.current(journal.snapshot)
        old_bytes = lease.path.read_bytes()
        old_lineage, old_snapshot = _unpack_record(old_bytes)
        assert old_lineage == enrollment.lineage and old_snapshot == journal.snapshot

        # Exact duplicate reaches the real gateway; the substitute is denied
        # there and is also independently checked by the journal's replay index.
        assert submit() is GatewayStatus.EXISTING
        wrong = replace(ACTION, action_id="different-action-same-claim")
        assert submit(replace(REQUEST, action=wrong)) is GatewayStatus.DENIED
        gate = FixtureEligibility(wrong, ACTION.owner, old_snapshot.revision, 10, 20)
        assert journal.reserve(wrong, gate) == (Result.CLAIMED, None)
        assert endpoint.invocations == 1 and lease.path.read_bytes() == old_bytes

        exact = _reading(clock, source, row.admission, 11, WANTED)
        assert journal.record_correlated_outcome(ACTION, old_snapshot.revision, _scope(12), exact)[0] is Result.CONFIRMED
        assert lease.current(journal.snapshot)
        new_bytes = lease.path.read_bytes()
        new_lineage, durable = _unpack_record(new_bytes)
        # Capture the actual higher revision before close/rollback, not from
        # the same post-restart record supplied to the reducer.
        trusted_floor = durable.revision
        assert new_lineage == old_lineage and trusted_floor == old_snapshot.revision + 1
        assert durable.rows[0].phase is Phase.CONFIRMED
        assert durable.claims == old_snapshot.claims == {ACTION.nonce}
        assert durable.in_flight == old_snapshot.in_flight == {ACTION.owner.resource}

    origin = tmp_path / "mock-journal.initialized"
    origin_bytes = origin.read_bytes()
    assert lease.path.read_bytes() == new_bytes
    assert SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ACTION.owner.resource, ACTION.action_id) is None
    # Controlled fixture-only whole-byte rewind from an actually committed
    # image. It preserves the same enrollment sentinel and valid checksum.
    lease.path.write_bytes(old_bytes)
    pending = SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ACTION.owner.resource, ACTION.action_id)
    assert pending is not None and pending.snapshot.revision == old_snapshot.revision
    assert pending.snapshot.lineage == enrollment.lineage and pending.snapshot.binding == BINDING
    assert pending.snapshot.action_id == ACTION.action_id and pending.admission is not None
    assert pending.claim == PendingAskClaim(ACTION.nonce) and pending.owner == ACTION.owner
    wrong_id = wrong.action_id
    assert SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ACTION.owner.resource, wrong_id) is None

    known_boot = SelectedColdEvidence(
        _scope(12), ACTION.owner, MockBootContinuity.EXACT_SAME_BOOT,
        old_snapshot.revision, (row.admission,), source.select_latest_readback(row.admission),
    )
    assert corroborate_cold_mock(
        pending, enrollment.lineage, replace(known_boot, latest=None),
    ) is ColdCorroboration.MOCK_ADMISSION_CORROBORATED
    assert corroborate_cold_mock(pending, enrollment.lineage, known_boot) is ColdCorroboration.MOCK_READBACK_CORROBORATED
    assert corroborate_cold_mock(
        pending, enrollment.lineage, replace(known_boot, minimum_revision=trusted_floor),
    ) is ColdCorroboration.UNKNOWN
    assert corroborate_cold_mock(
        pending, enrollment.lineage, replace(known_boot, continuity=MockBootContinuity.UNPROVEN),
    ) is ColdCorroboration.UNKNOWN

    # A true fresh interpreter intentionally has no authority-bearing boot
    # witness or independent source. V2 has no writable reopen. Do not spin
    # up a fake recovered gateway to pretend a write was attempted.
    child = """
import json
import sys
from pathlib import Path
from tests.native_mock_cold_corroboration import corroborate_cold_mock
from tests.native_mock_journal_file import FixtureUnavailable, ScopedEnrollment, SnapshotFile
from dataclasses import replace
from tests.test_1087_native_mock_gateway_act import ACT_BINDING
from tests.test_1087_native_mock_gateway_integration import ACTION as original, EMPTY as base
ACTION = replace(original, owner=replace(original.owner, resource=ACT_BINDING.resource))
EMPTY = replace(base, current_owners=(ACTION.owner,))
directory, retained, wrong = sys.argv[1:]
directory = Path(directory)
enrollment = ScopedEnrollment(retained)
pending = SnapshotFile.inspect_scoped_pending(directory, enrollment, ACTION.owner.resource, ACTION.action_id)
assert pending is not None
assert SnapshotFile.inspect_scoped_pending(directory, enrollment, ACTION.owner.resource, wrong) is None
for open_writer in (lambda: SnapshotFile.reopen_expected(directory),
                    lambda: SnapshotFile.enroll_scoped_pristine(directory, EMPTY)):
    try:
        lease, _ = open_writer()
    except FixtureUnavailable:
        continue
    lease.close()
    raise AssertionError("V2 diagnostic unexpectedly returned a writer")
print(json.dumps([pending.snapshot.revision, corroborate_cold_mock(pending, retained, None).name]))
"""
    got = subprocess.check_output(
        [sys.executable, "-c", child, str(tmp_path), enrollment.lineage, wrong_id],
        # Cold interpreter imports compete with other CI workers.
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, text=True, timeout=45,
    )
    assert json.loads(got) == [old_snapshot.revision, "UNKNOWN"]
    assert endpoint.invocations == 1 and receipts == [FakeReceipt.UNKNOWN]
    assert lease.path.read_bytes() == old_bytes and origin.read_bytes() == origin_bytes
