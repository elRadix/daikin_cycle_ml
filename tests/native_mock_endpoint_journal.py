"""Read-only fixture adapter from an independent fake endpoint to journal evidence."""

from dataclasses import dataclass

from custom_components.daikin_cycle_ml.engine.native_backend_contract import ReadbackOrigin
from custom_components.daikin_cycle_ml.engine.native_control_contracts import BindingSnapshot
from tests.native_mock_endpoint import EndpointAdmission, EndpointObservation, IndependentMockEndpoint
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

    def _exact_admission(self, admission: AdmittedEvent) -> EndpointAdmission | None:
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
        return event if event is not None and _journal_event(event) == admission else None

    @staticmethod
    def _journal_readback(event: EndpointAdmission, observed: EndpointObservation | None) -> CorrelatedMockReadback | None:
        if observed is None or observed.origin is not ReadbackOrigin.MOCK_INDEPENDENT:
            return None
        return CorrelatedMockReadback(
            event.action, event.binding, event.admission_id, event.sequence, observed.sequence,
            observed.observed, observed.value, True,
        )

    def select_readback(self, admission: AdmittedEvent, sequence: int) -> CorrelatedMockReadback | None:
        event = self._exact_admission(admission)
        return self._journal_readback(event, self.endpoint.select_observation(event, sequence)) if event is not None else None

    def select_latest_readback(self, admission: AdmittedEvent) -> CorrelatedMockReadback | None:
        """Read the independent latest value without a sequence chosen by the caller."""
        event = self._exact_admission(admission)
        return self._journal_readback(event, self.endpoint.select_latest_observation(event)) if event is not None else None
