"""Offline HA executor evidence for a durable MARK with no dispatch permit."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

import pytest
from homeassistant.core import HomeAssistant

from tests import native_mock_prepared_async as detached
from tests.native_mock_journal import FakeReservationStore, Phase, Result
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_journal import AUTHORITY, MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

_T = TypeVar("_T")


async def test_exact_detached_marker_is_durable_without_handoff(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    gate = ELIGIBLE
    scope = MARK_SCOPE
    fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: gate, lambda: scope)
    try:
        assert await fixture.mark(ACTION, MARK_SCOPE) == (Result.DENIED, None)
        assert (await fixture.reserve(ACTION))[0] is Result.PREPARED
        gate = replace(MARK, expected_revision=0)
        assert await fixture.mark(ACTION, MARK_SCOPE) == (Result.DENIED, None)
        gate = MARK
        scope = replace(scope, binding=replace(scope.binding, endpoint=replace(scope.binding.endpoint, channel="other")))
        assert await fixture.mark(ACTION, MARK_SCOPE) == (Result.DENIED, None)
        scope = MARK_SCOPE
        status, marked = await fixture.mark(ACTION, MARK_SCOPE)
        assert status is Result.DISPATCH_RISK and marked is not None
        assert marked.phase is Phase.DISPATCH_RISK and marked.marker_revision == 2
        assert marked.marked_at == MARK.now and marked.marker_scope == MARK_SCOPE
        assert marked.admission is None and marked.restore is None
        assert await fixture.mark(ACTION, MARK_SCOPE) == (Result.EXISTING, marked)

        sync = FakeReservationStore(BASE, authority=AUTHORITY)
        assert (await hass.async_add_executor_job(sync.reserve, ACTION, ELIGIBLE))[0] is Result.PREPARED
        assert await hass.async_add_executor_job(sync.mark_correlated_dispatch_risk, ACTION, MARK, MARK_SCOPE) == (
            status, marked,
        )
        assert sync.snapshot == fixture.snapshot()
    finally:
        await fixture.close()

    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 2 and recovered.rows == (marked,)
        assert recovered.claims == {ACTION.nonce} and recovered.in_flight == {ACTION.owner.resource}
        reader = FakeReservationStore(recovered, persistence=reopened, authority=AUTHORITY)
        assert await hass.async_add_executor_job(reader.read_exact, ACTION) == marked
        assert reader._handoff_permits == {}  # Reopened read never mints a permit.
    finally:
        await hass.async_add_executor_job(reopened.close)


@pytest.mark.parametrize("cut", ["before-byte-work", "after-byte-work"])
@pytest.mark.parametrize("change", ["cancel", "fence", "scope"])
async def test_interrupted_mark_can_persist_risk_but_never_publish_ack(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut: str, change: str,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    gate, scope = ELIGIBLE, MARK_SCOPE
    fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: gate, lambda: scope)
    assert (await fixture.reserve(ACTION))[0] is Result.PREPARED
    gate = MARK
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    original = detached._save_transition

    def blocked(held: SnapshotFile, driver: object, plan: detached.PlannedSnapshotTransition) -> detached.ByteReplaceResult:
        if cut == "after-byte-work":
            result = original(held, driver, plan)
        loop.call_soon_threadsafe(started.set)
        if not release.wait(5):
            pytest.fail("fixture failed to release blocked worker")
        return original(held, driver, plan) if cut == "before-byte-work" else result

    monkeypatch.setattr(detached, "_save_transition", blocked)
    request = asyncio.create_task(fixture.mark(ACTION, MARK_SCOPE))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        assert fixture.busy
        assert await fixture.mark(ACTION, MARK_SCOPE) == (Result.DENIED, None)
        if change == "cancel":
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            assert fixture.busy
        elif change == "fence":
            fixture.fence()
        else:
            scope = replace(scope, binding=replace(scope.binding, source_revision=scope.binding.source_revision + 1))
    finally:
        release.set()
        try:
            if change != "cancel":
                assert await request == (Result.UNKNOWN, None)
            async with asyncio.timeout(5):
                while fixture.busy:
                    await asyncio.sleep(0)
        finally:
            await fixture.close()
    assert fixture.snapshot() is None
    assert await fixture.mark(ACTION, MARK_SCOPE) == (Result.UNKNOWN, None)
    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 2 and recovered.rows[0].phase is Phase.DISPATCH_RISK
        assert recovered.rows[0].marker_scope == MARK_SCOPE and recovered.rows[0].admission is None
        reader = FakeReservationStore(recovered, persistence=reopened, authority=AUTHORITY)
        assert reader._handoff_permits == {}
    finally:
        await hass.async_add_executor_job(reopened.close)


async def test_lost_marker_executor_reply_keeps_durable_risk_without_authorization(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    gate = ELIGIBLE
    calls = 0

    async def lose_second(work: Callable[[], _T]) -> _T:
        nonlocal calls
        calls += 1
        result = await hass.async_add_executor_job(work)
        if calls == 2:
            raise RuntimeError("controlled lost MARK acknowledgment")
        return result

    fixture = DetachedPrepared(lease, BASE, lose_second, lambda: gate, lambda: MARK_SCOPE)
    try:
        assert (await fixture.reserve(ACTION))[0] is Result.PREPARED
        gate = MARK
        assert await fixture.mark(ACTION, MARK_SCOPE) == (Result.UNKNOWN, None)
        assert await fixture.mark(ACTION, MARK_SCOPE) == (Result.UNKNOWN, None)
        assert fixture.snapshot() is None and calls == 2
    finally:
        await fixture.close()
    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 2 and recovered.rows[0].phase is Phase.DISPATCH_RISK
        reader = FakeReservationStore(recovered, persistence=reopened, authority=AUTHORITY)
        assert reader._handoff_permits == {}
    finally:
        await hass.async_add_executor_job(reopened.close)


async def test_scope_selector_fences_before_late_receipt_is_published(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    gate = ELIGIBLE
    samples = 0

    def select_scope():
        nonlocal samples
        samples += 1
        if samples == 2:
            fixture.fence()
        return MARK_SCOPE

    fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: gate, select_scope)
    try:
        assert (await fixture.reserve(ACTION))[0] is Result.PREPARED
        gate = MARK
        assert await fixture.mark(ACTION, MARK_SCOPE) == (Result.UNKNOWN, None)
        assert fixture.snapshot() is None
    finally:
        await fixture.close()
