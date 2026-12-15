"""Boundary tests for the mock gateway skeleton, not for physical execution."""

from dataclasses import replace

import pytest

from tests.native_mock_gateway import (
    FakeReceipt,
    GatewayPorts,
    GatewayStatus,
    Phase,
    Step,
    run_mock_gateway,
)

_REQUEST = object()
_PREPARED = object()
_MARKER = object()
_ENVELOPE = object()


def _flow(*, prepare=Step(Phase.NEW, _PREPARED), marked=Step(Phase.NEW, _MARKER),
          handoff="send", receipt=FakeReceipt.ACK):
    events = []

    def reserve(request):
        assert request is _REQUEST
        events.append("reserve")
        return prepare

    def mark(request, prepared):
        assert request is _REQUEST and prepared is _PREPARED
        events.append("mark")
        return marked

    def final(request, marker, callback):
        assert request is _REQUEST and marker is _MARKER
        events.append("recheck")
        if handoff == "deny":
            return
        if handoff == "timeout_before":
            raise TimeoutError
        callback(_ENVELOPE)
        if handoff == "double":
            callback(_ENVELOPE)
        if handoff == "timeout_after":
            raise TimeoutError

    def backend(envelope):
        assert envelope is _ENVELOPE
        events.append("fake")
        return receipt

    return GatewayPorts(reserve, mark, final, backend), events


@pytest.mark.parametrize(("phase", "outcome"), [
    (Phase.UNKNOWN, GatewayStatus.PREPARE_UNKNOWN),
    (Phase.EXISTING, GatewayStatus.EXISTING),
    (Phase.DENIED, GatewayStatus.DENIED),
    (Phase.NEW, GatewayStatus.DENIED),
])
def test_nc0_skeleton_no_marker_or_handoff_without_new_acknowledged_prepared(phase, outcome):
    ports, events = _flow(prepare=Step(phase))
    assert run_mock_gateway(_REQUEST, ports) is outcome
    assert events == ["reserve"]


@pytest.mark.parametrize(("phase", "outcome"), [
    (Phase.UNKNOWN, GatewayStatus.MARKER_UNKNOWN),
    (Phase.EXISTING, GatewayStatus.EXISTING),
    (Phase.DENIED, GatewayStatus.DENIED),
    (Phase.NEW, GatewayStatus.DENIED),
])
def test_nc0_skeleton_never_hands_off_without_new_acknowledged_marker(phase, outcome):
    ports, events = _flow(marked=Step(phase))
    assert run_mock_gateway(_REQUEST, ports) is outcome
    assert events == ["reserve", "mark"]


@pytest.mark.parametrize(("handoff", "receipt", "outcome", "calls"), [
    ("deny", FakeReceipt.ACK, GatewayStatus.DENIED, 0),
    ("timeout_before", FakeReceipt.ACK, GatewayStatus.HANDOFF_OUTCOME_UNKNOWN, 0),
    ("timeout_after", FakeReceipt.ACK, GatewayStatus.HANDOFF_OUTCOME_UNKNOWN, 1),
    ("send", FakeReceipt.UNKNOWN, GatewayStatus.HANDOFF_OUTCOME_UNKNOWN, 1),
    ("send", FakeReceipt.ACK, GatewayStatus.AWAITING_MOCK_READBACK, 1),
    ("double", FakeReceipt.ACK, GatewayStatus.AWAITING_MOCK_READBACK, 1),
])
def test_nc0_skeleton_fake_handoff_follows_final_recheck_and_ack_is_not_readback(handoff, receipt, outcome, calls):
    ports, events = _flow(handoff=handoff, receipt=receipt)
    assert run_mock_gateway(_REQUEST, ports) is outcome
    assert events == ["reserve", "mark", "recheck", *(["fake"] * calls)]


def test_nc0_skeleton_timeout_inside_fake_handoff_is_ambiguous():
    ports, events = _flow()

    def timeout_backend(envelope):
        assert envelope is _ENVELOPE
        events.append("fake")
        raise TimeoutError

    assert run_mock_gateway(_REQUEST, replace(ports, fake_backend=timeout_backend)) is (
        GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    )
    assert events == ["reserve", "mark", "recheck", "fake"]


def test_nc0_skeleton_final_port_cannot_hand_off_after_guard_returns():
    ports, events = _flow()
    captured = []

    def final(request, marker, callback):
        assert request is _REQUEST and marker is _MARKER
        captured.append(callback)

    assert run_mock_gateway(_REQUEST, replace(ports, final_handoff=final)) is GatewayStatus.DENIED
    assert captured[0](_ENVELOPE) is FakeReceipt.UNKNOWN
    assert events == ["reserve", "mark"]
