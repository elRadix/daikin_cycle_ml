"""Lifecycle and one-worker tests for the inert async byte bridge."""

import asyncio
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import CommitDisposition
from custom_components.daikin_cycle_ml.storage import native_control_snapshot_async as async_io
from custom_components.daikin_cycle_ml.storage.native_control_snapshot_io import MAX_SNAPSHOT_BYTES, ByteReplaceResult

_T = TypeVar("_T")


async def test_live_direct_receipt_and_capped_recovery_are_distinct(tmp_path: Path) -> None:
    disk = tmp_path / "snapshot.json"
    io = async_io.AsyncSnapshotIO(disk, asyncio.to_thread)
    assert not io.busy
    assert await io.replace(b"1234") is CommitDisposition.ACKED
    assert not io.busy
    assert await io.replace(b"x" * (MAX_SNAPSHOT_BYTES + 1)) is CommitDisposition.BEFORE_COMMIT_FAILURE
    assert await io.read(2) == b"123"  # Capped exact bytes, not a commit receipt.


async def test_fence_before_work_starts_never_submits(tmp_path: Path) -> None:
    disk = tmp_path / "snapshot.json"
    submitted = False

    async def run(work: Callable[[], _T]) -> _T:
        nonlocal submitted
        submitted = True
        return await asyncio.to_thread(work)

    io = async_io.AsyncSnapshotIO(disk, run)
    task = asyncio.create_task(io.replace(b"new"))
    # Queue the lifecycle change after replace claims the slot but before its worker runs.
    asyncio.get_running_loop().call_soon(io.fence)
    assert await task is CommitDisposition.UNKNOWN
    assert not submitted and not disk.exists()
    assert await io.replace(b"second") is CommitDisposition.UNKNOWN


