"""Deterministic capacity and contention evidence, not a production latency SLA."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

import pytest
from homeassistant.core import HomeAssistant

from tests.native_mock_journal import Action, FakeReservationStore, FixtureEligibility, Phase, Result, Snapshot
from tests.native_mock_journal_file import ROWS_LIMIT, SIZE_LIMIT, FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_journal import MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, ELIGIBLE

_T = TypeVar("_T")


def _actions() -> tuple[Action, ...]:
    return (
        ACTION,
        *(replace(ACTION, action_id=f"max-action-{index}", nonce=f"max-nonce-{index}",
                  owner=replace(ACTION.owner, resource=replace(ACTION.owner.resource, installation_id=f"install-{index}")))
          for index in range(1, ROWS_LIMIT)),
    )


def _gate(action: Action, revision: int) -> FixtureEligibility:
    return replace(ELIGIBLE, selected_action=action, current_owner=action.owner, expected_revision=revision)


def _fill(directory: Path, actions: tuple[Action, ...], cap: int) -> Snapshot:
    base = Snapshot(capacity=cap, current_owners=tuple(action.owner for action in actions))
    with SnapshotFile.create_pristine(directory, base) as lease:
        fixture = FakeReservationStore(base, persistence=lease)
        for revision, action in enumerate(actions[:cap]):
            assert fixture.reserve(action, _gate(action, revision))[0] is Result.PREPARED
        return fixture.snapshot


async def test_cap_plus_one_keeps_payload_claims_and_all_unresolved_rows(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    actions = _actions()
    # Leave an independently selected, free resource to isolate the row cap
    # from the separate (same numeric maximum) owner-table cap.
    cap = ROWS_LIMIT - 1
    full = await hass.async_add_executor_job(_fill, tmp_path, actions, cap)
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    assert recovered == full and full.revision == len(full.rows) == len(full.claims) == cap
    candidate = actions[-1]
    assert candidate.owner.resource not in full.in_flight and candidate.nonce not in full.claims
    assert len(full.current_owners) == ROWS_LIMIT
    gate = _gate(candidate, full.revision)
    # Exact same qualified inputs fit when only row capacity is increased.
    assert FakeReservationStore(replace(full, capacity=ROWS_LIMIT)).reserve(candidate, gate)[0] is Result.PREPARED
    before_bytes = await hass.async_add_executor_job(lease.path.read_bytes)
    submissions = 0

    async def counted(job: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        return await hass.async_add_executor_job(job)

    driver = DetachedPrepared(lease, recovered, counted, lambda: gate)
    try:
        assert await driver.reserve(candidate) == (Result.DENIED, None)
        assert submissions == 0 and driver.snapshot() is recovered
        assert await hass.async_add_executor_job(lease.path.read_bytes) == before_bytes
    finally:
        await driver.close()
    assert 0 < len(before_bytes) <= SIZE_LIMIT
    reopened, current = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert current == full and all(row.phase is Phase.PREPARED for row in current.rows)
        assert current.claims == full.claims and current.in_flight == full.in_flight
    finally:
        await hass.async_add_executor_job(reopened.close)


async def test_maximum_rows_one_worker_no_queue_while_loop_heartbeats(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    actions = _actions()
    full = await hass.async_add_executor_job(_fill, tmp_path, actions, ROWS_LIMIT)
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    assert recovered == full and full.revision == len(full.rows) == len(full.claims) == len(full.in_flight) == ROWS_LIMIT
    before_bytes = await hass.async_add_executor_job(lease.path.read_bytes)
    assert 0 < len(before_bytes) <= SIZE_LIMIT
    gate = _gate(ACTION, full.revision)
    loop = asyncio.get_running_loop()
    main_thread = threading.get_ident()
    started = asyncio.Event()
    release = threading.Event()
    worker_threads: list[int] = []
    submissions = 0

    async def blocked_once(job: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        if submissions != 1:
            return await hass.async_add_executor_job(job)

        def run() -> _T:
            worker_threads.append(threading.get_ident())
            loop.call_soon_threadsafe(started.set)
            assert release.wait(5), "fixture failed to release blocked worker"
            return job()

        return await hass.async_add_executor_job(run)

    driver = DetachedPrepared(lease, recovered, blocked_once, lambda: gate, lambda: MARK_SCOPE)
    marking = asyncio.create_task(driver.mark(ACTION, MARK_SCOPE))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        assert driver.busy and driver.snapshot() is recovered
        assert worker_threads and worker_threads[0] != main_thread
        # The heartbeat is a deterministic loop callback, not a timing SLA.
        pulses: list[int] = []
        for batch in range(4):
            pulse = loop.create_future()
            loop.call_soon(pulse.set_result, batch)
            pulses.append(await pulse)
            statuses = await asyncio.gather(*(driver.reserve(action) for action in actions))
            assert statuses == [(Result.DENIED, None)] * ROWS_LIMIT
        assert pulses == [0, 1, 2, 3] and submissions == 1
        assert await hass.async_add_executor_job(lease.path.read_bytes) == before_bytes
        with pytest.raises(FixtureUnavailable, match="already has a writer"):
            await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
        with pytest.raises(FixtureUnavailable, match="still draining"):
            await driver.close()
        assert submissions == 1
    finally:
        release.set()
        try:
            outcome, marked = await asyncio.wait_for(marking, timeout=5)
            assert outcome is Result.DISPATCH_RISK and marked is not None
            assert driver.snapshot() == replace(full, revision=full.revision + 1, rows=(marked, *full.rows[1:]))
            assert submissions == 1
        finally:
            await driver.close()

    reopened, current = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert current == replace(full, revision=full.revision + 1, rows=(marked, *full.rows[1:]))
        assert current.claims == full.claims and current.in_flight == full.in_flight
        assert 0 < len(await hass.async_add_executor_job(reopened.path.read_bytes)) <= SIZE_LIMIT
    finally:
        await hass.async_add_executor_job(reopened.close)
