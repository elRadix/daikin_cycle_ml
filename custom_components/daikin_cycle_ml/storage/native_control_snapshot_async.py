"""One-operation async bridge for private snapshot bytes, not a journal owner."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import Protocol, TypeVar

from ..engine.native_control_journal_contract import CommitDisposition
from .native_control_snapshot_io import ByteReplaceResult, read_capped, replace_bytes

_T = TypeVar("_T")


class RunSync(Protocol):
    """Run off-loop and settle only once the submitted function has finished."""

    def __call__(self, work: Callable[[], _T], /) -> Awaitable[_T]: ...


class AsyncSnapshotIO:
    """Loop-local, no queue, no setup hook and no autonomous reopen.

    The caller owns an exclusive external lease until the worker has finished,
    including after cancellation or lifecycle invalidation. It must not replace
    this bridge under a new epoch while the old worker is outstanding. Even an
    exact subsequent disk read cannot revive an earlier commit acknowledgement.
    """

    def __init__(self, path: Path, run_sync: RunSync) -> None:
        self._loop = asyncio.get_running_loop()
        self._path = path
        self._run_sync = run_sync
        self._worker: object | None = None  # Hold the typed task strongly, without consuming its result.
        self._fenced = False

    @property
    def busy(self) -> bool:
        """Whether the worker still occupies this bridge's sole slot."""
        self._check_loop()
        return self._worker is not None

    def _check_loop(self) -> None:
        if asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("snapshot bridge belongs to another event loop")

    def fence(self) -> None:
        """Permanently stop this bridge on stop, epoch change or uncertain I/O."""
        self._check_loop()
        self._fenced = True

    async def _single_operation(self, work: Callable[[], _T]) -> _T | None:
        async def run() -> _T | None:
            try:
                # Store the strong task reference before an eager loop can run the port.
                await asyncio.sleep(0)
                if self._fenced:
                    return None
                return await self._run_sync(work)
            except Exception:
                # The executor may have completed a write before losing its result.
                self._fenced = True
                return None

        task = self._loop.create_task(run())
        self._worker = task
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError:
            self._fenced = True
            task.add_done_callback(self._release_worker)
            raise
        self._release_worker(task)
        return None if self._fenced else result

    def _release_worker(self, _completed: object) -> None:
        self._worker = None

    async def replace(self, payload: bytes) -> CommitDisposition:
        """Return a live byte outcome; never authorize a device operation."""
        return await self._replace_once(partial(replace_bytes, self._path, payload))

    async def _replace_once(self, work: Callable[[], ByteReplaceResult]) -> CommitDisposition:
        """Complete one bounded byte operation under the same worker fence."""
        self._check_loop()
        if self._fenced:
            return CommitDisposition.UNKNOWN
        if self._worker is not None:
            return CommitDisposition.BEFORE_COMMIT_FAILURE
        result = await self._single_operation(work)
        if (
            type(result) is not ByteReplaceResult
            or result.cleanup_ok is not True
            or (
                result.disposition is not CommitDisposition.ACKED
                and result.disposition is not CommitDisposition.BEFORE_COMMIT_FAILURE
            )
        ):
            self._fenced = True
            return CommitDisposition.UNKNOWN
        return result.disposition

    async def read(self, limit: int) -> bytes | None:
        """Return capped bytes when idle and live, without any commit status."""
        self._check_loop()
        if self._fenced or self._worker is not None:
            return None
        result = await self._single_operation(partial(read_capped, self._path, limit))
        if type(result) is bytes:
            return result
        if result is not None:
            self._fenced = True
        return None
