"""Detached test replay against one existing protected fixture lease."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from functools import partial
from inspect import isawaitable, iscoroutine
from typing import TypeVar, cast

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    BackendEvidence,
    matches_mock_backend,
)
from custom_components.daikin_cycle_ml.engine.native_control_contracts import MonotonicStamp, Role
from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    CommitDisposition,
)
from custom_components.daikin_cycle_ml.storage.native_control_snapshot_async import (
    AsyncSnapshotIO,
    RunSync,
    SnapshotCloseError,
)
from custom_components.daikin_cycle_ml.storage.native_control_snapshot_io import ByteReplaceResult
from tests.native_mock_detached_act import DetachedActSelection, selected_act_gate
from tests.native_mock_detached_restore import (
    DetachedRestoreSelection,
    renewed_restore_selection,
    restore_eligibility,
)
from tests.native_mock_gateway import MockRequest
from tests.native_mock_journal import (
    MAX_MOCK_EVIDENCE_AGE_S,
    Action,
    AdmittedEvent,
    ApplyOnceEligibility,
    CorrelatedMockReadback,
    FakeReservationStore,
    FixtureEligibility,
    FixtureSource,
    Owner,
    PersistStatus,
    Phase,
    Reservation,
    RestorePhase,
    RestoreRequest,
    Result,
    SelectedMockScope,
    Snapshot,
)
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_plan import (
    PlannedSnapshotTransition,
    apply_once_fixture_eligibility,
    correlated_reading_matches,
    plan_admission,
    plan_confirmed,
    plan_mark,
    plan_prepared,
    plan_restore_admission,
    plan_restore_mark,
    plan_restore_prepared,
    plan_restore_released,
    restore_readback_matches,
)

_T = TypeVar("_T")


@dataclass(frozen=True, slots=True, eq=False)
class FinalAllowance:
    """Identity-bound, volatile record of this fixture's original MARK reply."""

    row: Reservation
    _snapshot: Snapshot
    _driver: object
    _task: object


@dataclass(frozen=True, slots=True)
class CheckedFinal:
    """Current facts within the already verified live lease; not an allowance."""

    row: Reservation
    owner: Owner
    revision: int
    scope: SelectedMockScope


@dataclass(frozen=True, slots=True, eq=False)
class AdmissionWitness:
    """Exact spent-attempt evidence; it cannot start or confirm anything."""

    _allowance: FinalAllowance
    _gate: FixtureEligibility
    _scope: SelectedMockScope
    _once: DetachedApplyOnceSelection | None = None
    _event: AdmittedEvent | None = None

    @property
    def row(self) -> Reservation:
        return self._allowance.row


@dataclass(frozen=True, slots=True, eq=False)
class ActFinalAllowance(FinalAllowance):
    """Only this original Act marker ACK; not an Ask or restore permit."""

    _request: MockRequest


@dataclass(frozen=True, slots=True, eq=False)
class ActAdmissionWitness:
    """One exact spent Act attempt; not a new allowance or confirmation."""

    _allowance: ActFinalAllowance
    _selection: DetachedActSelection

    @property
    def row(self) -> Reservation:
        return self._allowance.row


@dataclass(frozen=True, slots=True, eq=False)
class RestoreFinalAllowance(FinalAllowance):
    """Only this original restore-risk ACK can nominate a restore final check."""

    _selection: DetachedRestoreSelection


@dataclass(frozen=True, slots=True, eq=False)
class RestoreAdmissionWitness:
    """Exact spent restore attempt; never an execution or release permit."""

    _allowance: RestoreFinalAllowance
    _selection: DetachedRestoreSelection

    @property
    def row(self) -> Reservation:
        return self._allowance.row


@dataclass(frozen=True, slots=True)
class DetachedApplyOnceSelection:
    """Independently selected mock policy/ownership scope, not a live execution permit."""

    eligibility: ApplyOnceEligibility
    scope: SelectedMockScope


@dataclass(frozen=True, slots=True, eq=False)
class ApplyOnceFinalAllowance(FinalAllowance):
    """Only the live direct Apply Once ACK may nominate this inert attempt."""


@dataclass(frozen=True, slots=True)
class DetachedObservation:
    """Independent post-handoff facts, never a new command grant or permit."""

    action: Action
    current_owner: Owner
    scope: SelectedMockScope
    expected_revision: int
    backend: BackendEvidence
    backend_max_age_s: int
    latest_reading: CorrelatedMockReadback


