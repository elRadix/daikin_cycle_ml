"""Actual offline HA stop stages; only the child owns the inert journal."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Never, TypeVar

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_CLOSE, EVENT_HOMEASSISTANT_FINAL_WRITE, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, Event, HassJob, HomeAssistant, callback

from tests.native_mock_journal import FakeReservationStore, Phase, Result
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_journal import MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

_T = TypeVar("_T")


async def _run_child(root: Path, cancel_waiter: bool) -> None:
    hass = HomeAssistant(str(root))
    await hass.async_start()
    assert hass.state is CoreState.running
    loop = asyncio.get_running_loop()
    main_thread = threading.get_ident()
    entered, fenced = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    stages: list[str] = []
    worker_effects: list[str] = []
    callbacks: list[str] = []
    submissions = 0
    gate = ELIGIBLE

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        attempt = submissions

        def run() -> _T:
            if attempt != 3:
                return work()
            assert threading.get_ident() != main_thread
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(5), "child never released its single worker"
            result = work()
            worker_effects.append("verify-finished")
            return result

        return await hass.async_add_executor_job(run)

    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, root, BASE)
    driver = DetachedPrepared(lease, BASE, executor, lambda: gate, lambda: MARK_SCOPE)

    def fake_callback(_row: object) -> str:
        callbacks.append("unexpected")
        return "unexpected"

    async def attempt_handoff() -> str:
        nonlocal gate
        assert (await driver.reserve(ACTION))[0] is Result.PREPARED
        gate = MARK
        allowance = await driver.mark_for_final(ACTION, MARK_SCOPE)
        assert allowance is not None
        gate = replace(MARK, expected_revision=2)
        if await driver.verify_final(allowance):
            driver.consume_final(allowance, ACTION, fake_callback)
            return "unexpected"
        return "verification-withheld"

    # Drain before returning from HA's pre-STOP job. This is deliberately not
    # a claim that arbitrary listeners or the HA executor drain automatically.
    async def early_shutdown() -> None:
        driver.fence()
        stages.append("early-fence")
        fenced.set()
        async with asyncio.timeout(5):
            while driver.busy:
                await asyncio.sleep(0)
        assert worker_effects == ["verify-finished"]
        stages.append("executor-drained")
        await driver.close()
        stages.append("lease-closed")

    @callback
    def record(event: Event[Mapping[str, Never]]) -> None:
        assert not driver.busy
        assert driver.snapshot() is None
        stages.append(str(event.event_type))

    hass.async_add_shutdown_job(HassJob(early_shutdown))
    for name in (EVENT_HOMEASSISTANT_STOP, EVENT_HOMEASSISTANT_FINAL_WRITE, EVENT_HOMEASSISTANT_CLOSE):
        hass.bus.async_listen_once(name, record)

    attempt = asyncio.create_task(attempt_handoff())
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        assert driver.busy and submissions == 3
        # The marker is already committed, before the held post-MARK verify.
        before = await hass.async_add_executor_job(lease.path.read_bytes)
        stopping = asyncio.create_task(hass.async_stop())
        try:
            await asyncio.wait_for(fenced.wait(), timeout=5)
            assert stages == ["early-fence"] and hass.state is CoreState.running
            assert driver.busy and driver.snapshot() is None and not worker_effects
            if cancel_waiter:
                attempt.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await attempt
                assert driver.busy and not worker_effects
            else:
                assert not attempt.done()
            with pytest.raises(FixtureUnavailable, match="already has a writer"):
                await hass.async_add_executor_job(SnapshotFile.reopen_expected, root)
            assert not callbacks and submissions == 3
        finally:
            release.set()
            await asyncio.wait_for(stopping, timeout=7)

        if not cancel_waiter:
            assert await attempt == "verification-withheld"
        assert str(hass.state) == str(CoreState.stopped)
        assert stages == [
            "early-fence", "executor-drained", "lease-closed",
            EVENT_HOMEASSISTANT_STOP, EVENT_HOMEASSISTANT_FINAL_WRITE, EVENT_HOMEASSISTANT_CLOSE,
        ]
        assert lease.path.read_bytes() == before and not callbacks and submissions == 4
        print(json.dumps({"stages": stages, "effects": worker_effects, "cancelled": attempt.cancelled(), "calls": callbacks}))
    finally:
        release.set()


@pytest.mark.parametrize("cut", ["drain", "cancel-waiter"])  # type: ignore[untyped-decorator]
def test_real_ha_core_shutdown_fences_then_drains_without_handoff(tmp_path: Path, cut: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "tests.test_1087_nc0_ha_core_lifecycle_ordering", str(tmp_path), cut],
        capture_output=True, text=True, timeout=25, check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert json.loads(result.stdout.splitlines()[-1]) == {
        "stages": [
            "early-fence", "executor-drained", "lease-closed",
            EVENT_HOMEASSISTANT_STOP, EVENT_HOMEASSISTANT_FINAL_WRITE, EVENT_HOMEASSISTANT_CLOSE,
        ],
        "effects": ["verify-finished"],
        "cancelled": cut == "cancel-waiter",
        "calls": [],
    }
    # Parent has no HA loop or live driver from the stopped child.
    lease, recovered = SnapshotFile.reopen_expected(tmp_path)
    with lease:
        assert recovered.revision == 2 and recovered.claims == {ACTION.nonce}
        assert recovered.in_flight == {ACTION.owner.resource}
        reader = FakeReservationStore(recovered, persistence=lease)
        row = reader.read_exact(ACTION)
        assert row is not None and row.phase is Phase.DISPATCH_RISK and row.admission is None
        assert not reader._handoff_permits and lease.current(recovered)


if __name__ == "__main__":
    asyncio.run(_run_child(Path(sys.argv[1]), cancel_waiter=(sys.argv[2] == "cancel-waiter")))
