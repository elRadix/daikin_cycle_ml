"""One real inert command path; transport receipts alone are not admissions."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, GatewayStatus, MockEnvelope, _mock_scope
from tests.native_mock_gateway_async import run_detached_mock_gateway
from tests.native_mock_journal import FixtureEligibility, Phase
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_gateway_integration import (
    ACTION,
    BINDING,
    CONTEXT,
    EMPTY,
    NOW,
    REQUEST,
)


class _AckOnlyEndpoint(IndependentMockEndpoint):
    def invoke(self, envelope: MockEnvelope) -> FakeReceipt:
        assert envelope == MockEnvelope(ACTION, BINDING, 2)
        self._invocations += 1
        return FakeReceipt.ACK


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "expected", "phase"), [
    ("default", GatewayStatus.AWAITING_MOCK_READBACK, Phase.DISPATCH_RISK),
    ("causal", GatewayStatus.MOCK_ADMISSION_RECORDED, Phase.ADMITTED),
    ("lost-transport", GatewayStatus.MOCK_ADMISSION_RECORDED, Phase.ADMITTED),
    ("ack-only", GatewayStatus.HANDOFF_OUTCOME_UNKNOWN, Phase.DISPATCH_RISK),
    ("late-clock", GatewayStatus.HANDOFF_OUTCOME_UNKNOWN, Phase.DISPATCH_RISK),
    ("late-clock-default", GatewayStatus.DENIED, Phase.DISPATCH_RISK),
])
async def test_detached_gateway_records_only_an_independently_issued_admission(
    tmp_path: Path, path: str, expected: GatewayStatus, phase: Phase,
) -> None:
    scope = _mock_scope(CONTEXT)
    factory = _AckOnlyEndpoint if path == "ack-only" else IndependentMockEndpoint
    endpoint = factory(BINDING, "detached-gateway-mock", lambda: NOW, lose_transport_ack=path == "lost-transport")
    source = EndpointJournalSource(endpoint)
    lease = await asyncio.to_thread(SnapshotFile.create_pristine, tmp_path, EMPTY)

    def select_gate() -> FixtureEligibility:
        snapshot = driver.snapshot()
        assert snapshot is not None
        return FixtureEligibility(ACTION, ACTION.owner, snapshot.revision, int(NOW.seconds), CONTEXT.expires_at)

    driver = DetachedPrepared(lease, EMPTY, asyncio.to_thread, select_gate, lambda: scope, source=source)
    def select_wrapper():
        snapshot = driver.snapshot()
        assert snapshot is not None
        if path.startswith("late-clock") and snapshot.revision == 2:
            return replace(CONTEXT, now=replace(CONTEXT.now, seconds=CONTEXT.now.seconds + 1))
        return CONTEXT

    try:
        assert await run_detached_mock_gateway(
            REQUEST, driver, scope, select_wrapper, source,
            collect_admission=path not in {"default", "late-clock-default"},
        ) is expected
        assert await run_detached_mock_gateway(
            REQUEST, driver, scope, lambda: CONTEXT, source, collect_admission=True,
        ) is GatewayStatus.EXISTING
        assert endpoint.invocations == int(not path.startswith("late-clock"))
    finally:
        await driver.close()
    reopened, persisted = await asyncio.to_thread(SnapshotFile.reopen_expected, tmp_path)
    try:
        (row,) = persisted.rows
        assert row.phase is phase
        assert persisted.claims == {ACTION.nonce} and persisted.in_flight == {ACTION.owner.resource}
        assert row.confirmed_at is None and row.restore is None
        if phase is Phase.ADMITTED:
            assert row.admission is not None and row.admission == source.select_admission(ACTION, BINDING, 2)
        else:
            assert row.admission is None
    finally:
        await asyncio.to_thread(reopened.close)
