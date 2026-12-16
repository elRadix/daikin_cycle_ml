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
from tests.native_mock_detached_restore import DetachedRestoreSelection, restore_prepared_eligibility
from tests.native_mock_journal import (
    Action, AdmittedEvent, CorrelatedMockReadback, FakeReservationStore, FixtureEligibility, FixtureSource, PersistStatus,
    Phase, Reservation, RestoreRequest, Result, SelectedMockScope, Snapshot,
)
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_plan import (
    PlannedSnapshotTransition, plan_admission, plan_confirmed, plan_mark, plan_prepared, plan_restore_prepared,
)


_T = TypeVar("_T")


@dataclass(frozen=True, slots=True, eq=False)
class FinalAllowance:
    """Identity-bound, volatile record of this fixture's original MARK reply."""

    row: Reservation
    _snapshot: Snapshot
    _driver: object
    _task: object


@dataclass(frozen=True, slots=True, eq=False)
class AdmissionWitness:
    """Exact spent-attempt evidence; it cannot start or confirm anything."""

    _allowance: FinalAllowance
    _gate: FixtureEligibility
    _scope: SelectedMockScope

    @property
    def row(self) -> Reservation:
        return self._allowance.row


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
        *,
        source: FixtureSource | None = None,
        select_restore: Callable[[], DetachedRestoreSelection | None] | None = None,
    ) -> None:
        self._loop = asyncio.get_running_loop()
        self._lease = lease
        self._bytes = AsyncSnapshotIO(lease.path, run_sync)
        self._driver = lease.attach_detached()
        self._run_sync = run_sync
        self._snapshot = before
        self._select = select
        self._select_scope = select_scope
        self._source = source
        self._select_restore = select_restore
        self._pending = False
        self._fenced = False
        self._allowance: FinalAllowance | None = None
        self._final_phase: _FinalPhase | None = None
        self._admission_witness: AdmissionWitness | None = None
        self._confirmable: tuple[Snapshot, Reservation] | None = None
        self._restore_basis: tuple[Snapshot, Reservation] | None = None
        self._closing: asyncio.Task[Exception | None] | None = None

    @property
    def busy(self) -> bool:
        return (
            self._bytes.busy or self._pending or self._allowance is not None or self._admission_witness is not None
            or (self._closing is not None and not self._closing.done())
        )

    def snapshot(self) -> Snapshot | None:
        """Current loop-visible view only, not a byte reload or authorization."""
        return None if self._fenced else self._snapshot

    def fence(self) -> None:
        self._bytes.fence()
        self._fenced = True
        self._clear_allowance()
        self._admission_witness = None
        self._confirmable = None
        self._restore_basis = None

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
        *, exact_scope: SelectedMockScope | None = None, exact_readback: CorrelatedMockReadback | None = None,
    ) -> tuple[Result, Reservation | None]:
        self._pending = True
        try:
            result = await self._bytes._replace_once(partial(_save_transition, self._lease, self._driver, planned))
            scope = exact_scope if exact_scope is not None else planned.row.marker_scope
            claimed_event = planned.row.admission
            latest_event = self._selected_admission(planned.row, scope) if scope is not None and claimed_event is not None else None
            latest_reading = self._readback(planned.row, exact_readback.sequence) if exact_readback is not None else None
            current = self._selected()
            latest_scope = self._selected_scope() if scope is not None else None
            still_observed = claimed_event is None or (type(latest_event) is AdmittedEvent and latest_event == claimed_event)
            still_corroborated = exact_readback is None or (
                type(latest_reading) is CorrelatedMockReadback and latest_reading == exact_readback
            )
            if (not still_observed or not still_corroborated or result is CommitDisposition.UNKNOWN or self._fenced or current is None
                    or current.current_owner != selected.current_owner or current.selected_action != planned.row.action
                    or current.expected_revision != planned.before.revision or current.expires_at != selected.expires_at
                    or type(current.now) is not int or current.now < selected.now
                    or (exact_readback is None and current.now >= selected.expires_at)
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
        result, _ = self._consume(allowance, action, invoke, admission_requested=False)
        return result

    def consume_for_admission(
        self, allowance: FinalAllowance, action: Action, invoke: Callable[[Reservation], _T],
    ) -> tuple[_T | None, AdmissionWitness | None]:
        """Run the inert callback at most once and return a distinct settlement witness."""
        return self._consume(allowance, action, invoke, admission_requested=True)

    def _consume(
        self, allowance: FinalAllowance, action: Action, invoke: Callable[[Reservation], _T],
        *, admission_requested: bool,
    ) -> tuple[_T | None, AdmissionWitness | None]:
        """Consume before fallible checks; one synchronous inert callback, no I/O."""
        if not self._on_owner_loop() or self._allowance is not allowance:
            return None, None
        phase = self._final_phase
        self._clear_allowance()
        if (phase is not _FinalPhase.VERIFIED or not self._same_final_owner(allowance)
                or (admission_requested and self._source is None)):
            return None, None
        row = allowance.row
        if (
            type(action) is not Action or row.action != action or row.phase is not Phase.DISPATCH_RISK
            or row.marker_revision != allowance._snapshot.revision or row.marker_scope is None or row.marked_at is None
        ):
            return None, None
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
                return None, None
            if admission_requested and self._selected_admission(row, scope) is not None:
                # A pre-existing event cannot be adopted by a new callback.
                return None, None
            if not self._same_final_owner(allowance):
                return None, None
            result = invoke(row)
            if isawaitable(result):
                if iscoroutine(result):
                    result.close()
                return None, None
            if not self._same_final_owner(allowance):
                return None, None
            if result is None or not admission_requested:
                return result, None
            witness = AdmissionWitness(allowance, gate, scope)
            self._admission_witness = witness
            self._loop.call_soon(self._expire_admission, witness)
            return result, witness
        except Exception:
            return None, None
        finally:
            self._pending = False

    def _selected_admission(self, row: Reservation, scope: SelectedMockScope) -> AdmittedEvent | None:
        if self._source is None or row.marker_revision is None:
            return None
        return self._source.select_admission(row.action, scope.binding, row.marker_revision)

    def _expire_admission(self, witness: AdmissionWitness) -> None:
        if self._admission_witness is witness:
            self._admission_witness = None

    async def record_detached_admission(
        self, witness: AdmissionWitness, event: AdmittedEvent | None,
    ) -> tuple[Result, Reservation | None]:
        """Persist only the exact independently selected event for a spent attempt."""
        if not self._on_owner_loop() or type(witness) is not AdmissionWitness or self._admission_witness is not witness:
            return Result.UNKNOWN, None
        self._admission_witness = None
        if not self._same_final_owner(witness._allowance):
            return Result.UNKNOWN, None
        self._pending = True
        try:
            if type(event) is not AdmittedEvent or self._source is None:
                return Result.UNKNOWN, None
            selected = self._selected_admission(witness.row, witness._scope)
            if (type(selected) is not AdmittedEvent or selected != event
                    or self._selected() != witness._gate or self._selected_scope() != witness._scope
                    or not self._same_final_owner(witness._allowance)):
                return Result.UNKNOWN, None
            planned = plan_admission(self._snapshot, witness.row, witness._scope, event)
            if planned is None:
                return Result.UNKNOWN, None
            outcome = await self._commit(planned, Result.ADMITTED, witness._gate, exact_scope=witness._scope)
            # No retry of event persistence after a possible callback, even
            # when the worker proves it failed before replacing the snapshot.
            if outcome[0] is Result.ADMITTED and outcome[1] is not None:
                self._confirmable = (self._snapshot, outcome[1])
                return outcome
            return Result.UNKNOWN, None
        except asyncio.CancelledError:
            raise
        except Exception:
            self.fence()
            return Result.UNKNOWN, None
        finally:
            self._pending = False


    def _readback(self, row: Reservation, sequence: int) -> CorrelatedMockReadback | None:
        if self._source is None or row.admission is None:
            return None
        return self._source.select_readback(row.admission, sequence)

    async def confirm_detached(
        self, admitted: Reservation, reading: CorrelatedMockReadback | None,
    ) -> tuple[Result, Reservation | None]:
        """Record strictly later independent evidence for a live acknowledged admission."""
        if not self._on_owner_loop() or self._fenced or self.busy or self._confirmable is None:
            return Result.UNKNOWN, None
        before, row = self._confirmable
        if row is not admitted:
            return Result.UNKNOWN, None
        self._confirmable = None
        if before is not self._snapshot or type(reading) is not CorrelatedMockReadback or type(reading.sequence) is not int:
            return Result.UNKNOWN, None
        self._pending = True
        try:
            gate = self._selected()
            scope = self._selected_scope()
            if (
                gate is None or scope is None or self._fenced
                or gate.selected_action != row.action or gate.current_owner != row.action.owner
                or type(gate.expected_revision) is not int or gate.expected_revision != before.revision
                or type(gate.expires_at) is not int or gate.expires_at != row.expires_at
                or type(gate.now) is not int or not FakeReservationStore._scope_valid(row.action, scope)
                or gate.now != scope.now.seconds
            ):
                return Result.UNKNOWN, None
            planned = plan_confirmed(before, row, scope, reading)
            if planned is None:
                return Result.UNKNOWN, None
            selected_event = self._selected_admission(row, scope)
            selected_reading = self._readback(row, reading.sequence)
            if (
                type(selected_event) is not AdmittedEvent or selected_event != row.admission
                or type(selected_reading) is not CorrelatedMockReadback or selected_reading != reading
                or self._fenced or self._snapshot is not before
            ):
                return Result.UNKNOWN, None
            outcome = await self._commit(
                planned, Result.CONFIRMED, gate, exact_scope=scope, exact_readback=reading,
            )
            if outcome[0] is Result.CONFIRMED and outcome[1] is not None:
                self._restore_basis = (self._snapshot, outcome[1])
                return outcome
            return Result.UNKNOWN, None
        except asyncio.CancelledError:
            raise
        except Exception:
            self.fence()
            return Result.UNKNOWN, None
        finally:
            self._pending = False


    def _selected_restore(self) -> DetachedRestoreSelection | None:
        if self._select_restore is None:
            return None
        result = self._select_restore()
        return result if type(result) is DetachedRestoreSelection else None

    def _restore_evidence_matches(
        self, prior: Reservation, request: RestoreRequest, selection: DetachedRestoreSelection,
    ) -> bool:
        permit, held = selection.permit, selection.held
        if not restore_prepared_eligibility(selection, prior, request) or permit is None or held is None:
            return False
        event = self._selected_admission(prior, permit.scope)
        observed = self._readback(prior, held.sequence)
        return (
            type(event) is AdmittedEvent and event == prior.admission
            and type(observed) is CorrelatedMockReadback and observed == held
        )

    async def prepare_detached_restore(
        self, confirmed: Reservation, request: RestoreRequest,
    ) -> tuple[Result, Reservation | None]:
        """Record only a separately selected restore claim; never mark or invoke."""
        if not self._on_owner_loop() or self._fenced or self.busy or self._restore_basis is None:
            return Result.UNKNOWN, None
        before, prior = self._restore_basis
        if (type(request) is not RestoreRequest or prior is not confirmed or before is not self._snapshot
                or request.held_action != prior.action):
            return Result.DENIED, None

        self._pending = True
        try:
            selection = self._selected_restore()
            if selection is None or selection.permit is None or not self._restore_evidence_matches(prior, request, selection):
                return Result.DENIED, None
            planned = plan_restore_prepared(before, request, selection.permit, selection.held)
            if not isinstance(planned, PlannedSnapshotTransition):
                return planned
            if self._fenced or self._snapshot is not before or self._selected_restore() != selection:
                return Result.UNKNOWN, None
            self._restore_basis = None
            result = await self._bytes._replace_once(partial(_save_transition, self._lease, self._driver, planned))
            latest = self._selected_restore()
            if (
                latest is None or latest != selection or not self._restore_evidence_matches(prior, request, latest)
                or self._selected_restore() != latest or self._fenced or self._snapshot is not before or result is CommitDisposition.UNKNOWN
            ):
                self.fence()
                return Result.UNKNOWN, None
            if result is CommitDisposition.BEFORE_COMMIT_FAILURE:
                return Result.BEFORE_COMMIT_FAILURE, None
            self._snapshot = planned.after
            return Result.RESTORE_PREPARED, planned.row
        except asyncio.CancelledError:
            self.fence()
            raise
        except Exception:
            self.fence()
            return Result.UNKNOWN, None
        finally:
            self._pending = False
