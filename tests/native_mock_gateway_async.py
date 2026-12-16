"""One offline detached Ask fixture; no real service, transport or authority."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from tests.native_mock_gateway import (
    MockEnvelope,
    MockRequest,
    MockRestoreContext,
    MockSelectedContext,
    _admitted_event,
    _current_selected,
    _mock_scope,
    _same_restore,
)

from custom_components.daikin_cycle_ml.engine.native_control_gateway import (
    FakeReceipt,
    FinalDisposition,
    GatewayStatus,
    Phase,
    Step,
    complete_mock_gateway,
)
from tests.native_mock_journal import (
    Action,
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
        DetachedPrepared,
        FinalAllowance,
        RestoreAdmissionWitness,
        RestoreFinalAllowance,
    )


async def run_detached_mock_gateway(
    request: MockRequest,
    journal: DetachedPrepared,
    declared_marker: SelectedMockScope,
    select_current: Callable[[], MockSelectedContext],
    source: EndpointJournalSource,
    *,
    collect_admission: bool = False,
) -> GatewayStatus:
    """Use the true detached fixture lease, then hand off synchronously once if allowed."""
    action = request.action
    if not _current_selected(request, select_current(), before_reservation=True):
        return GatewayStatus.DENIED
    result, row = await journal.reserve(action)
    if result is Result.EXISTING:
        return GatewayStatus.EXISTING
    if result is Result.UNKNOWN:
        return GatewayStatus.PREPARE_UNKNOWN
    if result is not Result.PREPARED or row is None:
        return GatewayStatus.DENIED

    current = select_current()
    if (
        not _current_selected(request, current, before_reservation=False)
        or _mock_scope(current) != declared_marker
    ):
        return GatewayStatus.DENIED

    allowance = await journal.mark_for_final(action, declared_marker)
    if allowance is None or not await journal.verify_final(allowance):
        return GatewayStatus.MARKER_UNKNOWN

    event: AdmittedEvent | None = None
    witness: AdmissionWitness | None = None

    def final(
        candidate: MockRequest, verified: FinalAllowance, invoke: Callable[[MockEnvelope], FakeReceipt],
    ) -> FinalDisposition | None:
        nonlocal event, witness

        def envelope(locked: Reservation) -> MockEnvelope | None:
            latest = select_current()
            if (
                not _current_selected(candidate, latest, before_reservation=False)
                or locked.action != candidate.action
                or locked.expires_at != latest.expires_at
                or type(locked.marker_revision) is not int
            ):
                return None
            current_scope = _mock_scope(latest)
            marker_scope = locked.marker_scope
            if (
                marker_scope is None
                or marker_scope.binding != current_scope.binding
                or marker_scope.limits != current_scope.limits
                or marker_scope.now.seconds > current_scope.now.seconds
            ):
                return None
            return MockEnvelope(locked.action, current_scope.binding, locked.marker_revision)

        def transport(locked: Reservation) -> FakeReceipt | None:
            current_envelope = envelope(locked)
            return None if current_envelope is None else invoke(current_envelope)

        def collect(locked: Reservation) -> AdmittedEvent | None:
            current_envelope = envelope(locked)
            return None if current_envelope is None else _admitted_event(source, current_envelope, invoke)

        # The journal burns this permit before reselecting or invoking anything.
        # Neither the transport receipt nor the consumed permit is an event.
        if collect_admission is True:
            event, witness = journal.consume_for_admission(verified, candidate.action, collect)
            return FinalDisposition.UNKNOWN if event is None or witness is None else None
        transported = journal.consume_final(verified, candidate.action, transport)
        return FinalDisposition.DENIED if transported is None else None

    # FINAL is still synchronous and never persists. A separate worker may
    # settle only the exact independently selected admission from this task.
    status = complete_mock_gateway(request, Step(Phase.NEW, allowance), final, source.endpoint.invoke)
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
    result, prepared = await journal.prepare_detached_restore(confirmed, request)
    if result is Result.EXISTING:
        return DetachedMockRestoreOutcome(GatewayStatus.EXISTING)
    if result is Result.UNKNOWN:
        return DetachedMockRestoreOutcome(GatewayStatus.PREPARE_UNKNOWN)
    if result is not Result.RESTORE_PREPARED or prepared is None:
        return DetachedMockRestoreOutcome(GatewayStatus.DENIED)

    if not _same_restore(request, permit, select_current()):
        return DetachedMockRestoreOutcome(GatewayStatus.DENIED)
    allowance = await journal.mark_restore_for_final(prepared)
    if allowance is None or not await journal.verify_restore_final(allowance):
        return DetachedMockRestoreOutcome(GatewayStatus.MARKER_UNKNOWN)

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

    status = complete_mock_gateway(request, Step(Phase.NEW, allowance), final, source.endpoint.invoke)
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

    result, row = await journal.reserve_detached_act(request)
    if result is Result.EXISTING:
        return GatewayStatus.EXISTING
    if result is Result.UNKNOWN:
        return GatewayStatus.PREPARE_UNKNOWN
    if result is not Result.PREPARED or row is None or row.act_selection != selected_act:
        return GatewayStatus.DENIED

    current = select_current()
    if (
        not _current_selected(request, current, before_reservation=False, allow_act=True)
        or current.act_evidence is None or current.act_evidence.selection != selected_act
    ):
        return GatewayStatus.DENIED
    scope = _mock_scope(current)
    allowance = await journal.mark_detached_act_for_final(request, scope)
    if allowance is None or not await journal.verify_act_final(allowance):
        return GatewayStatus.MARKER_UNKNOWN

    event: AdmittedEvent | None = None
    witness: ActAdmissionWitness | None = None

    def final(
        candidate: MockRequest, verified: ActFinalAllowance, invoke: Callable[[MockEnvelope], FakeReceipt],
    ) -> FinalDisposition:
        nonlocal event, witness

        def collect(locked: Reservation) -> AdmittedEvent | None:
            latest = select_current()
            if (
                locked.action != candidate.action or locked.act_selection != selected_act
                or locked.expires_at != latest.expires_at or type(locked.marker_revision) is not int
                or not _current_selected(candidate, latest, before_reservation=False, allow_act=True)
                or latest.act_evidence is None or latest.act_evidence.selection != selected_act
            ):
                return None
            current_scope = _mock_scope(latest)
            if (
                locked.marker_scope is None or locked.marker_scope.binding != current_scope.binding
                or locked.marker_scope.limits != current_scope.limits
                or locked.marker_scope.now.seconds > current_scope.now.seconds
            ):
                return None
            return _admitted_event(
                source, MockEnvelope(locked.action, current_scope.binding, locked.marker_revision), invoke,
            )

        event, witness = journal.consume_act_for_admission(verified, candidate, collect)
        return FinalDisposition.UNKNOWN

    status = complete_mock_gateway(request, Step(Phase.NEW, allowance), final, source.endpoint.invoke)
    if event is None or witness is None:
        return status
    result, persisted = await journal.record_detached_act_admission(witness, event)
    if result is Result.ADMITTED and persisted is not None and persisted.admission == event:
        return GatewayStatus.MOCK_ADMISSION_RECORDED
    return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
