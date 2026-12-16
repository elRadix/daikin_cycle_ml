"""Detached test replay against one existing protected fixture lease."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from functools import partial
from inspect import isawaitable, iscoroutine
from typing import TypeVar

from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import CommitDisposition
from custom_components.daikin_cycle_ml.storage.native_control_snapshot_async import AsyncSnapshotIO, RunSync
from custom_components.daikin_cycle_ml.storage.native_control_snapshot_io import ByteReplaceResult
from tests.native_mock_journal import (
    Action, FakeReservationStore, FixtureEligibility, PersistStatus, Phase, Reservation, Result, SelectedMockScope, Snapshot,
)
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_plan import PlannedSnapshotTransition, plan_mark, plan_prepared


_T = TypeVar("_T")


@dataclass(frozen=True, slots=True, eq=False)
class FinalAllowance:
    """Identity-bound, volatile record of this fixture's original MARK reply."""

    row: Reservation
    _snapshot: Snapshot
    _driver: object
    _task: object


class _FinalPhase(Enum):
    ARMED = auto()
    VERIFYING = auto()
    VERIFIED = auto()


def _save_transition(lease: SnapshotFile, driver: object, plan: PlannedSnapshotTransition) -> ByteReplaceResult:
    """One bounded off-loop call: compare existing bytes and try persistence."""
    status = lease.save_detached(driver, plan.before, plan.after)
    if status is PersistStatus.COMMITTED and lease.current_detached(driver, plan.after):
        return ByteReplaceResult(CommitDisposition.ACKED, True)
    if status is PersistStatus.REFUSED_BEFORE_COMMIT and lease.current_detached(driver, plan.before):
        return ByteReplaceResult(CommitDisposition.BEFORE_COMMIT_FAILURE, True)
    # A reread never upgrades an absent ACK; also reject a poisoned fixture lease.
    return ByteReplaceResult(CommitDisposition.UNKNOWN, False)


