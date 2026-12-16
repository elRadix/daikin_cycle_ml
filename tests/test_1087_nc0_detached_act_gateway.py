"""One type-separated Act handoff through genuine offline HA executor I/O."""

from dataclasses import replace
from pathlib import Path

import pytest

from homeassistant.core import HomeAssistant
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, _mock_scope
from tests.native_mock_gateway_async import run_detached_mock_act, run_detached_mock_gateway
from tests.native_mock_journal import Phase
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_gateway_act import (
    ACT,
    ACT_BINDING,
    ACT_CONTEXT,
    ACT_EMPTY,
    ACT_KEY,
    ACT_REQUEST,
    BUDGET,
    EVIDENCE,
    NOW,
    READINESS,
)
from tests.test_1087_native_mock_gateway_integration import CONTEXT, REQUEST
from tests.test_nc0_fake_reservation import ELIGIBLE


@pytest.mark.parametrize("cut", [
    "exact", "lost-transport", "unready", "stale-backtest", "low-headroom", "unavailable-selection", "late-headroom",
    "late-clock", "ask-is-not-act",
])
async def test_detached_act_gateway_only_uses_exact_independently_ready_grant(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, ACT_EMPTY)
    endpoint = IndependentMockEndpoint(ACT_BINDING, "detached-act-wrapper", lambda: NOW,
                                       lose_transport_ack=cut == "lost-transport")
    source = EndpointJournalSource(endpoint)

    current = ACT_CONTEXT
    if cut == "unready":
        current = replace(current, act_evidence=replace(EVIDENCE, readiness=replace(READINESS, ready=False)))
    elif cut == "stale-backtest":
        stale = replace(READINESS.backtest_observed, seconds=NOW.seconds - READINESS.max_age_s - 1)
        current = replace(current, act_evidence=replace(EVIDENCE, readiness=replace(READINESS, backtest_observed=stale)))
    elif cut == "low-headroom":
        current = replace(current, act_evidence=replace(EVIDENCE, budget=replace(BUDGET, available=4)))

    def independently_selected():
        durable = fixture.snapshot()
        assert durable is not None
        if cut == "unavailable-selection":
            return None
        return DetachedActSelection(ACT_REQUEST, current, durable.revision)

    fixture = DetachedPrepared(lease, ACT_EMPTY, hass.async_add_executor_job, lambda: ELIGIBLE,
                               source=source, select_act=independently_selected)

    def select_wrapper():
        state = fixture.snapshot()
        assert state is not None
        if cut == "late-headroom" and state.revision == 2:
            return replace(current, act_evidence=replace(EVIDENCE, budget=replace(BUDGET, available=4)))
        if cut == "late-clock" and state.revision == 2:
            return replace(current, now=replace(current.now, seconds=current.now.seconds + 1))
        return current

    try:
        # The existing default Ask wrapper never sends an Act proposal.
        assert await run_detached_mock_gateway(
            ACT_REQUEST, fixture, _mock_scope(ACT_CONTEXT), lambda: ACT_CONTEXT, source,
        ) is GatewayStatus.DENIED
        if cut == "ask-is-not-act":
            result = await run_detached_mock_act(REQUEST, fixture, lambda: CONTEXT, source)
        else:
            result = await run_detached_mock_act(ACT_REQUEST, fixture, select_wrapper, source)
        admitted = cut in {"exact", "lost-transport"}
        late = cut in {"late-headroom", "late-clock"}
        expected = (
            GatewayStatus.MOCK_ADMISSION_RECORDED if admitted else
            GatewayStatus.HANDOFF_OUTCOME_UNKNOWN if late else GatewayStatus.DENIED
        )
        assert result is expected and endpoint.invocations == int(admitted)
        live = fixture.snapshot()
        assert live is not None
        if admitted or late:
            assert live.act_claims == {ACT_KEY} and not live.claims and live.in_flight == {ACT.owner.resource}
            assert await run_detached_mock_act(ACT_REQUEST, fixture, lambda: ACT_CONTEXT, source) is GatewayStatus.EXISTING
            assert endpoint.invocations == int(admitted)
        else:
            assert live == ACT_EMPTY
    finally:
        await fixture.close()

    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered == live
        if admitted or late:
            (row,) = recovered.rows
            assert row.phase is (Phase.ADMITTED if admitted else Phase.DISPATCH_RISK)
            assert row.confirmed_at is None and row.restore is None
            if admitted:
                assert row.admission is not None and row.admission == source.select_admission(ACT, ACT_BINDING, 2)
            else:
                assert row.admission is None
        else:
            assert not recovered.rows and not recovered.in_flight
    finally:
        await hass.async_add_executor_job(reopened.close)
