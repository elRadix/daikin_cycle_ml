"""Real HA shutdown deadlines must not misreport a pending or active close body."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from typing import TypeVar
from unittest.mock import patch

import pytest
from tests.native_mock_journal import Phase, Result, Snapshot
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.test_1087_native_mock_journal import MARK, MARK_SCOPE
from tests.test_1087_nc0_ha_shutdown_deadline import _FutureStatus
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

from homeassistant.core import STOPPING_STAGE_SHUTDOWN_TIMEOUT, CoreState, HassJob, HomeAssistant
from tests.native_mock_prepared_async import DetachedPrepared

_T = TypeVar("_T")


def _read_only(root: Path) -> Snapshot:
    opened, recovered = SnapshotFile.reopen_expected(root)
    with opened:
        assert opened.current(recovered)
        return recovered


async def _run_child(root: Path, cut: str) -> None:
    hass = HomeAssistant(str(root))
    await hass.async_start()
    loop = asyncio.get_running_loop()
    main_thread = threading.get_ident()
    early_started, early_cancelled = asyncio.Event(), asyncio.Event()
    entered, exited = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    close_futures: list[_FutureStatus] = []
    effects: list[str] = []
    submissions = 0

    class BlockedClose(SnapshotFile):
        def _close(self) -> None:
            assert threading.get_ident() != main_thread
            effects.append("entered-close")
            if cut == "pending":
                # Only test-side disposal after the refused worker should reach here.
                super()._close()
                effects.append("fd-closed")
                return
            if cut == "after-fd":
                super()._close()
                effects.append("fd-closed")
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(5)
            if cut == "before-fd":
                super()._close()
                effects.append("fd-closed")

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        attempt = submissions

        def run() -> _T:
            try:
                if attempt == 3 and cut == "pending":
                    loop.call_soon_threadsafe(entered.set)
                    assert release.wait(5)
                return work()
            finally:
                if attempt == 3:
                    loop.call_soon_threadsafe(exited.set)

        future = hass.async_add_executor_job(run)
        if attempt == 3:
            close_futures.append(future)
        return await future

    gate = ELIGIBLE
    lease = await hass.async_add_executor_job(BlockedClose.create_pristine, root, BASE)
    driver = DetachedPrepared(lease, BASE, executor, lambda: gate, lambda: MARK_SCOPE)
    assert (await driver.reserve(ACTION))[0] is Result.PREPARED
    gate = MARK
    assert (await driver.mark(ACTION, MARK_SCOPE))[0] is Result.DISPATCH_RISK
    known = driver.snapshot()
    assert known is not None and not driver.busy and submissions == 2

    async def early_shutdown() -> None:
        early_started.set()
        try:
            # Join the pre-existing single shielded close; don't submit a second.
            await driver.close()
        except asyncio.CancelledError:
            early_cancelled.set()
            raise

    hass.async_add_shutdown_job(HassJob(early_shutdown))
    closing = asyncio.create_task(driver.close())
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert driver.busy and driver.snapshot() is None
        assert submissions == 3 and len(close_futures) == 1 and not close_futures[0].done()
        real_timeout = hass.timeout.async_timeout
        forced_deadline = asyncio.timeout(None)

        def stage_timeout(seconds: float) -> object:
            return forced_deadline if seconds == STOPPING_STAGE_SHUTDOWN_TIMEOUT else real_timeout(seconds)

        with patch.object(hass.timeout, "async_timeout", side_effect=stage_timeout):
            stopping = asyncio.create_task(hass.async_stop())
            await asyncio.wait_for(early_started.wait(), 5)
            assert not early_cancelled.is_set()
            forced_deadline.reschedule(loop.time())
            await asyncio.wait_for(stopping, 5)

        assert early_cancelled.is_set() and close_futures[0].cancelled()
        assert hass.state is CoreState.stopped and not exited.is_set()
        with pytest.raises(asyncio.CancelledError):
            await closing
        early_busy = driver.busy
        assert early_busy is (cut != "pending") and driver.snapshot() is None
        assert await driver.reserve(ACTION) == (Result.UNKNOWN, None)
        assert await driver.mark_for_final(ACTION, MARK_SCOPE) is None
        with pytest.raises(asyncio.CancelledError):
            await driver.close()
        assert submissions == 3
        if cut in ("pending", "before-fd"):
            assert effects == ([] if cut == "pending" else ["entered-close"])
            with pytest.raises(FixtureUnavailable, match="already has a writer"):
                await asyncio.to_thread(_read_only, root)
        else:
            assert effects == ["entered-close", "fd-closed"]
            assert await asyncio.to_thread(_read_only, root) == known
    finally:
        release.set()
        await asyncio.wait_for(exited.wait(), 5)

    assert not driver.busy and submissions == 3
    before_disposal = list(effects)
    if cut == "pending":
        assert before_disposal == []
        with pytest.raises(FixtureUnavailable, match="already has a writer"):
            await asyncio.to_thread(_read_only, root)
        await asyncio.to_thread(lease.close_detached, driver._driver)  # Test owner disposes the refused lease.
    assert effects == ["entered-close", "fd-closed"]
    assert await asyncio.to_thread(_read_only, root) == known
    # Late physical closure cannot change the prior waiter's result or retry.
    with pytest.raises(asyncio.CancelledError):
        await driver.close()
    assert submissions == 3
    print(json.dumps({"ha": version("homeassistant"), "close_submissions": submissions - 2,
                      "close_effects": effects, "future": "cancelled", "early_job": "timed-out",
                      "early_busy": early_busy, "effects_before_disposal": before_disposal,
                      "cold_phase": known.rows[0].phase.name}))


@pytest.mark.parametrize("cut", ["pending", "before-fd", "after-fd"])  # type: ignore[untyped-decorator]
def test_real_ha_deadline_close_receipt_can_cancel_while_thread_still_runs(tmp_path: Path, cut: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "tests.test_1087_nc0_ha_close_deadline", str(tmp_path), cut],
        capture_output=True, text=True, timeout=25, check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert json.loads(result.stdout.splitlines()[-1]) == {
        "ha": version("homeassistant"), "close_submissions": 1, "close_effects": ["entered-close", "fd-closed"],
        "future": "cancelled", "early_job": "timed-out", "early_busy": cut != "pending",
        "effects_before_disposal": [] if cut == "pending" else ["entered-close", "fd-closed"],
        "cold_phase": "DISPATCH_RISK",
    }
    recovered = _read_only(tmp_path)
    assert recovered.revision == 2 and recovered.claims == {ACTION.nonce}
    assert recovered.in_flight == {ACTION.owner.resource}
    row, = recovered.rows
    assert row.phase is Phase.DISPATCH_RISK and row.admission is None


async def test_substituted_close_result_is_not_original_ticket_acknowledgement(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    calls = 0

    async def executor(work):
        nonlocal calls
        calls += 1
        await hass.async_add_executor_job(work)
        return object()  # A settled port may lose or substitute the actual receipt.

    driver = DetachedPrepared(lease, BASE, executor, lambda: ELIGIBLE)
    for _ in range(2):
        with pytest.raises(FixtureUnavailable, match="was not acknowledged"):
            await driver.close()
    assert calls == 1 and not driver.busy and driver.snapshot() is None
    assert await hass.async_add_executor_job(_read_only, tmp_path) == BASE


if __name__ == "__main__":
    asyncio.run(_run_child(Path(sys.argv[1]), sys.argv[2]))