class DetachedPrepared:
    """One fixture-loop owner over a held lease; any final count is synthetic."""

    def __init__(
        self, lease: SnapshotFile, before: Snapshot, run_sync: RunSync,
        select: Callable[[], FixtureEligibility],
        select_scope: Callable[[], SelectedMockScope | None] | None = None,
    ) -> None:
        self._loop = asyncio.get_running_loop()
        self._lease = lease
        self._bytes = AsyncSnapshotIO(lease.path, run_sync)
        self._driver = lease.attach_detached()
        self._run_sync = run_sync
        self._snapshot = before
        self._select = select
        self._select_scope = select_scope
        self._pending = False
        self._fenced = False
        self._allowance: FinalAllowance | None = None
        self._final_phase: _FinalPhase | None = None
        self._closing: asyncio.Task[Exception | None] | None = None

    @property
    def busy(self) -> bool:
        return (
            self._bytes.busy or self._pending or self._allowance is not None
            or (self._closing is not None and not self._closing.done())
        )

    def snapshot(self) -> Snapshot | None:
        """Current loop-visible view only, not a byte reload or authorization."""
        return None if self._fenced else self._snapshot

    def fence(self) -> None:
        self._bytes.fence()
        self._fenced = True
        self._clear_allowance()

    async def close(self) -> None:
        if not self._on_owner_loop():
            raise FixtureUnavailable("detached driver belongs to another event loop")
        if self._closing is None:
            if self.busy:
                raise FixtureUnavailable("detached driver is still draining")
            # No new byte operation can start as soon as closure is submitted.
            self.fence()
            self._closing = self._loop.create_task(self._close_worker())
        error = await asyncio.shield(self._closing)
        if error is not None:
            raise FixtureUnavailable("detached lease close was not acknowledged") from error

    async def _close_worker(self) -> Exception | None:
        # Even with an eager loop, acquire a strong task reference before I/O.
        await asyncio.sleep(0)
        try:
            await self._run_sync(partial(self._lease.close_detached, self._driver))
        except Exception as error:
            # Keep failures as a result so a cancelled observer cannot leave an
            # unhandled Task exception, and a later waiter never resubmits.
            return error
        return None

    def _selected(self) -> FixtureEligibility | None:
        try:
            choice = self._select()
        except Exception:
            return None
        return choice if type(choice) is FixtureEligibility else None

    async def reserve(self, action: Action) -> tuple[Result, Reservation | None]:
        if self._fenced:
            return Result.UNKNOWN, None
        if self.busy or action.act_key is not None or not FakeReservationStore._claim_text(action.nonce):
            return Result.DENIED, None
        selected = self._selected()
        if selected is None:
            return Result.DENIED, None

        planned = plan_prepared(self._snapshot, action, selected, None)
        if not isinstance(planned, PlannedSnapshotTransition):
            return planned

        return await self._commit(planned, Result.PREPARED, selected)

    def _selected_scope(self) -> SelectedMockScope | None:
        if self._select_scope is None:
            return None
        try:
            choice = self._select_scope()
        except Exception:
            return None
        return choice if type(choice) is SelectedMockScope else None

    async def mark(self, action: Action, declared: SelectedMockScope) -> tuple[Result, Reservation | None]:
        """Persist risk facts for a prepared Ask; never arm a handoff."""
        if self._fenced:
            return Result.UNKNOWN, None
        if self.busy or action.act_key is not None or not FakeReservationStore._claim_text(action.nonce):
            return Result.DENIED, None
        selected = self._selected()
        scope = self._selected_scope()
        if (selected is None or scope is None or not FakeReservationStore._scope_valid(action, declared)
                or not FakeReservationStore._scope_valid(action, scope)
                or scope != declared or scope.now.seconds != selected.now):
            return Result.DENIED, None
        planned = plan_mark(self._snapshot, action, selected, scope, None)
        if not isinstance(planned, PlannedSnapshotTransition):
            return planned

        return await self._commit(planned, Result.DISPATCH_RISK, selected)

    async def _commit(
        self, planned: PlannedSnapshotTransition, success: Result, selected: FixtureEligibility,
    ) -> tuple[Result, Reservation | None]:
        self._pending = True
        try:
            result = await self._bytes._replace_once(partial(_save_transition, self._lease, self._driver, planned))
            current = self._selected()
            scope = planned.row.marker_scope
            latest_scope = self._selected_scope() if scope is not None else None
            if (result is CommitDisposition.UNKNOWN or self._fenced or current is None
                    or current.current_owner != selected.current_owner or current.selected_action != planned.row.action
                    or current.expected_revision != planned.before.revision or current.expires_at != selected.expires_at
                    or type(current.now) is not int or not selected.now <= current.now < selected.expires_at
                    or (scope is not None and (
                        current.now != scope.now.seconds or latest_scope is None or latest_scope != scope
                        or not FakeReservationStore._scope_valid(planned.row.action, latest_scope)
                    ))):
                self.fence()
                return Result.UNKNOWN, None
            if result is CommitDisposition.BEFORE_COMMIT_FAILURE:
                return Result.BEFORE_COMMIT_FAILURE, None
            self._snapshot = planned.after
            return success, planned.row
        except (Exception, asyncio.CancelledError):
            self.fence()
            raise
        finally:
            self._pending = False


    def _clear_allowance(self) -> None:
        self._allowance = None
        self._final_phase = None

    def _expire(self, allowance: FinalAllowance, phase: _FinalPhase) -> None:
        if self._allowance is allowance and self._final_phase is phase:
            self._clear_allowance()

    def _on_owner_loop(self) -> bool:
        try:
            return asyncio.get_running_loop() is self._loop
        except RuntimeError:
            return False

    def _same_final_owner(self, allowance: FinalAllowance) -> bool:
        return (
            allowance._task is asyncio.current_task()
            and allowance._driver is self._driver
            and allowance._snapshot is self._snapshot
            and not self._fenced
        )

    async def mark_for_final(self, action: Action, declared: SelectedMockScope) -> FinalAllowance | None:
        """Opt in to one same-task experiment, only after an original live MARK ACK."""
        if not self._on_owner_loop():
            return None
        task = asyncio.current_task()
        if task is None:
            return None
        status, row = await self.mark(action, declared)
        if (status is not Result.DISPATCH_RISK or row is None
                or not any(known is row for known in self._snapshot.rows)):
            return None
        allowance = FinalAllowance(row, self._snapshot, self._driver, task)
        self._allowance = allowance
        self._final_phase = _FinalPhase.ARMED
        asyncio.get_running_loop().call_soon(self._expire, allowance, _FinalPhase.ARMED)
        return allowance

    async def verify_final(self, allowance: FinalAllowance) -> bool:
        """Verify exact durable bytes once, only for the existing live allowance."""
        if not self._on_owner_loop() or self._allowance is not allowance:
            return False
        if self._final_phase is not _FinalPhase.ARMED or not self._same_final_owner(allowance):
            self._clear_allowance()
            return False
        self._final_phase = _FinalPhase.VERIFYING
        self._pending = True
        try:
            verified = await self._bytes._single_operation(partial(
                self._lease.current_detached, self._driver, allowance._snapshot,
            ))
            if verified is not True or self._allowance is not allowance or not self._same_final_owner(allowance):
                self.fence()
                return False
            self._final_phase = _FinalPhase.VERIFIED
            asyncio.get_running_loop().call_soon(self._expire, allowance, _FinalPhase.VERIFIED)
            return True
        except (Exception, asyncio.CancelledError):
            self.fence()
            raise
        finally:
            self._pending = False

    def consume_final(
        self, allowance: FinalAllowance, action: Action, invoke: Callable[[Reservation], _T],
    ) -> _T | None:
        """Consume before fallible checks; one synchronous inert callback, no I/O."""
        if not self._on_owner_loop() or self._allowance is not allowance:
            return None
        phase = self._final_phase
        self._clear_allowance()
        if phase is not _FinalPhase.VERIFIED or not self._same_final_owner(allowance):
            return None
        row = allowance.row
        if (
            type(action) is not Action or row.action != action or row.phase is not Phase.DISPATCH_RISK
            or row.marker_revision != allowance._snapshot.revision or row.marker_scope is None or row.marked_at is None
        ):
            return None
        self._pending = True
        try:
            gate = self._selected()
            scope = self._selected_scope()
            if (
                gate is None or scope is None or not self._same_final_owner(allowance)
                or gate.selected_action != action or gate.current_owner != action.owner
                or type(gate.expected_revision) is not int or gate.expected_revision != row.marker_revision
                or type(gate.expires_at) is not int or gate.expires_at != row.expires_at
                or type(gate.now) is not int or not row.marked_at <= gate.now < row.expires_at
                or not FakeReservationStore._scope_valid(action, scope) or scope.now.seconds != gate.now
                or scope.binding != row.marker_scope.binding or scope.limits != row.marker_scope.limits
            ):
                return None
            result = invoke(row)
            if isawaitable(result):
                if iscoroutine(result):
                    result.close()
                return None
            return result if self._same_final_owner(allowance) else None
        except Exception:
            return None
        finally:
            self._pending = False