@pytest.mark.parametrize("cut", ["before-byte-work", "after-byte-work"])
@pytest.mark.parametrize("interrupt", ["stop", "cancel"])
async def test_stalled_executor_never_queues_retry_or_yields_late_ack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut: str, interrupt: str,
) -> None:
    disk = tmp_path / "snapshot.json"
    disk.write_bytes(b"old")
    started = asyncio.Event()
    drained = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    main_thread = threading.get_ident()
    original_replace = async_io.replace_bytes
    submissions = 0

    def blocked_replace(path: Path, payload: bytes) -> ByteReplaceResult:
        assert threading.get_ident() != main_thread
        if cut == "after-byte-work":
            result = original_replace(path, payload)
        loop.call_soon_threadsafe(started.set)
        if not release.wait(5):
            pytest.fail("fixture did not release executor thread")
        return original_replace(path, payload) if cut == "before-byte-work" else result

    async def run(work: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        try:
            return await asyncio.to_thread(work)
        finally:
            drained.set()

    monkeypatch.setattr(async_io, "replace_bytes", blocked_replace)
    io = async_io.AsyncSnapshotIO(disk, run)
    request = asyncio.create_task(io.replace(b"new"))
    try:
        # The event loop is responsive while a real worker thread is held.
        await asyncio.wait_for(started.wait(), timeout=5)
        assert not release.is_set() and io.busy
        assert disk.read_bytes() == (b"old" if cut == "before-byte-work" else b"new")
        assert await io.replace(b"competing") is CommitDisposition.BEFORE_COMMIT_FAILURE
        assert await io.read(64) is None
        assert submissions == 1
        if interrupt == "cancel":
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            assert io.busy
        else:
            io.fence()
            assert io.busy
        assert await io.replace(b"retry") is CommitDisposition.UNKNOWN
        assert await io.read(64) is None
        assert submissions == 1
    finally:
        release.set()
        await asyncio.wait_for(drained.wait(), timeout=5)
    if interrupt == "stop":
        assert await request is CommitDisposition.UNKNOWN
    else:
        # Worker returned; let the independently owned task's done callback
        # release its slot, which may be one event-loop turn later.
        async with asyncio.timeout(5):
            while io.busy:
                await asyncio.sleep(0)
    assert not io.busy and disk.read_bytes() == b"new"
    assert await io.replace(b"retry") is CommitDisposition.UNKNOWN
    # Fresh instance only after the actual worker has drained; only a read is performed.
    reopened = async_io.AsyncSnapshotIO(disk, asyncio.to_thread)
    assert await reopened.read(64) == b"new"
    assert submissions == 1


async def test_lost_executor_result_fences_even_if_bytes_committed(tmp_path: Path) -> None:
    disk = tmp_path / "snapshot.json"

    async def run(work: Callable[[], _T]) -> _T:
        await asyncio.to_thread(work)
        raise RuntimeError("unobserved worker completion")

    io = async_io.AsyncSnapshotIO(disk, run)
    assert await io.replace(b"committed") is CommitDisposition.UNKNOWN
    assert disk.read_bytes() == b"committed" and not io.busy
    assert await io.replace(b"must not try") is CommitDisposition.UNKNOWN
    assert await io.read(64) is None


async def test_read_failure_returns_no_bytes_and_fences(tmp_path: Path) -> None:
    disk = tmp_path / "missing.json"
    io = async_io.AsyncSnapshotIO(disk, asyncio.to_thread)
    assert await io.read(64) is None
    assert await io.replace(b"must not initialize") is CommitDisposition.UNKNOWN
    assert not disk.exists()


@pytest.mark.parametrize("receipt", [
    ByteReplaceResult(CommitDisposition.ACKED, False),
    ByteReplaceResult(CommitDisposition.UNKNOWN, True),
])
async def test_unusable_byte_result_fences(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, receipt: ByteReplaceResult,
) -> None:
    monkeypatch.setattr(async_io, "replace_bytes", lambda *_: receipt)
    io = async_io.AsyncSnapshotIO(tmp_path / "snapshot.json", asyncio.to_thread)
    assert await io.replace(b"ignored") is CommitDisposition.UNKNOWN
    assert await io.replace(b"retry") is CommitDisposition.UNKNOWN


async def test_unexpected_read_payload_is_neither_a_snapshot_nor_ack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(async_io, "read_capped", lambda *_: {"revision": 1})
    io = async_io.AsyncSnapshotIO(tmp_path / "snapshot.json", asyncio.to_thread)
    assert await io.read(64) is None
    assert await io.replace(b"retry") is CommitDisposition.UNKNOWN


async def test_foreign_loop_cannot_operate_or_reset_scope(tmp_path: Path) -> None:
    disk = tmp_path / "snapshot.json"
    io = async_io.AsyncSnapshotIO(disk, asyncio.to_thread)
    with pytest.raises(RuntimeError, match="another event loop"):
        await asyncio.to_thread(lambda: asyncio.run(io.replace(b"alien")))
    assert not disk.exists()
    assert await io.replace(b"local") is CommitDisposition.ACKED


async def test_eager_loop_does_not_invoke_port_before_claiming_the_slot(tmp_path: Path) -> None:
    disk = tmp_path / "snapshot.json"
    loop = asyncio.get_running_loop()
    factory = loop.get_task_factory()

    async def run(work: Callable[[], _T]) -> _T:
        assert io.busy
        return await asyncio.to_thread(work)

    io = async_io.AsyncSnapshotIO(disk, run)
    loop.set_task_factory(asyncio.eager_task_factory)
    try:
        assert await io.replace(b"new") is CommitDisposition.ACKED
        assert not io.busy
    finally:
        loop.set_task_factory(factory)


async def test_worker_return_cannot_open_slot_before_unknown_result_is_consumed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    disk = tmp_path / "snapshot.json"
    contender = None
    submissions = 0

    async def run(work: Callable[[], _T]) -> _T:
        nonlocal contender, submissions
        submissions += 1
        result = await asyncio.to_thread(work)
        if contender is None:
            contender = asyncio.create_task(io.replace(b"must not submit"))
        return result

    monkeypatch.setattr(async_io, "replace_bytes", lambda *_: ByteReplaceResult(CommitDisposition.UNKNOWN, True))
    io = async_io.AsyncSnapshotIO(disk, run)
    assert await io.replace(b"uncertain") is CommitDisposition.UNKNOWN
    assert contender is not None
    assert await contender in (CommitDisposition.BEFORE_COMMIT_FAILURE, CommitDisposition.UNKNOWN)
    assert submissions == 1 and not io.busy
