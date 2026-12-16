"""One direct ACK can nominate one inert final handoff; reads cannot."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

import pytest
from homeassistant.core import HomeAssistant

from custom_components.daikin_cycle_ml.storage.native_control_snapshot_async import RunSync
from tests.native_mock_journal import FixtureEligibility, Phase, Reservation, Result, SelectedMockScope
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared, FinalAllowance
from tests.test_1087_native_mock_journal import MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

_T = TypeVar("_T")


class Selected:
    def __init__(self) -> None:
        self.gate = ELIGIBLE
        self.scope = MARK_SCOPE
        self.scope_override: Callable[[], SelectedMockScope] | None = None

    def read_gate(self) -> FixtureEligibility:
        return self.gate

    def read_scope(self) -> SelectedMockScope:
        return self.scope if self.scope_override is None else self.scope_override()


@asynccontextmanager
async def opened(
    hass: HomeAssistant, path: Path, run: RunSync | None = None,
) -> AsyncIterator[tuple[DetachedPrepared, Selected, SnapshotFile]]:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, path, BASE)
    current = Selected()
    fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job if run is None else run,
                               current.read_gate, current.read_scope)
    try:
        assert (await fixture.reserve(ACTION))[0] is Result.PREPARED
        current.gate = MARK
        yield fixture, current, lease
    finally:
        fixture.fence()
        async with asyncio.timeout(5):
            while fixture.busy:
                await asyncio.sleep(0)
        await fixture.close()


async def _armed(fixture: DetachedPrepared, current: Selected) -> FinalAllowance:
    allowance = await fixture.mark_for_final(ACTION, MARK_SCOPE)
    assert allowance is not None
    current.gate = replace(MARK, expected_revision=2)
    return allowance


async def test_exact_allowance_counts_once_synchronously_and_leaves_unresolved_risk(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, current, _):
        allowance = await _armed(fixture, current)
        assert not await fixture.verify_final(replace(allowance))  # equal fields, wrong identity
        assert await fixture.verify_final(allowance)
        assert fixture.busy
        counted = []

        def once(row: Reservation) -> str:
            counted.append(row)
            assert fixture.consume_final(allowance, ACTION, once) is None  # reentrant duplicate
            assert fixture.busy
            return "mock receipt only"

        assert fixture.consume_final(allowance, ACTION, once) == "mock receipt only"
        assert fixture.consume_final(allowance, ACTION, once) is None
        assert not await fixture.verify_final(allowance)
        assert not fixture.busy
        assert counted == [allowance.row]
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    current = Selected()
    current.gate = replace(MARK, expected_revision=2)
    reader = DetachedPrepared(lease, recovered, hass.async_add_executor_job, current.read_gate, current.read_scope)
    try:
        assert recovered.rows == (allowance.row,)
        assert recovered.rows[0].phase is Phase.DISPATCH_RISK
        assert recovered.rows[0].admission is None  # No durable outcome was asserted.
        assert await reader.mark_for_final(ACTION, MARK_SCOPE) is None
        assert not await reader.verify_final(allowance)
        assert reader.consume_final(allowance, ACTION, lambda _: pytest.fail("recovered fake call")) is None
    finally:
        await reader.close()


@pytest.mark.parametrize("stage", ["armed", "verified", "transfer", "premature", "verify-twice"])
async def test_allowance_has_one_owner_task_and_one_loop_turn(
    hass: HomeAssistant, tmp_path: Path, stage: str,
) -> None:
    async with opened(hass, tmp_path) as (fixture, current, _):
        allowance = await _armed(fixture, current)
        def invoke(_row: Reservation) -> None:
            pytest.fail("expired or premature fake call")

        if stage == "premature":
            assert fixture.consume_final(allowance, ACTION, invoke) is None
        elif stage == "armed":
            await asyncio.sleep(0)
        elif stage == "transfer":
            assert not await asyncio.create_task(fixture.verify_final(allowance))
        else:
            assert await fixture.verify_final(allowance)
            if stage == "verify-twice":
                assert not await fixture.verify_final(allowance)
            else:
                await asyncio.sleep(0)
        assert fixture.consume_final(allowance, ACTION, invoke) is None
        assert not await fixture.verify_final(allowance)
        assert not fixture.busy


@pytest.mark.parametrize("change", ["action", "route", "clock", "deadline", "rev", "owner", "fence", "selector"])
async def test_current_reselection_denies_and_consumes_before_callback(
    hass: HomeAssistant, tmp_path: Path, change: str,
) -> None:
    async with opened(hass, tmp_path) as (fixture, current, _):
        allowance = await _armed(fixture, current)
        assert await fixture.verify_final(allowance)
        action = ACTION
        if change == "action":
            action = replace(ACTION, fingerprint="wrong")
        elif change == "route":
            current.scope = replace(MARK_SCOPE, binding=replace(MARK_SCOPE.binding, source_revision=99))
        elif change == "clock":
            current.gate = replace(current.gate, now=MARK.now - 1)
        elif change == "deadline":
            current.gate = replace(current.gate, now=MARK.expires_at)
        elif change == "rev":
            current.gate = replace(current.gate, expected_revision=99)
        elif change == "owner":
            owner = replace(ACTION.owner, fence=replace(ACTION.owner.fence, generation=99))
            current.gate = replace(current.gate, current_owner=owner)
        elif change == "fence":
            def close_gate():
                fixture.fence()
                return MARK_SCOPE
            current.scope_override = close_gate
        else:
            def bad_selector():
                raise ValueError("unavailable selector")
            current.scope_override = bad_selector
        def invoke(_row: Reservation) -> None:
            pytest.fail("refused fake call")

        assert fixture.consume_final(allowance, action, invoke) is None
        current.gate, current.scope, current.scope_override = replace(MARK, expected_revision=2), MARK_SCOPE, None
        assert fixture.consume_final(allowance, ACTION, invoke) is None
        assert not fixture.busy


@pytest.mark.parametrize("gap", ["ack-lost", "origin-lost", "wrong-bytes"])
async def test_lost_reply_or_missing_exact_bytes_cannot_arm_or_rearm(
    hass: HomeAssistant, tmp_path: Path, gap: str,
) -> None:
    calls = 0

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal calls
        calls += 1
        step = calls

        def inject() -> _T:
            if step == 3 and gap != "ack-lost":
                # Real off-loop fixture change immediately before the bounded verification.
                if gap == "origin-lost":
                    (tmp_path / "mock-journal.initialized").unlink()
                else:
                    (tmp_path / "mock-journal.json").write_bytes(b"corrupt")
            return work()

        result = await hass.async_add_executor_job(inject)
        if step == 2 and gap == "ack-lost":
            raise ValueError("lost direct MARK result")
        return result

    async with opened(hass, tmp_path, executor) as (fixture, current, _):
        if gap == "ack-lost":
            assert await fixture.mark_for_final(ACTION, MARK_SCOPE) is None
        else:
            allowance = await _armed(fixture, current)
            assert not await fixture.verify_final(allowance)
            assert fixture.consume_final(allowance, ACTION, lambda _: pytest.fail("unverified fake call")) is None
        assert fixture.snapshot() is None
        assert await fixture.mark_for_final(ACTION, MARK_SCOPE) is None


async def test_cancelled_verification_keeps_lease_until_real_worker_finishes(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    calls = 0
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal calls
        calls += 1
        if calls != 3:
            return await hass.async_add_executor_job(work)

        def blocked():
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                pytest.fail("test never released verification")
            return work()

        return await hass.async_add_executor_job(blocked)

    async with opened(hass, tmp_path, executor) as (fixture, current, lease):
        async def verify_inline() -> FinalAllowance | None:
            allowance = await _armed(fixture, current)
            return allowance if await fixture.verify_final(allowance) else None

        request = asyncio.create_task(verify_inline())
        try:
            await asyncio.wait_for(entered.wait(), 5)
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            assert fixture.busy and fixture.snapshot() is None
            with pytest.raises(FixtureUnavailable, match="still draining"):
                await fixture.close()
            with pytest.raises(FixtureUnavailable, match="detached driver must close"):
                await hass.async_add_executor_job(lease.close)
        finally:
            release.set()


@pytest.mark.parametrize("kind", ["raise", "async"])
async def test_faulting_or_non_synchronous_fake_callback_never_gets_a_retry(
    hass: HomeAssistant, tmp_path: Path, kind: str,
) -> None:
    async with opened(hass, tmp_path) as (fixture, current, _):
        allowance = await _armed(fixture, current)
        assert await fixture.verify_final(allowance)
        calls = []

        async def not_run() -> None:
            pytest.fail("non-synchronous callback body must not execute")

        def issue(_row: Reservation):
            calls.append(kind)
            if kind == "raise":
                raise ValueError("mock callback failed")
            return not_run()

        assert fixture.consume_final(allowance, ACTION, issue) is None
        assert fixture.consume_final(allowance, ACTION, issue) is None
        assert calls == [kind]


async def test_foreign_thread_cannot_retire_live_owner_allowance(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, current, _):
        allowance = await _armed(fixture, current)
        assert await fixture.verify_final(allowance)
        foreign = []

        def no_owner_loop() -> None:
            foreign.append(fixture.consume_final(allowance, ACTION, lambda _: "unexpected"))

        thread = threading.Thread(target=no_owner_loop)
        thread.start()
        # The synthetic contention must not yield the valid owner task's turn.
        thread.join(timeout=2)
        assert foreign == [None] and not thread.is_alive()
        assert fixture.consume_final(allowance, ACTION, lambda _: "live owner only") == "live owner only"


async def test_fence_during_possible_fake_call_withholds_even_a_positive_receipt(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, current, _):
        allowance = await _armed(fixture, current)
        assert await fixture.verify_final(allowance)
        calls = []

        def interrupted(row: Reservation) -> str:
            calls.append(row)
            fixture.fence()
            return "positive transport receipt"

        assert fixture.consume_final(allowance, ACTION, interrupted) is None
        assert fixture.consume_final(allowance, ACTION, interrupted) is None
        assert calls == [allowance.row]
