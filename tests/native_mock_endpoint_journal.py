"""Read-only fixture adapter from an independent fake endpoint to journal evidence."""

from dataclasses import dataclass

from custom_components.daikin_cycle_ml.engine.native_backend_contract import ReadbackOrigin
from custom_components.daikin_cycle_ml.engine.native_control_contracts import BindingSnapshot
from tests.native_mock_endpoint import EndpointAdmission, IndependentMockEndpoint
from tests.native_mock_gateway import MockEnvelope
from tests.native_mock_journal import Action, AdmittedEvent, CorrelatedMockReadback


def _journal_event(event: EndpointAdmission) -> AdmittedEvent:
    return AdmittedEvent(
        event.action, event.binding, event.marker_revision, event.admission_id, event.sequence, event.observed,
    )


@dataclass(frozen=True)
class EndpointJournalSource:
    """Select evidence from a counted source, never adopt a caller declaration."""

    endpoint: IndependentMockEndpoint

    def select_admission(
        self, marker_action: Action, binding: BindingSnapshot, marker_revision: int,
    ) -> AdmittedEvent | None:
        event = self.endpoint.select_admission(MockEnvelope(marker_action, binding, marker_revision))
        return _journal_event(event) if event is not None else None

    def select_readback(self, admission: AdmittedEvent, sequence: int) -> CorrelatedMockReadback | None:
        if (
            type(admission) is not AdmittedEvent
            or type(admission.sequence) is not int
            or type(admission.marker_revision) is not int
            or type(admission.observed.seconds) is not int
        ):
            return None
        event = self.endpoint.select_admission(MockEnvelope(
            admission.action, admission.binding, admission.marker_revision,
        ))
        if event is None or _journal_event(event) != admission:
            return None

        observed = self.endpoint.select_observation(event, sequence)
        if observed is None or observed.origin is not ReadbackOrigin.MOCK_INDEPENDENT:
            return None
        return CorrelatedMockReadback(
            event.action, event.binding, event.admission_id, event.sequence, observed.sequence,
            observed.observed, observed.value, True,
        )
