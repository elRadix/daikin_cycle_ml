"""Concrete independent source bridge; not yet a correlated journal driver."""

from dataclasses import replace

from tests.test_1087_native_mock_gateway_integration import ACTION, BINDING, NOW, ORIGINAL

from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, MockEnvelope


def test_endpoint_to_journal_adapter_is_read_only_and_exactly_correlated():
    clock = [NOW]
    endpoint = IndependentMockEndpoint(BINDING, "adapter-test-A", lambda: clock[0])
    source = EndpointJournalSource(endpoint)
    assert source.select_admission(ACTION, BINDING, 2) is None
    assert source.select_readback(None, 2) is None
    assert endpoint.invoke(MockEnvelope(ACTION, BINDING, 2)) is FakeReceipt.ACK
    admitted = source.select_admission(ACTION, BINDING, 2)
    assert admitted is not None and endpoint.invocations == 1
    assert source.select_readback(admitted, 2) is None
    assert source.select_admission(ACTION, replace(BINDING, source_revision=8), 2) is None
    assert source.select_admission(ACTION, BINDING, 1) is None
    event = endpoint.select_admission(MockEnvelope(ACTION, BINDING, 2))
    assert event is not None
    clock[0] = replace(NOW, seconds=11)
    assert endpoint.observe(event, ORIGINAL) is not None
    proof = source.select_readback(admitted, 2)
    assert proof is not None
    assert proof.admission_id == admitted.admission_id and proof.admitted_sequence == admitted.sequence
    assert proof.binding == BINDING and proof.value == ORIGINAL and proof.independently_observed
    for wrong in (
        replace(admitted, sequence=True), replace(admitted, marker_revision=True),
        replace(admitted, observed=replace(NOW, seconds=10.0)), replace(admitted, sequence=99),
        replace(admitted, admission_id="other"), replace(admitted, observed=replace(NOW, seconds=11)),
        replace(admitted, marker_revision=3),
    ):
        assert source.select_readback(wrong, 2) is None
    assert source.select_readback(admitted, 99) is None
    assert endpoint.invocations == 1
