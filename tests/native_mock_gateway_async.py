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
    _current_selected,
    _mock_scope,
)
from tests.native_mock_journal import Reservation, Result, SelectedMockScope

if TYPE_CHECKING:
    from tests.native_mock_endpoint_journal import EndpointJournalSource
    from tests.native_mock_prepared_async import DetachedPrepared, FinalAllowance


async def run_detached_mock_gateway(
    request: MockRequest,
    journal: DetachedPrepared,
    declared_marker: SelectedMockScope,
    select_current: Callable[[], MockSelectedContext],
    source: EndpointJournalSource,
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

    def final(
        candidate: MockRequest, verified: FinalAllowance, invoke: Callable[[MockEnvelope], FakeReceipt],
    ) -> FinalDisposition | None:
        def guarded(locked: Reservation) -> FakeReceipt | None:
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
            return invoke(MockEnvelope(locked.action, current_scope.binding, locked.marker_revision))

        # The journal owns this one-use permit and burns it before the
        # independent selection above. No await or persistence inside FINAL.
        transported = journal.consume_final(verified, candidate.action, guarded)
        return FinalDisposition.DENIED if transported is None else None

    # No intervening await: only the verified original task may attempt FINAL.
    # An endpoint receipt does not settle the risk journal or confirm state.
    return complete_mock_gateway(request, Step(Phase.NEW, allowance), final, source.endpoint.invoke)
