"""Detached, PREPARED/MARK-only replay against the existing single fixture lease."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import partial

from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import CommitDisposition
from custom_components.daikin_cycle_ml.storage.native_control_snapshot_async import AsyncSnapshotIO, RunSync
from custom_components.daikin_cycle_ml.storage.native_control_snapshot_io import ByteReplaceResult
from tests.native_mock_journal import (
    Action, FakeReservationStore, FixtureEligibility, PersistStatus, Reservation, Result, SelectedMockScope, Snapshot,
)
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_plan import PlannedSnapshotTransition, plan_mark, plan_prepared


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
    """One fixture-loop owner over an existing held lease. No dispatch methods."""

    def __init__(
        self, lease: SnapshotFile, before: Snapshot, run_sync: RunSync,
        select: Callable[[], FixtureEligibility],
        select_scope: Callable[[], SelectedMockScope | None] | None = None,
    ) -> None:
        self._lease = lease
        self._bytes = AsyncSnapshotIO(lease.path, run_sync)
        self._driver = lease.attach_detached()
        self._run_sync = run_sync
        self._snapshot = before
        self._select = select
        self._select_scope = select_scope
        self._pending = False
        self._fenced = False

    @property
    def busy(self) -> bool:
        return self._bytes.busy or self._pending

    def snapshot(self) -> Snapshot | None:
        """Current loop-visible view only, not a byte reload or authorization."""
        return None if self._fenced else self._snapshot

    def fence(self) -> None:
        self._bytes.fence()
        self._fenced = True

    async def close(self) -> None:
        if self.busy:
            raise FixtureUnavailable("detached driver is still draining")
        self.fence()
        await self._run_sync(partial(self._lease.close_detached, self._driver))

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
