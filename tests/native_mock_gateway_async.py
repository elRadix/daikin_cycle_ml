"""One offline detached Ask fixture; no real service, transport or authority."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from custom_components.daikin_cycle_ml.engine.native_control_gateway import (
    FakeReceipt,
    FinalDisposition,
    GatewayStatus,
    Phase,
    Step,
    complete_mock_gateway,
)
from tests.native_mock_gateway import (
    MockEnvelope,
    MockRequest,
    MockSelectedContext,
    _admitted_event,
    _current_selected,
    _mock_scope,
)
from tests.native_mock_journal import AdmittedEvent, Reservation, Result, SelectedMockScope

if TYPE_CHECKING:
    from tests.native_mock_endpoint_journal import EndpointJournalSource
    from tests.native_mock_prepared_async import AdmissionWitness, DetachedPrepared, FinalAllowance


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
