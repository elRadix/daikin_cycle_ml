"""Evidence-source fixtures for later correlated, test-only gateway work."""

from dataclasses import replace

import pytest
from tests.test_1087_native_mock_gateway_integration import (
    ACTION,
    BINDING,
    CONTEXT,
    EMPTY,
    FENCE,
    NOW,
    ORIGINAL,
    REQUEST,
    WANTED,
)

from custom_components.daikin_cycle_ml.engine.native_backend_contract import ReadbackOrigin
from custom_components.daikin_cycle_ml.engine.native_control_contracts import MonotonicStamp
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_gateway import (
    FakeReceipt,
    GatewayStatus,
    MockEnvelope,
    run_integrated_mock_gateway,
)
from tests.native_mock_journal import FakeReservationStore

ENVELOPE = MockEnvelope(ACTION, BINDING, 2)


def _endpoint(*, lost=False, stream_id="fixture-independent-A", binding=BINDING):
    clock = [NOW]
    source = IndependentMockEndpoint(binding, stream_id, lambda: clock[0], lose_transport_ack=lost)
    return source, clock


def test_endpoint_has_no_event_or_observation_before_gateway_counts_real_fake_invocation():
    endpoint, clock = _endpoint()
    journal = FakeReservationStore(EMPTY)
    assert endpoint.invocations == 0
    assert endpoint.select_admission(ENVELOPE) is None
    assert endpoint.select_admission(None) is None
    assert endpoint.select_admission(replace(ENVELOPE, action=None)) is None
    assert endpoint.observe(None, WANTED) is None
    assert run_integrated_mock_gateway(REQUEST, journal, lambda: CONTEXT, endpoint.invoke) is (
        GatewayStatus.AWAITING_MOCK_READBACK
    )
    admitted = endpoint.select_admission(ENVELOPE)
    assert admitted is not None
    assert endpoint.invocations == 1
    assert admitted.binding == BINDING and admitted.action == ACTION and admitted.marker_revision == 2
    assert admitted.sequence == 1 and admitted.observed == NOW
    assert endpoint.select_observation(admitted, 2) is None
    assert endpoint.observe(admitted, ORIGINAL) is None  # not strictly post-admission
    clock[0] = replace(NOW, seconds=11)
    reading = endpoint.observe(admitted, ORIGINAL)
    assert reading is not None and reading.value != ACTION.wanted
    assert reading.origin is ReadbackOrigin.MOCK_INDEPENDENT
    assert reading.sequence == 2 and reading.observed.seconds == 11
    assert endpoint.select_observation(admitted, 2) is reading


def test_lost_transport_ack_does_not_invent_readback_or_retry_and_event_source_is_separate():
    endpoint, clock = _endpoint(lost=True)
    journal = FakeReservationStore(EMPTY)
    assert run_integrated_mock_gateway(REQUEST, journal, lambda: CONTEXT, endpoint.invoke) is (
        GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    )
    admitted = endpoint.select_admission(ENVELOPE)
    assert admitted is not None and endpoint.invocations == 1
    assert endpoint.select_observation(admitted, 2) is None
    assert run_integrated_mock_gateway(REQUEST, journal, lambda: CONTEXT, endpoint.invoke) is GatewayStatus.EXISTING
    assert endpoint.invocations == 1
    clock[0] = replace(NOW, seconds=11)
    reading = endpoint.observe(admitted, WANTED)
    assert endpoint.select_observation(admitted, 2) is reading
    assert reading is not None and journal.read_exact(ACTION).phase.name == "DISPATCH_RISK"


@pytest.mark.parametrize("clock_stamp", [
    None, MonotonicStamp("sibling-epoch", 10), replace(NOW, epoch=None),
    replace(NOW, seconds=True), replace(NOW, seconds=-1), replace(NOW, seconds=2**63),
])
def test_bad_simulator_clock_cannot_issue_an_admission(clock_stamp):
    source, clock = _endpoint()
    clock[0] = clock_stamp
    assert source.invoke(ENVELOPE) is FakeReceipt.UNKNOWN
    assert source.invocations == 0 and source.select_admission(ENVELOPE) is None


@pytest.mark.parametrize("invalid", [
    None, replace(ENVELOPE, binding=replace(BINDING, endpoint=replace(BINDING.endpoint, channel="sibling"))),
    replace(ENVELOPE, action=None), replace(ENVELOPE, action=replace(ACTION, owner=replace(
        ACTION.owner, resource=replace(ACTION.owner.resource, component_id="sibling")
    ))), replace(ENVELOPE, action=replace(ACTION, owner=replace(
        ACTION.owner, fence=replace(FENCE, owner_revision=6)
    ))), replace(ENVELOPE, marker_revision=True), replace(ENVELOPE, marker_revision=0),
])
def test_wrong_endpoint_action_or_marker_has_zero_counted_invocations(invalid):
    source, _ = _endpoint()
    assert source.invoke(invalid) is FakeReceipt.UNKNOWN
    assert source.invocations == 0 and source.select_admission(ENVELOPE) is None


def test_selection_rejects_late_replacements_unissued_sequences_and_sibling_source():
    source, clock = _endpoint()
    assert source.invoke(ENVELOPE) is FakeReceipt.ACK
    assert source.invoke(ENVELOPE) is FakeReceipt.UNKNOWN
    assert source.invocations == 1
    admitted = source.select_admission(ENVELOPE)
    assert admitted is not None
    for wrong in (
        replace(ENVELOPE, action=replace(ACTION, fingerprint="forged")),
        replace(ENVELOPE, marker_revision=True),
        replace(ENVELOPE, marker_revision=3),
        replace(ENVELOPE, binding=replace(BINDING, source_revision=8)),
    ):
        assert source.select_admission(wrong) is None

    clock[0] = replace(NOW, seconds=9)
    assert source.observe(admitted, WANTED) is None
    clock[0] = replace(NOW, seconds=11)
    assert source.observe(replace(admitted, sequence=99), WANTED) is None
    assert source.observe(replace(admitted), WANTED) is None  # structurally equal caller copy is not source-issued
    assert source.observe(admitted, None) is None
    observed = source.observe(admitted, WANTED)
    assert observed is not None
    declaration = replace(observed, observed=replace(NOW, seconds=30))
    assert source.select_observation(admitted, observed.sequence) is observed
    assert declaration is not observed and declaration != observed
    assert source.select_observation(admitted, True) is None
    assert source.select_observation(admitted, 999) is None
    assert source.select_observation(None, 2) is None
    assert source.select_observation(replace(admitted, sequence=99), 2) is None

    sibling, _ = _endpoint(stream_id="fixture-independent-B")
    assert sibling.invoke(ENVELOPE) is FakeReceipt.ACK
    sibling_admission = sibling.select_admission(ENVELOPE)
    assert sibling_admission is not None and sibling_admission.admission_id != admitted.admission_id
    assert source.select_observation(sibling_admission, 2) is None


@pytest.mark.parametrize("binding,stream", [
    (None, "valid"), (BINDING, None), (BINDING, ""), (BINDING, "a" * 65), (BINDING, "white space"),
])
def test_fixture_rejects_absent_or_oversized_stream_identity(binding, stream):
    with pytest.raises(ValueError, match="fixture must select"):
        _endpoint(binding=binding, stream_id=stream)
