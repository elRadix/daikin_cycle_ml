"""Pure C/P contracts exercised by the sole inert endpoint and authoritative journal."""
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_backend_contract import Writers
from tests.native_mock_gateway import GatewayStatus, run_integrated_mock_gateway
from tests.native_mock_gateway_contracts import MockContractProjection
from tests.native_mock_journal import FakeReservationStore, Fault, Phase
from tests.test_1087_native_mock_gateway_correlated import _scenario
from tests.test_1087_native_mock_gateway_integration import (
    ACTION,
    BACKEND,
    CONTEXT,
    REQUEST,
)


def _invoke(journal, source, contracts, contexts=None, **fault):
    supply = iter([CONTEXT] * 4 if contexts is None else contexts)
    return run_integrated_mock_gateway(
        REQUEST, journal, lambda: next(supply), lambda *_: pytest.fail("separate callback bypass"),
        correlation=source, contracts=contracts, **fault,
    )


def test_composed_exact_marker_and_new_ack_invoke_once_but_readback_does_not_replay():
    _, source, authority, journal = _scenario(lost_transport=True)
    contracts = MockContractProjection("fixture-A", "fixture-A")
    assert _invoke(journal, source, contracts) is GatewayStatus.MOCK_ADMISSION_RECORDED
    assert source.endpoint.invocations == 1
    row = journal.read_exact(ACTION)
    assert row is not None and row.phase is Phase.ADMITTED
    restarted = FakeReservationStore(journal.snapshot, authority=authority, source=source)
    assert restarted.read_exact(ACTION) == row
    assert _invoke(restarted, source, contracts) is GatewayStatus.EXISTING
    assert source.endpoint.invocations == 1


def test_composed_mismatched_store_lineage_stops_before_marker():
    _, source, _, journal = _scenario()
    assert _invoke(journal, source, MockContractProjection("fixture-A", "fixture-B")) is GatewayStatus.DENIED
    assert source.endpoint.invocations == 0
    assert journal.read_exact(ACTION).phase is Phase.PREPARED


class _WrongLockedMarker(MockContractProjection):
    def snapshot(self, state, row, binding):
        sample = super().snapshot(state, row, binding)
        # Exact pre/post-commit projections first; substitute only under final lock.
        calls = getattr(self, "_calls", 0) + 1
        object.__setattr__(self, "_calls", calls)
        if calls == 3:
            return replace(sample, marker=replace(sample.marker, revision=sample.marker.revision + 1))
        return sample


def test_composed_wrong_locked_marker_holds_claim_without_call():
    _, source, _, journal = _scenario()
    contracts = _WrongLockedMarker("fixture-A", "fixture-A")
    assert _invoke(journal, source, contracts) is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    assert source.endpoint.invocations == 0
    assert journal.read_exact(ACTION).phase is Phase.DISPATCH_RISK
    assert journal.snapshot.claims == {ACTION.nonce}


def test_composed_lost_marker_ack_and_reopened_row_never_invokes():
    _, source, authority, journal = _scenario()
    contracts = MockContractProjection("fixture-A", "fixture-A")
    assert _invoke(journal, source, contracts, mark_fault=Fault.LOSE_ACK) is GatewayStatus.MARKER_UNKNOWN
    row = journal.read_exact(ACTION)
    assert row is not None and row.phase is Phase.DISPATCH_RISK
    restarted = FakeReservationStore(journal.snapshot, authority=authority, source=source)
    assert restarted.read_exact(ACTION) == row
    assert _invoke(restarted, source, contracts) is GatewayStatus.EXISTING
    assert source.endpoint.invocations == 0 and restarted.snapshot.claims == {ACTION.nonce}


def test_composed_refuses_stale_or_same_value_changed_write_ownership():
    _, source, _, journal = _scenario()
    takeover = replace(CONTEXT, backend=replace(BACKEND, writers=Writers.EXTERNAL_OWNER))
    assert _invoke(journal, source, MockContractProjection("fixture-A", "fixture-A"),
                   [CONTEXT, CONTEXT, CONTEXT, takeover]) is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    assert source.endpoint.invocations == 0 and journal.read_exact(ACTION).phase is Phase.DISPATCH_RISK


def test_composed_refuses_stale_owner_generation_after_marker():
    _, source, _, journal = _scenario()
    new_generation = replace(ACTION.owner.fence, generation=ACTION.owner.fence.generation + 1)
    takeover = replace(CONTEXT, action=replace(ACTION, owner=replace(ACTION.owner, fence=new_generation)))
    assert _invoke(journal, source, MockContractProjection("fixture-A", "fixture-A"),
                   [CONTEXT, CONTEXT, CONTEXT, takeover]) is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    assert source.endpoint.invocations == 0 and journal.read_exact(ACTION).phase is Phase.DISPATCH_RISK
