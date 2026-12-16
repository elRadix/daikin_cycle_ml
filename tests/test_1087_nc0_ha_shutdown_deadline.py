"""Real offline HA deadline cancellation must not release a running worker."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path
from typing import Protocol, TypeVar
from unittest.mock import patch

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import STOPPING_STAGE_SHUTDOWN_TIMEOUT, CoreState, HassJob, HomeAssistant, callback

from tests.native_mock_journal import Fault, PersistStatus, Phase, Result, Snapshot
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_journal import MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

_T = TypeVar("_T")

class _FutureStatus(Protocol):
    def done(self) -> bool: ...

    def cancelled(self) -> bool: ...


async def _run_child(root: Path, cut: str) -> None:
    hass = HomeAssistant(str(root))
    await hass.async_start()
    loop = asyncio.get_running_loop()
    main_thread = threading.get_ident()
    verify_entered, verify_exited = asyncio.Event(), asyncio.Event()
    started_shutdown, stop_event, job_cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()
    let_worker_exit = threading.Event()
    verify_futures: list[_FutureStatus] = []
    calls: list[str] = []
    submissions = 0
    gate = ELIGIBLE

    blocked_submission = 3 if cut == "verify" else 2

    class BlockedFixture(SnapshotFile):
        def hold_active_worker(self) -> None:
            assert threading.get_ident() != main_thread and self._saving
            loop.call_soon_threadsafe(verify_entered.set)
            assert let_worker_exit.wait(5)

        def _current(self, snapshot: Snapshot) -> bool:
            if cut == "verify" and submissions == blocked_submission:
                # current_detached already acquired the fixture's active I/O flag.
                self.hold_active_worker()
            return super()._current(snapshot)

        def _replace(self, blob: bytes, fault: Fault) -> PersistStatus:
            result = super()._replace(blob, fault)
            if cut == "late-marker-ack" and submissions == blocked_submission:
                # Exact risk bytes have committed, but no direct response.
                assert result is PersistStatus.COMMITTED
                self.hold_active_worker()
            return result

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        attempt = submissions

        def run() -> _T:
            try:
                return work()
            finally:
                if attempt == blocked_submission:
                    loop.call_soon_threadsafe(verify_exited.set)

        future = hass.async_add_executor_job(run)
        if attempt == blocked_submission:
            verify_futures.append(future)
        return await future

    lease = await hass.async_add_executor_job(BlockedFixture.create_pristine, root, BASE)
    driver = DetachedPrepared(lease, BASE, executor, lambda: gate, lambda: MARK_SCOPE)

    def fake_callback(_row: object) -> str:
        calls.append("unexpected")
        return "unexpected"

    async def attempt_handoff() -> None:
        nonlocal gate
        assert (await driver.reserve(ACTION))[0] is Result.PREPARED
        gate = MARK
        allowance = await driver.mark_for_final(ACTION, MARK_SCOPE)
        assert allowance is not None
        gate = replace(MARK, expected_revision=2)
        if await driver.verify_final(allowance):
            driver.consume_final(allowance, ACTION, fake_callback)

    async def early_shutdown() -> None:
        driver.fence()
        started_shutdown.set()
        try:
            await verify_exited.wait()
        except asyncio.CancelledError:
            job_cancelled.set()
            raise

    @callback
    def on_stop(_event: object) -> None:
        stop_event.set()

    hass.async_add_shutdown_job(HassJob(early_shutdown))
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, on_stop)
    attempt = asyncio.create_task(attempt_handoff())
    try:
        await asyncio.wait_for(verify_entered.wait(), 5)
        assert driver.busy and len(verify_futures) == 1 and not verify_futures[0].done()
        real_timeout = hass.timeout.async_timeout
        forced_deadline = asyncio.timeout(None)

        def stage_timeout(seconds: float) -> object:
            # Substitute only HA's first deadline with the real cancellable
            # asyncio timeout; Stage 2 background cancellation is unpatched.
            return forced_deadline if seconds == STOPPING_STAGE_SHUTDOWN_TIMEOUT else real_timeout(seconds)

        with patch.object(hass.timeout, "async_timeout", side_effect=stage_timeout):
            stopping = asyncio.create_task(hass.async_stop())
            await asyncio.wait_for(started_shutdown.wait(), 5)
            assert driver.busy and not job_cancelled.is_set() and not stop_event.is_set()
            forced_deadline.reschedule(loop.time())
            await asyncio.wait_for(stopping, 5)

        assert job_cancelled.is_set() and stop_event.is_set()
        assert verify_futures[0].cancelled() and hass.state is CoreState.stopped
        with pytest.raises(asyncio.CancelledError):
            await attempt
        assert not verify_exited.is_set() and not calls
        # The earlier bridge reported false idle here (local bff9e3f).
        # The executor Future is canceled, but the ticket still pins the slot.
        assert driver.busy and driver.snapshot() is None
        with pytest.raises(FixtureUnavailable, match="still draining"):
            await driver.close()
        assert driver.busy and submissions == blocked_submission
        with pytest.raises(FixtureUnavailable, match="still draining"):
            await asyncio.to_thread(lease.close_detached, driver._driver)
        with pytest.raises(FixtureUnavailable, match="already has a writer"):
            await asyncio.to_thread(SnapshotFile.reopen_expected, root)
    finally:
        let_worker_exit.set()
        await asyncio.wait_for(verify_exited.wait(), 5)
        assert not driver.busy
        await driver.close()

    assert not calls and submissions == blocked_submission + 1
    print(json.dumps({"ha": version("homeassistant"), "future": "cancelled", "attempt": "cancelled",
                      "early_job": "timed-out", "thread": "exited-after-core-stop", "busy_before_exit": True,
                      "lease_during_io": "held", "calls": calls}))


@pytest.mark.parametrize("cut", ["verify", "late-marker-ack"])  # type: ignore[untyped-decorator]
def test_real_ha_shutdown_deadline_cancels_future_not_running_thread(tmp_path: Path, cut: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "tests.test_1087_nc0_ha_shutdown_deadline", str(tmp_path), cut],
        capture_output=True, text=True, timeout=25, check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert json.loads(result.stdout.splitlines()[-1]) == {
        "ha": version("homeassistant"), "future": "cancelled", "attempt": "cancelled", "early_job": "timed-out",
        "thread": "exited-after-core-stop", "busy_before_exit": True, "lease_during_io": "held", "calls": [],
    }
    lease, recovered = SnapshotFile.reopen_expected(tmp_path)
    with lease:
        assert recovered.revision == 2 and recovered.claims == {ACTION.nonce}
        assert recovered.in_flight == {ACTION.owner.resource}
        row, = recovered.rows
        assert row.phase is Phase.DISPATCH_RISK and row.admission is None


if __name__ == "__main__":
    asyncio.run(_run_child(Path(sys.argv[1]), sys.argv[2]))
