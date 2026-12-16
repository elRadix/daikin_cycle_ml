"""One real mock lease under bounded pressure; no infrastructure timing claim."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from threading import Event, Lock

import pytest

from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, _mock_scope
from tests.native_mock_gateway_async import run_detached_mock_gateway
from tests.native_mock_journal import (
    Action,
    FakeReservationStore,
    FixtureEligibility,
    Phase,
    Result,
)
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_gateway_integration import (
    ACTION,
    BINDING,
    CONTEXT,
    EMPTY,
    NOW,
    REQUEST,
)

_BURST = 16


def _distinct_action(label: str) -> Action:
    owner = replace(ACTION.owner, resource=replace(ACTION.owner.resource, component_id=label))
    return replace(ACTION, action_id=label, nonce=label, fingerprint=label, owner=owner)


def _with_unresolved_row(path: Path):
    unresolved, overflow = _distinct_action("unresolved"), _distinct_action("overflow")
    empty = replace(EMPTY, current_owners=(ACTION.owner, unresolved.owner, overflow.owner))
    with SnapshotFile.create_pristine(path, empty) as lease:
        seed = FakeReservationStore(empty, persistence=lease)
        gate = FixtureEligibility(unresolved, unresolved.owner, 0, int(NOW.seconds), CONTEXT.expires_at)
        assert seed.reserve(unresolved, gate)[0] is Result.PREPARED
        assert seed.mark_dispatch_risk(unresolved, replace(gate, expected_revision=1))[0] is Result.DISPATCH_RISK
        scope = _mock_scope(CONTEXT)
        unresolved_scope = replace(scope, binding=replace(scope.binding, resource=unresolved.owner.resource))
        status, original_row = seed.record_correlated_outcome(unresolved, 2, unresolved_scope, None)
        assert status is Result.UNRESOLVED and original_row is not None
    lease, recovered = SnapshotFile.reopen_expected(path)
    return lease, recovered, original_row, overflow


@pytest.mark.asyncio
async def test_one_worker_and_lease_under_burst_then_full_journal_retains_unresolved(tmp_path: Path) -> None:
    lease, base, original_row, overflow = await asyncio.to_thread(_with_unresolved_row, tmp_path)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = Event()
    counter = Lock()
    submissions = active = high_water = 0

    async def executor[T](work: Callable[[], T]) -> T:
        nonlocal submissions
        submissions += 1
        attempt = submissions

        def counted() -> T:
            nonlocal active, high_water
            with counter:
                active += 1
                high_water = max(high_water, active)
            try:
                if attempt == 1:
                    loop.call_soon_threadsafe(started.set)
                    assert release.wait(5), "fixture barrier was not released"
                return work()
            finally:
                with counter:
                    active -= 1

        return await asyncio.to_thread(counted)

    selected = ACTION

    def select_gate() -> FixtureEligibility:
        state = driver.snapshot()
        assert state is not None
        return FixtureEligibility(selected, selected.owner, state.revision, int(NOW.seconds), CONTEXT.expires_at)

    scope = _mock_scope(CONTEXT)
    source = EndpointJournalSource(IndependentMockEndpoint(BINDING, "bounded-fixture", lambda: NOW))
    driver = DetachedPrepared(lease, base, executor, select_gate, lambda: scope)

    def invoke():
        return run_detached_mock_gateway(REQUEST, driver, scope, lambda: CONTEXT, source)

    first = asyncio.create_task(invoke())
    try:
        # These are deadlock watchdogs, not resource/performance thresholds.
        await asyncio.wait_for(started.wait(), 5)
        burst = await asyncio.wait_for(asyncio.gather(*(invoke() for _ in range(_BURST))), 5)
        assert burst == [GatewayStatus.DENIED] * _BURST
        assert driver.busy and submissions == 1 and active == high_water == 1
        assert source.endpoint.invocations == 0
        with pytest.raises(FixtureUnavailable, match="already has a writer"):
            await asyncio.to_thread(SnapshotFile.reopen_expected, tmp_path)

        release.set()
        assert await asyncio.wait_for(first, 5) is GatewayStatus.AWAITING_MOCK_READBACK
        assert not driver.busy and active == 0 and high_water == 1 and submissions == 3
        assert source.endpoint.invocations == 1
        full = driver.snapshot()
        assert full is not None and len(full.rows) == full.capacity == 2

        # A distinct, independently selected owner has no resource conflict;
        # capacity alone refuses it. No worker starts or unresolved row is pruned.
        selected = overflow
        previous_bytes = await asyncio.to_thread(lease.path.read_bytes)
        assert await driver.reserve(overflow) == (Result.DENIED, None)
        assert submissions == 3 and driver.snapshot() is full
        assert await asyncio.to_thread(lease.path.read_bytes) == previous_bytes
    finally:
        release.set()
        if not first.done():
            await first
        await driver.close()

    assert submissions == 4 and active == 0 and high_water == 1
    reopened, recovered = await asyncio.to_thread(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered == full and recovered.rows[0] == original_row
        assert tuple(row.phase for row in recovered.rows) == (Phase.UNRESOLVED, Phase.DISPATCH_RISK)
        assert recovered.claims == {ACTION.nonce, original_row.action.nonce}
        assert recovered.in_flight == {ACTION.owner.resource, original_row.action.owner.resource}
        assert overflow.nonce not in recovered.claims and source.endpoint.invocations == 1
    finally:
        await asyncio.to_thread(reopened.close)
