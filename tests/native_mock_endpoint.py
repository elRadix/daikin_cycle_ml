"""Deterministic independent fake endpoint stream for NC0 integration tests.

This is not a second journal, adapter or durable store. The only event source
is an actual, counted invocation of this test endpoint. Neither argument data
nor a transport acknowledgment is a proof of admission or a readback. The
simulator must supply the clock and any later observation independently.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from custom_components.daikin_cycle_ml.engine.native_backend_contract import ReadbackOrigin
from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    BindingSnapshot,
    MonotonicStamp,
    Quantity,
    binding_matches,
)
from tests.native_mock_gateway import FakeReceipt, MockEnvelope
from tests.native_mock_journal import Action

_MAX_SEQUENCE = 2**63 - 1


@dataclass(frozen=True)
class EndpointAdmission:
    """Immutable event issued by the independent fake endpoint."""

    action: Action
    binding: BindingSnapshot
    marker_revision: int
    admission_id: str
    sequence: int
    observed: MonotonicStamp


@dataclass(frozen=True)
class EndpointObservation:
    """Independent sample; the value comes from the simulator, not the command."""

    admission: EndpointAdmission
    sequence: int
    observed: MonotonicStamp
    value: Quantity
    origin: ReadbackOrigin


class IndependentMockEndpoint:
    """A transient stream, called from the mock gateway.

    The simulator, not the action, selects a unique stream ID per producer
    epoch. This fixture does not establish durable identity across restarts.
    """

    def __init__(
        self, binding: BindingSnapshot, stream_id: str, clock: Callable[[], MonotonicStamp],
        *, lose_transport_ack: bool = False,
    ) -> None:
        if (
            not binding_matches(binding, binding)
            or type(stream_id) is not str
            or not 1 <= len(stream_id) <= 64
            or not all(char.isprintable() and not char.isspace() for char in stream_id)
        ):
            raise ValueError("fixture must select an exact binding and stream identity")
        self._binding = binding
        self._stream_id = stream_id
        self._clock = clock
        self._lose_transport_ack = lose_transport_ack
        self._last = -1
        self._sequence = 0
        self._invocations = 0
        self._admissions: dict[str, EndpointAdmission] = {}
        self._observations: dict[tuple[str, int], EndpointObservation] = {}

    @property
    def binding(self) -> BindingSnapshot:
        return self._binding

    @property
    def invocations(self) -> int:
        return self._invocations

    def _checked_stamp(self) -> MonotonicStamp | None:
        stamp = self._clock()
        if (
            type(stamp) is not MonotonicStamp
            or type(stamp.epoch) is not str
            or stamp.epoch != self.binding.fence.epoch
            or type(stamp.seconds) is not int
            or not 0 <= stamp.seconds <= _MAX_SEQUENCE
            or stamp.seconds < self._last
            or self._sequence >= _MAX_SEQUENCE
        ):
            return None
        return stamp

    def _advance(self, stamp: MonotonicStamp) -> int:
        self._sequence += 1
        self._last = cast(int, stamp.seconds)
        return self._sequence

    def invoke(self, envelope: MockEnvelope) -> FakeReceipt:
        """Count an exact synthetic invocation and then issue its causal event."""

        if (
            type(envelope) is not MockEnvelope
            or not binding_matches(self.binding, envelope.binding)
            or type(envelope.action) is not Action
            or envelope.action.owner.resource != self.binding.resource
            or envelope.action.owner.fence != self.binding.fence
            or type(envelope.marker_revision) is not int
            or not 0 < envelope.marker_revision <= _MAX_SEQUENCE
            or envelope.action.action_id in self._admissions
        ):
            return FakeReceipt.UNKNOWN
        stamp = self._checked_stamp()
        if stamp is None:
            return FakeReceipt.UNKNOWN

        self._invocations += 1
        sequence = self._advance(stamp)
        self._admissions[envelope.action.action_id] = EndpointAdmission(
            envelope.action, self.binding, envelope.marker_revision,
            f"{self._stream_id}:{sequence}", sequence, stamp,
        )
        return FakeReceipt.UNKNOWN if self._lose_transport_ack else FakeReceipt.ACK

    def select_admission(self, envelope: MockEnvelope) -> EndpointAdmission | None:
        """Read source-issued evidence for the exact envelope, never just its ID."""

        if type(envelope) is not MockEnvelope or type(envelope.action) is not Action:
            return None
        event = self._admissions.get(envelope.action.action_id)
        if (
            event is None
            or event.action != envelope.action
            or type(envelope.marker_revision) is not int
            or event.marker_revision != envelope.marker_revision
            or not binding_matches(event.binding, envelope.binding)
        ):
            return None
        return event

    def observe(self, admitted: EndpointAdmission, value: Quantity) -> EndpointObservation | None:
        """Publish a separate independent observation of a source-issued event."""

        if (
            type(admitted) is not EndpointAdmission
            or self._admissions.get(admitted.action.action_id) is not admitted
            or type(value) is not Quantity
        ):
            return None
        stamp = self._checked_stamp()
        if stamp is None or stamp.seconds <= admitted.observed.seconds:
            return None

        observation = EndpointObservation(
            admitted, self._advance(stamp), stamp, value, ReadbackOrigin.MOCK_INDEPENDENT,
        )
        self._observations[admitted.admission_id, observation.sequence] = observation
        return observation

    def select_observation(self, admitted: EndpointAdmission, sequence: int) -> EndpointObservation | None:
        """Look up independent sample selection without accepting caller evidence."""

        if type(sequence) is not int or type(admitted) is not EndpointAdmission:
            return None
        observation = self._observations.get((admitted.admission_id, sequence))
        if observation is None or observation.admission is not admitted:
            return None
        return observation

    def select_latest_observation(self, admitted: EndpointAdmission) -> EndpointObservation | None:
        """Latest source-issued sample for this exact admission, even if contradictory."""
        if type(admitted) is not EndpointAdmission or self._admissions.get(admitted.action.action_id) is not admitted:
            return None
        # The stream publishes monotonically sequenced observations. Reuse
        # its existing insertion order rather than caching another view.
        return next((sample for sample in reversed(self._observations.values()) if sample.admission is admitted), None)
