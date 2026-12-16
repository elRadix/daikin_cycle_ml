"""One offline detached Ask fixture; no real service, transport or authority."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from custom_components.daikin_cycle_ml.engine.native_control_gateway import (
    FakeReceipt,
    FinalDisposition,
    GatewayStatus,
    Phase,
    Step,
    run_detached_mock_gateway_steps,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    BindingSnapshot,
    binding_matches,
)
from tests.native_mock_gateway import (
    MockEnvelope,
    MockRequest,
    MockRestoreContext,
    MockSelectedContext,
    _admitted_event,
    _current_selected,
    _mock_scope,
    _same_restore,
    _step,
)
from tests.native_mock_journal import (
    Action,
    ActSelection,
    AdmittedEvent,
    Reservation,
    RestoreRequest,
    Result,
    SelectedMockScope,
)

if TYPE_CHECKING:
    from tests.native_mock_endpoint_journal import EndpointJournalSource
    from tests.native_mock_prepared_async import (
        ActAdmissionWitness,
        ActFinalAllowance,
        AdmissionWitness,
        CheckedFinal,
        DetachedPrepared,
        FinalAllowance,
        RestoreAdmissionWitness,
        RestoreFinalAllowance,
    )


def _checked_final_envelope(
    request: MockRequest,
    checked: CheckedFinal,
    select_current: Callable[[], MockSelectedContext],
    *,
    act: ActSelection | None = None,
    select_final_binding: Callable[[], BindingSnapshot | None] | None = None,
) -> MockEnvelope | None:
    row = checked.row
    current = select_current()
    marker = row.marker_scope
    is_act = act is not None
    if (
        row.action != request.action
        or checked.owner != row.action.owner
        or type(checked.revision) is not int
        or row.marker_revision != checked.revision
        or marker is None
        or row.expires_at != current.expires_at
        or row.act_selection != act
        or not _current_selected(request, current, before_reservation=False, allow_act=is_act)
    ):
        return None
    if is_act and (current.act_evidence is None or current.act_evidence.selection != act):
        return None
    scope = _mock_scope(current)
    if (
        scope != checked.scope
        or marker.binding != scope.binding
        or marker.limits != scope.limits
        or marker.now.epoch != scope.now.epoch
        or marker.now.seconds > scope.now.seconds
    ):
        return None
    if select_final_binding is not None:
        selected = select_final_binding()
        if selected is None or not binding_matches(selected, scope.binding):
            return None
    return MockEnvelope(row.action, scope.binding, checked.revision)


async def run_detached_mock_gateway(
    request: MockRequest,
    journal: DetachedPrepared,
    declared_marker: SelectedMockScope,
    select_current: Callable[[], MockSelectedContext],
    source: EndpointJournalSource,
    *,
    collect_admission: bool = False,
    select_final_binding: Callable[[], BindingSnapshot | None] | None = None,
) -> GatewayStatus:
    """Use the true detached fixture lease, then hand off synchronously once if allowed."""
    async def reserve(candidate: MockRequest) -> Step[Reservation]:
        if not _current_selected(candidate, select_current(), before_reservation=True):
            return Step(Phase.DENIED)
        result, row = await journal.reserve(candidate.action)
        return _step(result, row, Result.PREPARED)

    async def mark(candidate: MockRequest, _prepared: Reservation) -> Step[FinalAllowance]:
        current = select_current()
        if (
            not _current_selected(candidate, current, before_reservation=False)
            or _mock_scope(current) != declared_marker
        ):
            return Step(Phase.DENIED)
        allowance = await journal.mark_for_final(candidate.action, declared_marker)
        if allowance is None or not await journal.verify_final(allowance):
            return Step(Phase.UNKNOWN)
        return Step(Phase.NEW, allowance)

    event: AdmittedEvent | None = None
    witness: AdmissionWitness | None = None

    def final(
        candidate: MockRequest, verified: FinalAllowance, invoke: Callable[[MockEnvelope], FakeReceipt],
    ) -> FinalDisposition | None:
        nonlocal event, witness

        def transport(checked: CheckedFinal) -> FakeReceipt | None:
            current_envelope = _checked_final_envelope(
                candidate, checked, select_current, select_final_binding=select_final_binding,
            )
            return None if current_envelope is None else invoke(current_envelope)

        def collect(checked: CheckedFinal) -> AdmittedEvent | None:
            current_envelope = _checked_final_envelope(
                candidate, checked, select_current, select_final_binding=select_final_binding,
            )
            return None if current_envelope is None else _admitted_event(source, current_envelope, invoke)

        # The journal burns this permit before reselecting or invoking anything.
        # Neither the transport receipt nor the consumed permit is an event.
        if collect_admission is True:
            event, witness = journal.consume_for_admission_bound(verified, candidate.action, collect)
            return FinalDisposition.UNKNOWN if event is None or witness is None else None
        transported = journal.consume_final_bound(verified, candidate.action, transport)
        return FinalDisposition.DENIED if transported is None else None

    # FINAL is still synchronous and never persists. A separate worker may
    # settle only the exact independently selected admission from this task.
    status = await run_detached_mock_gateway_steps(request, reserve, mark, final, source.endpoint.invoke)
    if event is None or witness is None:
        return status
    result, persisted = await journal.record_detached_admission(witness, event)
    if result is Result.ADMITTED and persisted is not None and persisted.admission == event:
        return GatewayStatus.MOCK_ADMISSION_RECORDED
    return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN


@dataclass(frozen=True, slots=True)
class DetachedMockRestoreOutcome:
    """A direct fixture result, not a reconstruction from a recovered store."""

    status: GatewayStatus
    admitted: Reservation | None = None


async def run_detached_mock_restore(
    confirmed: Reservation,
    request: RestoreRequest,
    journal: DetachedPrepared,
    select_current: Callable[[], MockRestoreContext],
    source: EndpointJournalSource,
) -> GatewayStatus:
    """Preserve the status-only fixture interface."""
    return (await run_detached_mock_restore_admission(confirmed, request, journal, select_current, source)).status


async def run_detached_mock_restore_admission(
    confirmed: Reservation,
    request: RestoreRequest,
    journal: DetachedPrepared,
    select_current: Callable[[], MockRestoreContext],
    source: EndpointJournalSource,
) -> DetachedMockRestoreOutcome:
    """Use a separate scoped restore permission and the same inert FINAL entry point."""
    initial = select_current()
    permit = initial.permit
    if permit is None or not _same_restore(request, permit, initial):
        return DetachedMockRestoreOutcome(GatewayStatus.DENIED)
    selected_permit = permit

    async def reserve(candidate: RestoreRequest) -> Step[Reservation]:
        result, row = await journal.prepare_detached_restore(confirmed, candidate)
        return _step(result, row, Result.RESTORE_PREPARED)

    async def mark(candidate: RestoreRequest, prepared: Reservation) -> Step[RestoreFinalAllowance]:
        if not _same_restore(candidate, selected_permit, select_current()):
            return Step(Phase.DENIED)
        allowance = await journal.mark_restore_for_final(prepared)
        if allowance is None or not await journal.verify_restore_final(allowance):
            return Step(Phase.UNKNOWN)
        return Step(Phase.NEW, allowance)

    event: AdmittedEvent | None = None
    witness: RestoreAdmissionWitness | None = None

    def final(
        candidate: RestoreRequest, verified: RestoreFinalAllowance, invoke: Callable[[MockEnvelope], FakeReceipt],
    ) -> FinalDisposition:
        nonlocal event, witness

        def collect(locked: Reservation, restore_action: Action) -> AdmittedEvent | None:
            current = select_current()
            saved = locked.restore
            if (
                saved is None or locked.action != candidate.held_action
                or saved.authorization != permit or saved.action != restore_action
                or type(saved.mark_revision) is not int
                or not _same_restore(candidate, permit, current)
            ):
                return None
            return _admitted_event(source, MockEnvelope(restore_action, current.scope.binding, saved.mark_revision), invoke)

        # Only the distinct, consumed restore allowance may reach this callback.
        event, witness = journal.consume_restore_for_admission(verified, candidate, collect)
        return FinalDisposition.UNKNOWN

    status = await run_detached_mock_gateway_steps(request, reserve, mark, final, source.endpoint.invoke)
    if event is None or witness is None:
        return DetachedMockRestoreOutcome(status)
    result, persisted = await journal.record_detached_restore_admission(witness, event)
    if (
        result is Result.RESTORE_ADMITTED and persisted is not None
        and persisted.restore is not None and persisted.restore.event == event
    ):
        return DetachedMockRestoreOutcome(GatewayStatus.MOCK_ADMISSION_RECORDED, persisted)
    return DetachedMockRestoreOutcome(GatewayStatus.HANDOFF_OUTCOME_UNKNOWN)


async def settle_detached_mock_restore(
    outcome: DetachedMockRestoreOutcome,
    selected_sequence: int,
    journal: DetachedPrepared,
    source: EndpointJournalSource,
) -> tuple[Result, Reservation | None]:
    """Select later independent observation and attempt release without a fake callback."""
    admitted = outcome.admitted
    if (
        outcome.status is not GatewayStatus.MOCK_ADMISSION_RECORDED or admitted is None
        or admitted.restore is None or admitted.restore.event is None
    ):
        return Result.UNKNOWN, None

    reading = None
    if type(selected_sequence) is int:
        try:
            reading = source.select_readback(admitted.restore.event, selected_sequence)
        except Exception:
            # Treat selector failure as missing evidence; the journal keeps the hold.
            pass
    return await journal.settle_detached_restore(admitted, reading)


async def run_detached_mock_act(
    request: MockRequest,
    journal: DetachedPrepared,
    select_current: Callable[[], MockSelectedContext],
    source: EndpointJournalSource,
    *,
    select_final_binding: Callable[[], BindingSnapshot | None] | None = None,
) -> GatewayStatus:
    """Explicit test-only Act lane; never borrow the Ask nonce or restore permit."""
    action = request.action
    initial = select_current()
    evidence = initial.act_evidence
    if (
        action.act_key is None or evidence is None
        or not _current_selected(request, initial, before_reservation=True, allow_act=True)
    ):
        return GatewayStatus.DENIED
    selected_act = evidence.selection

    async def reserve(candidate: MockRequest) -> Step[Reservation]:
        result, row = await journal.reserve_detached_act(candidate)
        return _step(result, row, Result.PREPARED)

    async def mark(candidate: MockRequest, prepared: Reservation) -> Step[ActFinalAllowance]:
        if prepared.act_selection != selected_act:
            return Step(Phase.DENIED)
        current = select_current()
        if (
            not _current_selected(candidate, current, before_reservation=False, allow_act=True)
            or current.act_evidence is None or current.act_evidence.selection != selected_act
        ):
            return Step(Phase.DENIED)
        scope = _mock_scope(current)
        allowance = await journal.mark_detached_act_for_final(candidate, scope)
        if allowance is None or not await journal.verify_act_final(allowance):
            return Step(Phase.UNKNOWN)
        return Step(Phase.NEW, allowance)

    event: AdmittedEvent | None = None
    witness: ActAdmissionWitness | None = None

    def final(
        candidate: MockRequest, verified: ActFinalAllowance, invoke: Callable[[MockEnvelope], FakeReceipt],
    ) -> FinalDisposition:
        nonlocal event, witness

        def collect(checked: CheckedFinal) -> AdmittedEvent | None:
            envelope = _checked_final_envelope(
                candidate, checked, select_current, act=selected_act, select_final_binding=select_final_binding,
            )
            return None if envelope is None else _admitted_event(source, envelope, invoke)

        event, witness = journal.consume_act_for_admission_bound(verified, candidate, collect)
        return FinalDisposition.UNKNOWN

    status = await run_detached_mock_gateway_steps(request, reserve, mark, final, source.endpoint.invoke)
    if event is None or witness is None:
        return status
    result, persisted = await journal.record_detached_act_admission(witness, event)
    if result is Result.ADMITTED and persisted is not None and persisted.admission == event:
        return GatewayStatus.MOCK_ADMISSION_RECORDED
    return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
