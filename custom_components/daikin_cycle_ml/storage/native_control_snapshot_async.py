"""One-operation async bridge for private snapshot bytes, not a journal owner."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from enum import Enum, auto
from functools import partial
from pathlib import Path
from threading import Lock
from typing import Protocol, TypeVar

from ..engine.native_control_journal_contract import CommitDisposition
from .native_control_snapshot_io import ByteReplaceResult, read_capped, replace_bytes

_T = TypeVar("_T")
_NO_RESULT = object()


class RunSync(Protocol):
    """Run off-loop; return the exact submitted function result after completion."""

    def __call__(self, work: Callable[[], _T], /) -> Awaitable[_T]: ...


class _WorkPhase(Enum):
    PENDING = auto()
    STARTED = auto()
    FINISHED = auto()
    DROPPED = auto()


class _TaskState(Protocol):
    def done(self) -> bool: ...


class _WorkTicket:
    """One protected body; asyncio cancellation is not worker completion."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._phase = _WorkPhase.PENDING
        self._outcome: object = _NO_RESULT
        # These fields belong to the owning loop; hold the port task strongly.
        self.task: _TaskState
        self.abandoned = False

    def drop_if_pending(self) -> None:
        with self._lock:
            if self._phase is _WorkPhase.PENDING:
                self._phase = _WorkPhase.DROPPED

    def run(self, work: Callable[[], _T]) -> _T | None:
        with self._lock:
            if self._phase is not _WorkPhase.PENDING:
                return None
            self._phase = _WorkPhase.STARTED
        outcome: object = _NO_RESULT
        try:
            result = work()
            outcome = result
            return result
        finally:
            # The protected work itself ended; no loop callback is required.
            with self._lock:
                self._outcome = outcome
                self._phase = _WorkPhase.FINISHED

    def returned(self, outcome: object) -> bool:
        with self._lock:
            return self._phase is _WorkPhase.FINISHED and self._outcome is outcome

    @property
    def no_work_left(self) -> bool:
        with self._lock:
            return self._phase in (_WorkPhase.FINISHED, _WorkPhase.DROPPED)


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
        self._worker: _WorkTicket | None = None
        self._fenced = False

    @property
    def busy(self) -> bool:
        """Whether the worker still occupies this bridge's sole slot."""
        self._check_loop()
        worker = self._worker
        if worker is not None and worker.abandoned and worker.task.done() and worker.no_work_left:
            self._worker = None
        return self._worker is not None

    def _check_loop(self) -> None:
        if asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("snapshot bridge belongs to another event loop")

    def fence(self) -> None:
        """Permanently stop this bridge on stop, epoch change or uncertain I/O."""
        self._check_loop()
        self._fenced = True
        if self._worker is not None:
            self._worker.drop_if_pending()

    async def _single_operation(self, work: Callable[[], _T]) -> _T | None:
        self._check_loop()
        if self._fenced or self.busy:
            return None
        worker = _WorkTicket()
        self._worker = worker

        async def run() -> _T | None:
            try:
                # Bind the task reference before an eager loop can run the port.
                await asyncio.sleep(0)
                if self._fenced:
                    return None
                return await self._run_sync(partial(worker.run, work))
            except Exception:
                # The executor may have completed a write before losing its result.
                self.fence()
                return None

        task = self._loop.create_task(run())
        worker.task = task
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError:
            self.fence()
            worker.abandoned = True
            raise
        if not worker.returned(result):
            # A settled port must not release a running body or substitute a
            # different result after completion. A pending body is retired.
            self.fence()
            worker.abandoned = True
            return None
        self._worker = None
        return None if self._fenced else result

    async def replace(self, payload: bytes) -> CommitDisposition:
        """Return a live byte outcome; never authorize a device operation."""
        return await self._replace_once(partial(replace_bytes, self._path, payload))

    async def _replace_once(self, work: Callable[[], ByteReplaceResult]) -> CommitDisposition:
        """Complete one bounded byte operation under the same worker fence."""
        self._check_loop()
        if self._fenced:
            return CommitDisposition.UNKNOWN
        if self.busy:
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
        if self._fenced or self.busy:
            return None
        result = await self._single_operation(partial(read_capped, self._path, limit))
        if type(result) is bytes:
            return result
        if result is not None:
            self._fenced = True
        return None
