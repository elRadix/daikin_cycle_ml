"""One coordinated disposal of the protected offline NC0 fixture lease."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import pytest
from homeassistant.core import HomeAssistant

from tests.native_mock_journal import Result
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

_T = TypeVar("_T")


@pytest.mark.parametrize("cancel_both", [False, True])
async def test_cancelled_and_duplicate_close_waiters_share_one_worker_and_hold_lease(
    hass: HomeAssistant, tmp_path: Path, cancel_both: bool,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    invocations = 0

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal invocations
        assert fixture.busy  # The close task owns the slot before OS work.
        invocations += 1

        def blocked():
            loop.call_soon_threadsafe(started.set)
            if not release.wait(5):
                pytest.fail("fixture close worker was not released")
            return work()

        return await hass.async_add_executor_job(blocked)

    fixture = DetachedPrepared(lease, BASE, executor, lambda: ELIGIBLE)
    first = asyncio.create_task(fixture.close())
    second = asyncio.create_task(fixture.close())
    try:
        await asyncio.wait_for(started.wait(), 5)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        if cancel_both:
            second.cancel()
            with pytest.raises(asyncio.CancelledError):
                await second
        assert fixture.busy and fixture.snapshot() is None
        assert await fixture.reserve(ACTION) == (Result.UNKNOWN, None)
        with pytest.raises(FixtureUnavailable, match="already has a writer"):
            await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
        assert invocations == 1
    finally:
        release.set()
        if not cancel_both:
            await second
        await fixture.close()
    assert not fixture.busy and invocations == 1
    new_lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered == BASE
    finally:
        await hass.async_add_executor_job(new_lease.close)


@pytest.mark.parametrize("after_real_close", [False, True])
async def test_close_transport_failure_is_sticky_and_never_resubmits(
    hass: HomeAssistant, tmp_path: Path, after_real_close: bool,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    invocations = 0

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal invocations
        invocations += 1
        if after_real_close:
            await hass.async_add_executor_job(work)
        raise ValueError("controlled close result failure")

    fixture = DetachedPrepared(lease, BASE, executor, lambda: ELIGIBLE)
    try:
        for _ in range(2):
            with pytest.raises(FixtureUnavailable, match="close was not acknowledged"):
                await fixture.close()
        assert invocations == 1 and not fixture.busy
        assert fixture.snapshot() is None
        if not after_real_close:
            with pytest.raises(FixtureUnavailable, match="already has a writer"):
                await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
        else:
            opened, exact = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
            try:
                assert exact == BASE
            finally:
                await hass.async_add_executor_job(opened.close)
    finally:
        # Test-only disposal after the negative check. The fixture did not retry.
        await hass.async_add_executor_job(lease.close_detached, fixture._driver)


async def test_foreign_event_loop_cannot_close_a_live_detached_driver(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: ELIGIBLE)
    try:
        with pytest.raises(FixtureUnavailable, match="another event loop"):
            await hass.async_add_executor_job(lambda: asyncio.run(fixture.close()))
        assert fixture.snapshot() == BASE
    finally:
        await fixture.close()
