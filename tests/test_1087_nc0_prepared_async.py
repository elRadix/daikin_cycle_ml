"""Offline Home Assistant executor tests for PREPARED-only journal transactions."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

import pytest
from homeassistant.core import HomeAssistant

from custom_components.daikin_cycle_ml.storage import native_control_snapshot_io
from tests import native_mock_prepared_async as prepared_async
from tests.native_mock_journal import FakeReservationStore, Fault, PersistStatus, Phase, Result
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

_T = TypeVar("_T")


async def test_real_ha_executor_writes_only_exact_prepared(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    expected, row = FakeReservationStore(BASE).reserve(ACTION, ELIGIBLE)
    assert expected is Result.PREPARED and row is not None
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    try:
        fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: ELIGIBLE)
        assert await fixture.reserve(ACTION) == (expected, row)
        assert await fixture.reserve(ACTION) == (Result.EXISTING, row)
        after = fixture.snapshot()
        assert after is not None and after.rows == (row,)
        assert row.phase is Phase.PREPARED and row.marker_revision is None
        assert after.claims == {ACTION.nonce} and after.in_flight == {ACTION.owner.resource}
        assert row.restore_original == ACTION.original and not after.act_claims
    finally:
        await fixture.close()
    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered == after
    finally:
        await hass.async_add_executor_job(reopened.close)


@pytest.mark.parametrize("cut", ["before-byte-work", "after-byte-work"])
@pytest.mark.parametrize("change", ["fence", "cancel", "owner"])
async def test_pending_prepared_never_publishes_after_lifecycle_or_owner_change(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut: str, change: str,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    selected = ELIGIBLE
    loop = asyncio.get_running_loop()
    main = threading.get_ident()
    started = asyncio.Event()
    release = threading.Event()
    original = prepared_async._save_transition

    def blocked(held: SnapshotFile, driver: object, plan: prepared_async.PlannedSnapshotTransition) -> prepared_async.ByteReplaceResult:
        assert threading.get_ident() != main  # Actual HA executor call, not simulated await.
        if cut == "after-byte-work":
            result = original(held, driver, plan)
        loop.call_soon_threadsafe(started.set)
        if not release.wait(5):
            pytest.fail("fixture failed to release blocked worker")
        return original(held, driver, plan) if cut == "before-byte-work" else result

    monkeypatch.setattr(prepared_async, "_save_transition", blocked)
    fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: selected)
    request = asyncio.create_task(fixture.reserve(ACTION))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        assert fixture.busy and fixture.snapshot() == BASE
        assert await fixture.reserve(replace(ACTION, action_id="competing")) == (Result.DENIED, None)
        with pytest.raises(FixtureUnavailable, match="already has a writer"):
            await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
        with pytest.raises(FixtureUnavailable, match="already has a driver"):
            DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: ELIGIBLE)
        with pytest.raises(FixtureUnavailable, match="already has a driver"):
            FakeReservationStore(BASE, persistence=lease)
        with pytest.raises(FixtureUnavailable, match="still draining"):
            await fixture.close()
        if change == "cancel":
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            assert fixture.busy and fixture.snapshot() is None
            with pytest.raises(FixtureUnavailable, match="still draining"):
                await fixture.close()
            with pytest.raises(FixtureUnavailable, match="detached driver must close"):
                await hass.async_add_executor_job(lease.close)
            with pytest.raises(FixtureUnavailable, match="already has a writer"):
                await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
        elif change == "owner":
            owner = replace(ACTION.owner, fence=replace(ACTION.owner.fence, generation=25))
            selected = replace(ELIGIBLE, current_owner=owner)
        else:
            fixture.fence()
            assert fixture.snapshot() is None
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
    assert await fixture.reserve(ACTION) == (Result.UNKNOWN, None)
    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 1 and len(recovered.rows) == 1
        assert recovered.rows[0].phase is Phase.PREPARED and recovered.rows[0].marker_revision is None
        assert recovered.rows[0].action == ACTION and recovered.claims == {ACTION.nonce}
    finally:
        await hass.async_add_executor_job(reopened.close)


async def test_lost_ack_keeps_exact_disk_row_but_never_publishes(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)

    calls = 0

    async def lose(work: Callable[[], _T]) -> _T:
        nonlocal calls
        calls += 1
        result = await hass.async_add_executor_job(work)
        if calls == 1:
            raise RuntimeError("controlled lost result")
        return result

    try:
        fixture = DetachedPrepared(lease, BASE, lose, lambda: ELIGIBLE)
        assert await fixture.reserve(ACTION) == (Result.UNKNOWN, None)
        assert fixture.snapshot() is None and not fixture.busy
        assert await fixture.reserve(ACTION) == (Result.UNKNOWN, None)
    finally:
        await fixture.close()
    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 1 and recovered.rows[0].phase is Phase.PREPARED
    finally:
        await hass.async_add_executor_job(reopened.close)


async def test_proven_failed_replace_leaves_no_prepared_record(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)

    def no_temporary(*_args: object, **_kwargs: object) -> None:
        raise OSError("fixture fails before replace")

    try:
        fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: ELIGIBLE)
        with monkeypatch.context() as cut:
            cut.setattr(native_control_snapshot_io, "NamedTemporaryFile", no_temporary)
            assert await fixture.reserve(ACTION) == (Result.BEFORE_COMMIT_FAILURE, None)
        assert not fixture.busy and fixture.snapshot() == BASE
    finally:
        await fixture.close()
    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered == BASE
    finally:
        await hass.async_add_executor_job(reopened.close)


@pytest.mark.parametrize("changed", ["origin", "snapshot"])
async def test_lost_origin_or_changed_before_bytes_never_reseed(
    hass: HomeAssistant, tmp_path: Path, changed: str,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    changed_file = lease._initialized if changed == "origin" else lease.path
    try:
        await hass.async_add_executor_job(changed_file.write_bytes, b"wrong")
        fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: ELIGIBLE)
        assert await fixture.reserve(ACTION) == (Result.UNKNOWN, None)
        assert fixture.snapshot() is None
        assert await fixture.reserve(ACTION) == (Result.UNKNOWN, None)
        assert await hass.async_add_executor_job(changed_file.read_bytes) == b"wrong"
    finally:
        await fixture.close()
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)


async def test_sync_claim_denies_both_sync_and_detached_competitors(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    try:
        # Bind at construction, before either possible driver has touched the bytes.
        sync = FakeReservationStore(BASE, persistence=lease)
        with pytest.raises(FixtureUnavailable, match="already has a driver"):
            FakeReservationStore(BASE, persistence=lease)
        with pytest.raises(FixtureUnavailable, match="already has a driver"):
            DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: ELIGIBLE)
        assert (await hass.async_add_executor_job(sync.reserve, ACTION, ELIGIBLE))[0] is Result.PREPARED
    finally:
        await hass.async_add_executor_job(lease.close)
    with pytest.raises(FixtureUnavailable, match="closed"):
        DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: ELIGIBLE)


async def test_detached_claim_denies_unbound_raw_operations_and_never_recycles_token(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, BASE)
    fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: ELIGIBLE)
    try:
        next_state = replace(BASE, revision=1)
        assert not await hass.async_add_executor_job(lease.current, BASE)
        assert await hass.async_add_executor_job(lease.save, BASE, next_state, Fault.NONE) is PersistStatus.UNKNOWN
        assert not await hass.async_add_executor_job(lease.current_detached, object(), BASE)
        wrong = await hass.async_add_executor_job(lease.save_detached, object(), BASE, next_state)
        assert wrong is PersistStatus.UNKNOWN
        with pytest.raises(FixtureUnavailable, match="driver mismatch"):
            await hass.async_add_executor_job(lease.close_detached, object())
        assert (await fixture.reserve(ACTION))[0] is Result.PREPARED
    finally:
        await fixture.close()
    with pytest.raises(FixtureUnavailable, match="closed"):
        FakeReservationStore(BASE, persistence=lease)