# Keep the original Act fixture API while sharing the observational checks.
DetachedActObservation = DetachedObservation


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
        select_act: Callable[[], DetachedActSelection | None] | None = None,
        select_act_observation: Callable[[], DetachedActObservation | None] | None = None,
        select_apply_once: Callable[[], DetachedApplyOnceSelection | None] | None = None,
        select_apply_once_observation: Callable[[], DetachedObservation | None] | None = None,
    ) -> None:
        self._loop = asyncio.get_running_loop()
        self._lease = lease
        self._bytes = AsyncSnapshotIO(lease.path, run_sync)
        self._driver = lease.attach_detached()
        self._snapshot = before
        self._select = select
        self._select_scope = select_scope
        self._source = source
        self._select_restore = select_restore
        self._select_act = select_act
        self._select_act_observation = select_act_observation
        self._select_apply_once = select_apply_once
        self._select_apply_once_observation = select_apply_once_observation
        self._pending = False
        self._fenced = False
        self._allowance: FinalAllowance | None = None
        self._final_phase: _FinalPhase | None = None
        self._apply_once_verified_now: MonotonicStamp | None = None
        self._admission_witness: AdmissionWitness | ActAdmissionWitness | RestoreAdmissionWitness | None = None
        self._confirmable: tuple[Snapshot, Reservation] | None = None
        self._restore_basis: tuple[Snapshot, Reservation] | None = None
        self._restore_prepared_basis: tuple[Snapshot, Reservation, DetachedRestoreSelection] | None = None
        self._restore_admitted_basis: tuple[Snapshot, Reservation, DetachedRestoreSelection] | None = None
        # A recovered terminal audit row does not establish a newly exclusive
        # writer or certify that any waiter saw the original release ACK.
        self._recovered_releases = frozenset(
            row.action.owner.resource for row in before.rows
            if row.restore is not None and row.restore.phase is RestorePhase.RELEASED
        )

    @property
    def busy(self) -> bool:
        return self._bytes.busy or self._pending or self._allowance is not None or self._admission_witness is not None

    def owns_source(self, source: FixtureSource) -> bool:
        """Only the live lease's independently selected stream can supply admission."""
        return self._on_owner_loop() and not self._fenced and self._source is source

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
        self._restore_prepared_basis = None
        self._restore_admitted_basis = None

    async def close(self) -> None:
        if not self._on_owner_loop():
            raise FixtureUnavailable("detached driver belongs to another event loop")
        if not self._bytes.close_started:
            if self.busy:
                raise FixtureUnavailable("detached driver is still draining")
            # This wrapper—not the byte bridge—owns consent/witness invalidation.
            self.fence()
        try:
            await self._bytes.close(partial(self._lease.close_detached, self._driver))
        except SnapshotCloseError as error:
            raise FixtureUnavailable("detached lease close was not acknowledged") from error

    def _selected(self) -> FixtureEligibility | None:
        try:
            choice = self._select()
        except Exception:
            return None
        return choice if type(choice) is FixtureEligibility else None

    async def reserve(self, action: Action) -> tuple[Result, Reservation | None]:
        if self._fenced:
            return Result.UNKNOWN, None
        if (self.busy or action.owner.resource in self._recovered_releases
                or action.act_key is not None or not FakeReservationStore._claim_text(action.nonce)):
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
        exact_act: DetachedActSelection | None = None,
        exact_observation: DetachedObservation | None = None,
        exact_apply_once: DetachedApplyOnceSelection | None = None,
    ) -> tuple[Result, Reservation | None]:
        self._pending = True
        try:
            result = await self._bytes._replace_once(partial(_save_transition, self._lease, self._driver, planned))
            scope = exact_scope if exact_scope is not None else planned.row.marker_scope
            claimed_event = planned.row.admission
            latest_event = self._selected_admission(planned.row, scope) if scope is not None and claimed_event is not None else None
            latest_reading = None
            if exact_readback is not None:
                latest_reading = self._latest_readback(planned.row)
            if exact_observation is not None:
                latest_observation = self._selected_observation(planned.row)
                current = (
                    self._observation_gate(planned.row, latest_observation)
                    if latest_observation == exact_observation
                    and exact_observation.latest_reading == exact_readback else None
                )
                latest_scope = exact_observation.scope if current is not None else None
            elif exact_apply_once is not None:
                current_once = self._selected_apply_once()
                current = (
                    apply_once_fixture_eligibility(planned.row.action, current_once.eligibility)
                    if current_once is not None and current_once == exact_apply_once else None
                )
                latest_scope = exact_apply_once.scope if current is not None else None
            elif exact_act is None:
                current = self._selected()
                latest_scope = self._selected_scope() if scope is not None else None
            else:
                current_act = self._selected_act()
                act_gate = (
                    selected_act_gate(exact_act.request, current_act, planned.before.revision)
                    if current_act is not None and current_act == exact_act else None
                )
                current = act_gate.eligible if act_gate is not None else None
                latest_scope = act_gate.scope if act_gate is not None else None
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
        self._apply_once_verified_now = None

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
        self._arm_allowance(allowance)
        return allowance

    def _arm_allowance(self, allowance: FinalAllowance) -> None:
        self._apply_once_verified_now = None
        self._allowance = allowance
        self._final_phase = _FinalPhase.ARMED
        self._loop.call_soon(self._expire, allowance, _FinalPhase.ARMED)

    async def verify_final(self, allowance: FinalAllowance) -> bool:
        if type(allowance) is not FinalAllowance:
            return False
        return await self._verify_allowance(allowance)

    async def verify_restore_final(self, allowance: RestoreFinalAllowance) -> bool:
        if type(allowance) is not RestoreFinalAllowance:
            return False
        return await self._verify_allowance(allowance)

    async def _verify_allowance(self, allowance: FinalAllowance) -> bool:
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

    def _consume_allowance(self, allowance: FinalAllowance) -> bool:
        if not self._on_owner_loop() or self._allowance is not allowance:
            return False
        phase = self._final_phase
        self._clear_allowance()
        return phase is _FinalPhase.VERIFIED and self._same_final_owner(allowance)

    def consume_final(
        self, allowance: FinalAllowance, action: Action, invoke: Callable[[Reservation], _T],
    ) -> _T | None:
        return self.consume_final_bound(allowance, action, lambda checked: invoke(checked.row))

    def consume_final_bound(
        self, allowance: FinalAllowance, action: Action, invoke: Callable[[CheckedFinal], _T],
    ) -> _T | None:
        result, _ = self._consume(allowance, action, invoke, admission_requested=False)
        return result

    def consume_for_admission(
        self, allowance: FinalAllowance, action: Action, invoke: Callable[[Reservation], _T],
    ) -> tuple[_T | None, AdmissionWitness | None]:
        """Run the inert callback at most once and return a distinct settlement witness."""
        return self.consume_for_admission_bound(allowance, action, lambda checked: invoke(checked.row))

    def consume_for_admission_bound(
        self, allowance: FinalAllowance, action: Action, invoke: Callable[[CheckedFinal], _T],
    ) -> tuple[_T | None, AdmissionWitness | None]:
        return self._consume(allowance, action, invoke, admission_requested=True)

    def _consume(
        self, allowance: FinalAllowance, action: Action, invoke: Callable[[CheckedFinal], _T],
        *, admission_requested: bool,
    ) -> tuple[_T | None, AdmissionWitness | None]:
        """Consume before fallible checks; one synchronous inert callback, no I/O."""
        if (type(allowance) is not FinalAllowance or not self._consume_allowance(allowance)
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
            result = invoke(CheckedFinal(row, gate.current_owner, gate.expected_revision, scope))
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

    def _expire_admission(self, witness: AdmissionWitness | ActAdmissionWitness | RestoreAdmissionWitness) -> None:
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
            once = witness._once
            if once is None:
                current = (type(witness._allowance) is FinalAllowance and witness.row.apply_once_selection is None
                           and self._selected() == witness._gate and self._selected_scope() == witness._scope)
            else:
                current = (type(witness._allowance) is ApplyOnceFinalAllowance and witness._event == event
                           and self._current_apply_once_allowance(witness._allowance) == once)
            if (type(selected) is not AdmittedEvent or selected != event or not current
                    or not self._same_final_owner(witness._allowance)):
                return Result.UNKNOWN, None
            planned = plan_admission(self._snapshot, witness.row, witness._scope, event,
                                     apply_once=once.eligibility.selection if once is not None else None)
            if planned is None:
                return Result.UNKNOWN, None
            outcome = await self._commit(planned, Result.ADMITTED, witness._gate, exact_scope=witness._scope,
                                         exact_apply_once=once)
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


    def _latest_readback(self, row: Reservation) -> CorrelatedMockReadback | None:
        if self._source is None or row.admission is None:
            return None
        return self._source.select_latest_readback(row.admission)

    async def confirm_detached(
        self, admitted: Reservation, reading: CorrelatedMockReadback | None,
    ) -> tuple[Result, Reservation | None]:
        """Ask-only strictly later evidence for a live acknowledged admission."""
        return await self._confirm_admitted(admitted, reading, act=False)

    async def confirm_detached_act(
        self, admitted: Reservation, reading: CorrelatedMockReadback | None,
    ) -> tuple[Result, Reservation | None]:
        """Act-only observation; no fresh grant, invocation, or restore authority."""
        return await self._confirm_admitted(admitted, reading, act=True)

    async def confirm_detached_apply_once(
        self, admitted: Reservation, reading: CorrelatedMockReadback | None,
    ) -> tuple[Result, Reservation | None]:
        """Observe after expiry without consulting or renewing the spent manual grant."""
        return await self._confirm_admitted(admitted, reading, act=False, once=True)

    def _selected_observation(self, row: Reservation) -> DetachedObservation | None:
        selector = self._select_apply_once_observation if row.apply_once_selection is not None else self._select_act_observation
        selected = selector() if selector is not None else None
        return selected if type(selected) is DetachedObservation else None

    def _observation_gate(
        self, row: Reservation, selected: DetachedObservation | None,
    ) -> FixtureEligibility | None:
        if selected is None:
            return None
        action, scope = row.action, selected.scope
        if row.apply_once_selection is not None:
            if action.apply_once_key is None or action.apply_once_key not in self._snapshot.apply_once_claims:
                return None
            role = Role.DHW_TARGET
        else:
            if row.act_selection is None or action.act_key is None or action.act_key not in self._snapshot.act_claims:
                return None
            from tests.native_mock_gateway import _trim_channel
            role = (row.act_selection.binding.endpoint.role if _trim_channel(row.act_selection.binding, row.act_selection.feature)
                    else Role.LWT_ABSOLUTE)
        if (
            action.nonce is not None or not FakeReservationStore._current_owner(self._snapshot, action)
            or selected.action != action or selected.current_owner != action.owner
            or type(selected.expected_revision) is not int or selected.expected_revision != self._snapshot.revision
            or not FakeReservationStore._scope_valid(action, scope)
            or scope.binding.endpoint.role is not role
            or row.marker_scope is None or scope.binding != row.marker_scope.binding
            or scope.limits != row.marker_scope.limits or scope.limits != row.admission_limits
            or type(scope.now.seconds) is not int
            or type(selected.backend_max_age_s) is not int
            or not 0 <= selected.backend_max_age_s <= MAX_MOCK_EVIDENCE_AGE_S
            or not matches_mock_backend(scope.binding, selected.backend, action.wanted,
                                        now=scope.now, max_age_s=selected.backend_max_age_s)
            or selected.backend.limits != scope.limits
        ):
            return None
        return FixtureEligibility(action, selected.current_owner, selected.expected_revision,
                                  scope.now.seconds, row.expires_at)

    async def _confirm_admitted(
        self, admitted: Reservation, reading: CorrelatedMockReadback | None, *, act: bool, once: bool = False,
    ) -> tuple[Result, Reservation | None]:
        if not self._on_owner_loop() or self._fenced or self.busy or self._confirmable is None:
            return Result.UNKNOWN, None
        before, row = self._confirmable
        if (
            row is not admitted or act != (row.act_selection is not None)
            or act != (row.action.act_key is not None)
            or once != (row.apply_once_selection is not None)
            or once != (row.action.apply_once_key is not None)
        ):
            return Result.UNKNOWN, None
        self._confirmable = None
        if before is not self._snapshot or type(reading) is not CorrelatedMockReadback or type(reading.sequence) is not int:
            return Result.UNKNOWN, None
        self._pending = True
        try:
            observation = self._selected_observation(row) if act or once else None
            if act or once:
                gate = self._observation_gate(row, observation)
                scope = observation.scope if observation is not None else None
            else:
                gate, scope = self._selected(), self._selected_scope()
            if (
                gate is None or scope is None or self._fenced
                or gate.selected_action != row.action or gate.current_owner != row.action.owner
                or type(gate.expected_revision) is not int or gate.expected_revision != before.revision
                or type(gate.expires_at) is not int or gate.expires_at != row.expires_at
                or type(gate.now) is not int or not FakeReservationStore._scope_valid(row.action, scope)
                or gate.now != scope.now.seconds
            ):
                return Result.UNKNOWN, None
            if (act or once) and (
                observation is None or type(observation.latest_reading) is not CorrelatedMockReadback
                or observation.latest_reading != reading
            ):
                return Result.UNKNOWN, None
            planned = plan_confirmed(before, row, scope, reading)
            if planned is None:
                return Result.UNKNOWN, None
            selected_event = self._selected_admission(row, scope)
            selected_reading = self._latest_readback(row)
            if (
                type(selected_event) is not AdmittedEvent or selected_event != row.admission
                or type(selected_reading) is not CorrelatedMockReadback or selected_reading != reading
                or self._fenced or self._snapshot is not before
            ):
                return Result.UNKNOWN, None
            outcome = await self._commit(
                planned, Result.CONFIRMED, gate, exact_scope=scope, exact_readback=reading,
                exact_observation=observation,
            )
            if outcome[0] is Result.CONFIRMED and outcome[1] is not None:
                # This is only an exact live confirmed fact. All origins
                # still need the same separately selected restore authority.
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
        scope, held = selection.current_scope, selection.held
        if not restore_eligibility(selection, prior, request) or scope is None or held is None:
            return False
        event = self._selected_admission(prior, scope)
        observed = self._latest_readback(prior)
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
            if (
                selection is None or selection.permit is None or selection.current_scope != selection.permit.scope
                or not self._restore_evidence_matches(prior, request, selection)
            ):
                return Result.DENIED, None
            planned = plan_restore_prepared(before, request, selection.permit, selection.held)
            if not isinstance(planned, PlannedSnapshotTransition):
                return planned
            if self._fenced or self._snapshot is not before or self._selected_restore() != selection:
                return Result.UNKNOWN, None
            self._restore_basis = None
            outcome = await self._commit_restore(planned, prior, request, selection, Result.RESTORE_PREPARED)
            if outcome[0] is Result.RESTORE_PREPARED and outcome[1] is not None:
                self._restore_prepared_basis = (self._snapshot, outcome[1], selection)
            return outcome
        except asyncio.CancelledError:
            self.fence()
            raise
        except Exception:
            self.fence()
            return Result.UNKNOWN, None
        finally:
            self._pending = False

    async def _commit_restore(
        self, planned: PlannedSnapshotTransition, prior: Reservation, request: RestoreRequest,
        selection: DetachedRestoreSelection, success: Result, *, restore_event: AdmittedEvent | None = None,
        release_readback: CorrelatedMockReadback | None = None,
    ) -> tuple[Result, Reservation | None]:
        result = await self._bytes._replace_once(partial(_save_transition, self._lease, self._driver, planned))
        observed = self._selected_restore_event(prior, selection) if restore_event is not None else None
        latest = self._selected_restore()
        exact_evidence = latest is not None and (
            self._restore_evidence_matches(prior, request, latest) if release_readback is None
            else self._restore_release_evidence(prior, request, latest, release_readback)
        )
        if (
            (restore_event is not None and (type(observed) is not AdmittedEvent or observed != restore_event))
            or not exact_evidence or latest != selection
            or self._selected_restore() != latest or self._fenced or self._snapshot is not planned.before
            or result is CommitDisposition.UNKNOWN
        ):
            self.fence()
            return Result.UNKNOWN, None
        if result is CommitDisposition.BEFORE_COMMIT_FAILURE:
            return Result.BEFORE_COMMIT_FAILURE, None
        self._snapshot = planned.after
        return success, planned.row

    async def mark_detached_restore(self, prepared: Reservation) -> tuple[Result, Reservation | None]:
        """Record restore risk only after a renewed independent current hold and earmark."""
        return await self._mark_restore(prepared, arm_task=None)

    async def mark_restore_for_final(self, prepared: Reservation) -> RestoreFinalAllowance | None:
        """Arm only after this driver's original, direct restore-risk ACK."""
        if not self._on_owner_loop() or (task := asyncio.current_task()) is None:
            return None
        status, _ = await self._mark_restore(prepared, arm_task=task)
        return self._allowance if status is Result.RESTORE_RISK and type(self._allowance) is RestoreFinalAllowance else None

    async def _mark_restore(
        self, prepared: Reservation, *, arm_task: object | None,
    ) -> tuple[Result, Reservation | None]:
        if not self._on_owner_loop() or self._fenced or self.busy or self._restore_prepared_basis is None:
            return Result.UNKNOWN, None
        before, prior, previous_selection = self._restore_prepared_basis
        if prior is not prepared or before is not self._snapshot or prior.restore is None:
            return Result.DENIED, None
        request = prior.restore.request

        self._pending = True
        try:
            selection = self._selected_restore()
            if (
                selection is None or selection.scope is None or selection.permit != prior.restore.authorization
                or not self._restore_evidence_matches(prior, request, selection)
                or not renewed_restore_selection(previous_selection, selection, revision=before.revision)
            ):
                return Result.DENIED, None
            planned = plan_restore_mark(before, prior, before.revision, selection.scope, selection.held)
            if planned is None:
                return Result.DENIED, None
            if self._fenced or self._snapshot is not before or self._selected_restore() != selection:
                return Result.UNKNOWN, None
            self._restore_prepared_basis = None
            outcome = await self._commit_restore(planned, prior, request, selection, Result.RESTORE_RISK)
            if arm_task is not None and outcome[0] is Result.RESTORE_RISK and outcome[1] is not None:
                self._arm_allowance(RestoreFinalAllowance(outcome[1], self._snapshot, self._driver, arm_task, selection))
            return outcome
        except asyncio.CancelledError:
            self.fence()
            raise
        except Exception:
            self.fence()
            return Result.UNKNOWN, None
        finally:
            self._pending = False


    def _selected_restore_event(
        self, row: Reservation, selection: DetachedRestoreSelection,
    ) -> AdmittedEvent | None:
        saved, scope = row.restore, selection.scope
        if self._source is None or saved is None or saved.mark_revision is None or scope is None:
            return None
        return self._source.select_admission(saved.action, scope.binding, saved.mark_revision)

    def consume_restore_for_admission(
        self, allowance: RestoreFinalAllowance, request: RestoreRequest, invoke: Callable[[Reservation, Action], _T],
    ) -> tuple[_T | None, RestoreAdmissionWitness | None]:
        """One inert restore callback after a new held sample and reselected authority."""
        if type(allowance) is not RestoreFinalAllowance or not self._consume_allowance(allowance) or self._source is None:
            return None, None
        row, previous = allowance.row, allowance._selection
        saved = row.restore
        if (
            type(request) is not RestoreRequest or saved is None or saved.request != request
            or saved.phase is not RestorePhase.RISK or saved.marked is None
            or saved.mark_revision != self._snapshot.revision or previous.held is None
        ):
            return None, None
        self._pending = True
        try:
            current = self._selected_restore()
            if (
                current is None or current.permit != saved.authorization or current.scope is None or current.held is None
                or not renewed_restore_selection(previous, current, revision=self._snapshot.revision)
                or not self._restore_evidence_matches(row, request, current)
                or not correlated_reading_matches(row, current.scope, current.held)
                or current.held.sequence <= previous.held.sequence
                or current.held.observed.seconds <= saved.marked.now.seconds
                or self._selected_restore_event(row, current) is not None
                or not self._same_final_owner(allowance) or self._selected_restore() != current or self._fenced
            ):
                return None, None
            result = invoke(row, saved.action)
            if isawaitable(result):
                if iscoroutine(result):
                    result.close()
                return None, None
            if result is None or not self._same_final_owner(allowance) or self._selected_restore() != current or self._fenced:
                return None, None
            witness = RestoreAdmissionWitness(allowance, current)
            self._admission_witness = witness
            self._loop.call_soon(self._expire_admission, witness)
            return result, witness
        except Exception:
            return None, None
        finally:
            self._pending = False

    async def record_detached_restore_admission(
        self, witness: RestoreAdmissionWitness, event: AdmittedEvent | None,
    ) -> tuple[Result, Reservation | None]:
        """Record only a source-issued causal restore event, not an outcome or release."""
        if (not self._on_owner_loop() or type(witness) is not RestoreAdmissionWitness
                or self._admission_witness is not witness):
            return Result.UNKNOWN, None
        self._admission_witness = None
        row, selection = witness.row, witness._selection
        saved, scope, held = row.restore, selection.scope, selection.held
        if (
            not self._same_final_owner(witness._allowance) or saved is None or scope is None or held is None
            or type(event) is not AdmittedEvent
        ):
            return Result.UNKNOWN, None
        self._pending = True
        try:
            exact = self._selected_restore_event(row, selection)
            if (
                type(exact) is not AdmittedEvent or exact != event
                or not self._restore_evidence_matches(row, saved.request, selection)
                or self._selected_restore() != selection or not self._same_final_owner(witness._allowance)
            ):
                return Result.UNKNOWN, None
            planned = plan_restore_admission(self._snapshot, row, scope, held, event)
            if planned is None:
                return Result.UNKNOWN, None
            outcome = await self._commit_restore(planned, row, saved.request, selection, Result.RESTORE_ADMITTED,
                                                 restore_event=event)
            if outcome[0] is Result.RESTORE_ADMITTED and outcome[1] is not None:
                self._restore_admitted_basis = (self._snapshot, outcome[1], selection)
                return outcome
            return Result.UNKNOWN, None
        except asyncio.CancelledError:
            self.fence()
            raise
        except Exception:
            self.fence()
            return Result.UNKNOWN, None
        finally:
            self._pending = False


    def _restore_release_evidence(
        self, prior: Reservation, request: RestoreRequest, selection: DetachedRestoreSelection,
        reading: CorrelatedMockReadback,
    ) -> bool:
        scope, saved = selection.scope, prior.restore
        if (
            self._source is None or scope is None or saved is None or saved.event is None
            # At release this slot carries the latest independently selected
            # restore observation, not the pre-invocation held-value sample.
            or type(selection.held) is not CorrelatedMockReadback or selection.held != reading
            or not restore_eligibility(selection, prior, request)
            or not restore_readback_matches(prior, scope, reading)
        ):
            return False
        event = self._selected_restore_event(prior, selection)
        exact = self._source.select_latest_readback(saved.event)
        return (
            type(event) is AdmittedEvent and event == saved.event
            and type(exact) is CorrelatedMockReadback and exact == reading
        )

    async def settle_detached_restore(
        self, admitted: Reservation, declared: CorrelatedMockReadback | None,
    ) -> tuple[Result, Reservation | None]:
        """Save terminal release only from independent later restore evidence; never invoke."""
        if not self._on_owner_loop() or self._fenced or self.busy or self._restore_admitted_basis is None:
            return Result.UNKNOWN, None
        before, prior, previous_selection = self._restore_admitted_basis
        if prior is not admitted or before is not self._snapshot or prior.restore is None:
            return Result.UNKNOWN, None
        self._restore_admitted_basis = None
        if type(declared) is not CorrelatedMockReadback:
            return Result.UNKNOWN, None
        self._pending = True
        try:
            request = prior.restore.request
            selection = self._selected_restore()
            if (
                selection is None or selection.scope is None or selection.permit != prior.restore.authorization
                or not renewed_restore_selection(previous_selection, selection, revision=before.revision)
                or not self._restore_release_evidence(prior, request, selection, declared)
                or self._fenced or self._snapshot is not before or self._selected_restore() != selection
            ):
                return Result.UNKNOWN, None
            planned = plan_restore_released(before, prior, selection.scope, declared)
            if planned is None:
                return Result.UNKNOWN, None
            outcome = await self._commit_restore(planned, prior, request, selection, Result.RELEASED,
                                                 release_readback=declared)
            return outcome if outcome[0] is Result.RELEASED else (Result.UNKNOWN, None)
        except asyncio.CancelledError:
            self.fence()
            raise
        except Exception:
            self.fence()
            return Result.UNKNOWN, None
        finally:
            self._pending = False


    def _selected_apply_once(self) -> DetachedApplyOnceSelection | None:
        try:
            choice = None if self._select_apply_once is None else self._select_apply_once()
        except Exception:
            return None
        return choice if type(choice) is DetachedApplyOnceSelection else None

    async def reserve_detached_apply_once(
        self, action: Action, *, declared: DetachedApplyOnceSelection | None = None,
    ) -> tuple[Result, Reservation | None]:
        """Reserve an exact current mock Apply Once claim, without a marker."""
        return await self._apply_once_transition(action, declared=None, expected=declared)

    async def mark_detached_apply_once(
        self, action: Action, declared: SelectedMockScope,
    ) -> tuple[Result, Reservation | None]:
        """Commit a held V3 MARK but never arm an allowance or invoke anything."""
        if type(declared) is not SelectedMockScope:
            return Result.DENIED, None
        return await self._apply_once_transition(action, declared=declared)

    async def _apply_once_transition(
        self, action: Action, *, declared: SelectedMockScope | None,
        expected: DetachedApplyOnceSelection | None = None,
    ) -> tuple[Result, Reservation | None]:
        if not self._on_owner_loop() or self._fenced:
            return Result.UNKNOWN, None
        if self.busy or type(action) is not Action:
            return Result.DENIED, None
        choice = self._selected_apply_once()
        if choice is None:
            return Result.DENIED, None
        eligibility, scope = choice.eligibility, choice.scope
        gate = apply_once_fixture_eligibility(action, eligibility)
        if expected is not None and (
            type(expected) is not DetachedApplyOnceSelection
            or apply_once_fixture_eligibility(action, expected.eligibility) is None
            or not FakeReservationStore._scope_valid(action, expected.scope)
            or choice != expected
        ):
            return Result.DENIED, None
        if (
            gate is None or action.owner.resource in self._recovered_releases
            or not FakeReservationStore._scope_valid(action, scope)
            or scope.binding != eligibility.selection.binding or scope.limits != eligibility.selection.limits
            or scope.now != eligibility.now or (declared is not None and declared != scope)
        ):
            return Result.DENIED, None
        if declared is None:
            planned = plan_prepared(self._snapshot, action, gate, None, apply_once=eligibility.selection)
            success = Result.PREPARED
        else:
            planned = plan_mark(self._snapshot, action, gate, scope, None, apply_once=eligibility.selection)
            success = Result.DISPATCH_RISK
        if not isinstance(planned, PlannedSnapshotTransition):
            return planned
        try:
            return await self._commit(planned, success, gate, exact_scope=scope, exact_apply_once=choice)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.fence()
            return Result.UNKNOWN, None

    async def mark_detached_apply_once_for_final(
        self, action: Action, declared: SelectedMockScope,
    ) -> ApplyOnceFinalAllowance | None:
        """Nominate one inert same-task attempt only from the direct owned MARK reply."""
        if not self._on_owner_loop() or (task := asyncio.current_task()) is None:
            return None
        status, row = await self.mark_detached_apply_once(action, declared)
        if (
            status is not Result.DISPATCH_RISK or row is None or self._fenced
            or self._snapshot.revision != row.marker_revision or not any(known is row for known in self._snapshot.rows)
        ):
            return None
        allowance = ApplyOnceFinalAllowance(row, self._snapshot, self._driver, task)
        self._arm_allowance(allowance)
        return allowance

    def _current_apply_once_allowance(
        self, allowance: ApplyOnceFinalAllowance,
    ) -> DetachedApplyOnceSelection | None:
        row = allowance.row
        choice = self._selected_apply_once()
        if choice is None:
            return None
        eligibility, scope = choice.eligibility, choice.scope
        gate = apply_once_fixture_eligibility(row.action, eligibility)
        marker = row.marker_scope
        if (
            gate is None or row.phase is not Phase.DISPATCH_RISK or marker is None or row.admission is not None
            or row.apply_once_selection != eligibility.selection
            or row.action.apply_once_key not in self._snapshot.apply_once_claims
            or row.action.owner.resource not in self._snapshot.in_flight
            or not FakeReservationStore._current_owner(self._snapshot, row.action)
            or not FakeReservationStore._scope_valid(row.action, scope) or scope.now != eligibility.now
            or scope.binding != marker.binding or scope.limits != marker.limits
            or scope.now.seconds < marker.now.seconds
            or row.marker_revision != self._snapshot.revision or gate.expected_revision != row.marker_revision
            or gate.expires_at != row.expires_at
        ):
            return None
        return choice

    async def verify_apply_once_final(self, allowance: ApplyOnceFinalAllowance) -> bool:
        """Verify exact held bytes without turning a reread into new permission."""
        if not self._on_owner_loop() or type(allowance) is not ApplyOnceFinalAllowance or self._allowance is not allowance:
            return False
        if not self._same_final_owner(allowance) or self._final_phase is not _FinalPhase.ARMED:
            self._clear_allowance()
            return False
        try:
            first = self._current_apply_once_allowance(allowance)
            if first is None or not await self._verify_allowance(allowance):
                self._clear_allowance()
                return False
            if self._current_apply_once_allowance(allowance) != first or not self._same_final_owner(allowance):
                self.fence()
                return False
            self._apply_once_verified_now = first.scope.now
            return True
        except asyncio.CancelledError:
            self.fence()
            raise
        except Exception:
            self.fence()
            return False

    def consume_apply_once_for_admission_bound(
        self, allowance: ApplyOnceFinalAllowance, action: Action, invoke: Callable[[CheckedFinal], _T],
    ) -> _T | None:
        """Receipt-only compatibility path. No durable admission from a receipt."""
        return self._consume_apply_once(allowance, action, invoke, collect=False)

    def collect_apply_once_admission(
        self, allowance: ApplyOnceFinalAllowance, action: Action,
        invoke: Callable[[CheckedFinal], AdmittedEvent | None],
    ) -> tuple[AdmittedEvent | None, AdmissionWitness | None]:
        """Return a same-task witness only for the independently observed attempt."""
        event = self._consume_apply_once(allowance, action, invoke, collect=True)
        witness = self._admission_witness
        if event is None or type(witness) is not AdmissionWitness or witness._allowance is not allowance:
            return None, None
        return event, witness

    def _consume_apply_once(
        self, allowance: ApplyOnceFinalAllowance, action: Action, invoke: Callable[[CheckedFinal], _T],
        *, collect: bool,
    ) -> _T | None:
        verified_now = self._apply_once_verified_now
        if (
            type(allowance) is not ApplyOnceFinalAllowance or not self._consume_allowance(allowance)
            or verified_now is None or type(action) is not Action
            or action != allowance.row.action or self._source is None
        ):
            return None
        self._pending = True
        try:
            row = allowance.row
            choice = self._current_apply_once_allowance(allowance)
            if (
                choice is None or choice.scope.now.epoch != verified_now.epoch
                or choice.scope.now.seconds < verified_now.seconds
                or self._selected_admission(row, choice.scope) is not None
                or self._current_apply_once_allowance(allowance) != choice or not self._same_final_owner(allowance)
            ):
                return None
            result = invoke(CheckedFinal(row, row.action.owner, choice.eligibility.expected_revision, choice.scope))
            if isawaitable(result):
                if iscoroutine(result):
                    result.close()
                return None
            if collect and (type(result) is not AdmittedEvent or self._selected_admission(row, choice.scope) != result):
                return None
            if self._current_apply_once_allowance(allowance) != choice or not self._same_final_owner(allowance):
                return None
            if collect and type(result) is AdmittedEvent:
                gate = apply_once_fixture_eligibility(action, choice.eligibility)
                if gate is None:
                    return None
                witness = AdmissionWitness(allowance, gate, choice.scope, choice, cast(AdmittedEvent, result))
                self._admission_witness = witness
                self._loop.call_soon(self._expire_admission, witness)
            return result
        except Exception:
            return None
        finally:
            self._pending = False

    def _selected_act(self) -> DetachedActSelection | None:
        if self._select_act is None:
            return None
        choice = self._select_act()
        return choice if type(choice) is DetachedActSelection else None

    async def reserve_detached_act(self, request: MockRequest) -> tuple[Result, Reservation | None]:
        """Reserve only an independently authorized, typed Act claim."""
        return await self._act_transition(request, declared_scope=None, arm_task=None)

    async def mark_detached_act_for_final(
        self, request: MockRequest, declared_scope: SelectedMockScope,
    ) -> ActFinalAllowance | None:
        """Mark direct Act risk and nominate one inert allowance; do not invoke."""
        if not self._on_owner_loop() or type(declared_scope) is not SelectedMockScope or (task := asyncio.current_task()) is None:
            return None
        status, _ = await self._act_transition(request, declared_scope=declared_scope, arm_task=task)
        return self._allowance if status is Result.DISPATCH_RISK and type(self._allowance) is ActFinalAllowance else None

    async def _act_transition(
        self, request: MockRequest, *, declared_scope: SelectedMockScope | None, arm_task: object | None,
    ) -> tuple[Result, Reservation | None]:
        if not self._on_owner_loop() or self._fenced:
            return Result.UNKNOWN, None
        if self.busy or type(request) is not MockRequest or type(request.action) is not Action:
            return Result.DENIED, None
        action = request.action
        if action.owner.resource in self._recovered_releases:
            return Result.DENIED, None

        self._pending = True
        try:
            before = self._snapshot
            choice = self._selected_act()
            gate = selected_act_gate(request, choice, before.revision) if choice is not None else None
            if (
                choice is None or gate is None
                or (declared_scope is not None and (
                    not FakeReservationStore._scope_valid(action, declared_scope) or declared_scope != gate.scope
                ))
            ):
                return Result.DENIED, None
            if declared_scope is None:
                planned = plan_prepared(before, action, gate.eligible, gate.selected)
                success = Result.PREPARED
            else:
                planned = plan_mark(before, action, gate.eligible, gate.scope, gate.selected)
                success = Result.DISPATCH_RISK
            if not isinstance(planned, PlannedSnapshotTransition):
                return planned

            if self._selected_act() != choice or self._fenced or self._snapshot is not before:
                return Result.UNKNOWN, None
            outcome = await self._commit(planned, success, gate.eligible, exact_act=choice)
            if arm_task is not None and outcome[0] is Result.DISPATCH_RISK and outcome[1] is not None:
                self._arm_allowance(ActFinalAllowance(outcome[1], self._snapshot, self._driver, arm_task, request))
            return outcome
        except asyncio.CancelledError:
            self.fence()
            raise
        except Exception:
            self.fence()
            return Result.UNKNOWN, None
        finally:
            self._pending = False

    def _current_act_allowance(self, allowance: ActFinalAllowance) -> DetachedActSelection | None:
        selection = self._selected_act()
        row = allowance.row
        gate = (
            selected_act_gate(allowance._request, selection, self._snapshot.revision)
            if selection is not None else None
        )
        if (
            gate is None or row.phase is not Phase.DISPATCH_RISK or row.action.nonce is not None
            or row.action.act_key not in self._snapshot.act_claims
            or row.act_selection != gate.selected or row.marker_scope is None
            or row.marker_revision != self._snapshot.revision
            or gate.scope.binding != row.marker_scope.binding or gate.scope.limits != row.marker_scope.limits
            or gate.scope.now.seconds < row.marker_scope.now.seconds
        ):
            return None
        return selection

    async def verify_act_final(self, allowance: ActFinalAllowance) -> bool:
        """Verify this exact Act marker and fresh independent authority; never consume it."""
        if not self._on_owner_loop() or type(allowance) is not ActFinalAllowance or self._allowance is not allowance:
            return False
        if not self._same_final_owner(allowance) or self._final_phase is not _FinalPhase.ARMED:
            self._clear_allowance()
            return False
        try:
            first = self._current_act_allowance(allowance)
            if first is None or not await self._verify_allowance(allowance):
                self._clear_allowance()
                return False
            if self._current_act_allowance(allowance) != first or not self._same_final_owner(allowance):
                self.fence()
                return False
            return True
        except asyncio.CancelledError:
            self.fence()
            raise
        except Exception:
            self.fence()
            return False


    def consume_act_for_admission(
        self, allowance: ActFinalAllowance, request: MockRequest, invoke: Callable[[Reservation], _T],
    ) -> tuple[_T | None, ActAdmissionWitness | None]:
        """Spend the direct Act allowance before any fallible check or fake invocation."""
        return self.consume_act_for_admission_bound(allowance, request, lambda checked: invoke(checked.row))

    def consume_act_for_admission_bound(
        self, allowance: ActFinalAllowance, request: MockRequest, invoke: Callable[[CheckedFinal], _T],
    ) -> tuple[_T | None, ActAdmissionWitness | None]:
        if (type(allowance) is not ActFinalAllowance or not self._consume_allowance(allowance)
                or type(request) is not MockRequest or request != allowance._request or self._source is None):
            return None, None
        self._pending = True
        try:
            choice = self._current_act_allowance(allowance)
            gate = selected_act_gate(request, choice, self._snapshot.revision) if choice is not None else None
            if (choice is None or gate is None
                    or self._selected_admission(allowance.row, gate.scope) is not None
                    or not self._same_final_owner(allowance)
                    or self._current_act_allowance(allowance) != choice
                    or not self._same_final_owner(allowance)):
                return None, None
            result = invoke(CheckedFinal(
                allowance.row, gate.eligible.current_owner, gate.eligible.expected_revision, gate.scope,
            ))
            if isawaitable(result):
                if iscoroutine(result):
                    result.close()
                return None, None
            if result is None or not self._same_final_owner(allowance):
                return None, None
            witness = ActAdmissionWitness(allowance, choice)
            self._admission_witness = witness
            self._loop.call_soon(self._expire_admission, witness)
            return result, witness
        except Exception:
            return None, None
        finally:
            self._pending = False

    async def record_detached_act_admission(
        self, witness: ActAdmissionWitness, event: AdmittedEvent | None,
    ) -> tuple[Result, Reservation | None]:
        """Settle only the independently selected exact event for a spent Act attempt."""
        if (not self._on_owner_loop() or type(witness) is not ActAdmissionWitness
                or self._admission_witness is not witness):
            return Result.UNKNOWN, None
        self._admission_witness = None
        if not self._same_final_owner(witness._allowance):
            return Result.UNKNOWN, None
        self._pending = True
        try:
            if type(event) is not AdmittedEvent or self._source is None:
                return Result.UNKNOWN, None
            choice = self._current_act_allowance(witness._allowance)
            if choice is None or choice != witness._selection:
                return Result.UNKNOWN, None
            gate = selected_act_gate(choice.request, choice, self._snapshot.revision)
            if gate is None:
                return Result.UNKNOWN, None
            selected = self._selected_admission(witness.row, gate.scope)
            if (type(selected) is not AdmittedEvent or selected != event
                    or self._current_act_allowance(witness._allowance) != choice
                    or not self._same_final_owner(witness._allowance)):
                return Result.UNKNOWN, None
            planned = plan_admission(self._snapshot, witness.row, gate.scope, event)
            if planned is None:
                return Result.UNKNOWN, None
            outcome = await self._commit(planned, Result.ADMITTED, gate.eligible, exact_act=choice)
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
