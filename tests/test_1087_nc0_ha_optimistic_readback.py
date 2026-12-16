"""One offline HA Ask stop at the difference between state echo and measured readback."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import HomeAssistant

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    Readback,
    ReadbackOrigin,
    ReadbackVerdict,
    assess_mock_readback,
)
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, GatewayStatus, MockEnvelope, MockSelectedContext
from tests.native_mock_gateway_async import run_detached_mock_gateway
from tests.native_mock_journal import CorrelatedMockReadback, FixtureEligibility, Phase, Result, SelectedMockScope
from tests.native_mock_journal_file import SnapshotFile, _unpack_record
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_gateway_integration import ACTION, BINDING, CONTEXT, EMPTY, NOW, REQUEST


@pytest.mark.parametrize("submit_optimistic", [False, True], ids=["preflight", "direct"])
async def test_real_ha_optimistic_echo_is_not_independent_settlement(
    hass: HomeAssistant, tmp_path: Path, submit_optimistic: bool,
) -> None:
    receipts: list[FakeReceipt] = []
    calls: list[object] = []
    clock = [NOW]

    class CountedEndpoint(IndependentMockEndpoint):
        def invoke(self, envelope: MockEnvelope) -> FakeReceipt:
            receipt = super().invoke(envelope)
            receipts.append(receipt)
            return receipt

    endpoint = CountedEndpoint(BINDING, "offline-ha-optimism", lambda: clock[0], lose_transport_ack=True)
    source = EndpointJournalSource(endpoint)
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, EMPTY)

    def scope() -> SelectedMockScope:
        return SelectedMockScope(BINDING, CONTEXT.backend.limits, clock[0])

    def gate() -> FixtureEligibility:
        state = driver.snapshot()
        assert state is not None
        return FixtureEligibility(ACTION, ACTION.owner, state.revision, int(clock[0].seconds), CONTEXT.expires_at)

    def select_current() -> MockSelectedContext:
        return replace(CONTEXT, now=clock[0])

    driver = DetachedPrepared(lease, EMPTY, hass.async_add_executor_job, gate, scope, source=source)
    unlisten = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)

    async def submit() -> GatewayStatus:
        return await run_detached_mock_gateway(REQUEST, driver, scope(), select_current, source, collect_admission=True)

    try:
        assert await submit() is GatewayStatus.MOCK_ADMISSION_RECORDED
        before = driver.snapshot()
        assert before is not None
        row, = before.rows
        assert row.phase is Phase.ADMITTED and row.admission is not None and row.marker_revision is not None
        event = endpoint.select_admission(MockEnvelope(ACTION, BINDING, row.marker_revision))
        admitted = source.select_admission(ACTION, BINDING, row.marker_revision)
        assert event is not None and admitted == row.admission
        assert endpoint.invocations == 1 and receipts == [FakeReceipt.UNKNOWN]
        assert source.select_latest_readback(row.admission) is None

        # An optimistic write to HA's reported target is not an endpoint
        # measurement. It goes to the offline state machine, not a service.
        clock[0] = replace(NOW, seconds=NOW.seconds + 1)
        entity_id = "number.nc0_test_optimistic_target"
        hass.states.async_set(entity_id, str(ACTION.wanted.magnitude))
        optimistic = hass.states.get(entity_id)
        assert optimistic is not None
        value = replace(ACTION.wanted, magnitude=int(optimistic.state))
        assert value == ACTION.wanted
        echo = Readback(BINDING, ACTION.action_id, clock[0], value, ReadbackOrigin.OPTIMISTIC, event.sequence + 1)

        def classify(reading: Readback) -> ReadbackVerdict:
            return assess_mock_readback(
                BINDING, CONTEXT.backend, ACTION.wanted, ACTION.action_id, event.observed, event.sequence,
                reading, now=clock[0], max_age_s=CONTEXT.backend_max_age_s,
            )

        # Test-owned preflight; this does not assert runtime wiring. Holding
        # the remaining evidence constant isolates the provenance veto.
        assert classify(replace(echo, origin=ReadbackOrigin.MOCK_INDEPENDENT)) is ReadbackVerdict.MOCK_CORROBORATED
        assert classify(echo) is ReadbackVerdict.UNKNOWN
        if submit_optimistic:
            candidate = CorrelatedMockReadback(
                ACTION, BINDING, event.admission_id, event.sequence, echo.sequence,
                echo.observed, echo.value, independently_observed=False,
            )
            assert await driver.confirm_detached(row, candidate) == (Result.UNKNOWN, None)
        assert driver.snapshot() is before
        _, persisted = _unpack_record(await hass.async_add_executor_job(lease.path.read_bytes))
        assert persisted == before
        assert before.in_flight == {ACTION.owner.resource} and before.claims == {ACTION.nonce}
        assert await submit() is GatewayStatus.EXISTING and endpoint.invocations == 1

        # It is a later authentic source event, not HA state renamed as one.
        clock[0] = replace(NOW, seconds=NOW.seconds + 2)
        observed = endpoint.observe(event, ACTION.wanted)
        assert observed is not None and observed.observed.seconds > echo.observed.seconds
        assert observed.sequence > event.sequence
        exact = source.select_latest_readback(row.admission)
        assert exact is not None and exact.observed == observed.observed and exact.sequence == observed.sequence
        assert classify(Readback(
            BINDING, ACTION.action_id, observed.observed, observed.value, observed.origin, observed.sequence,
        )) is ReadbackVerdict.MOCK_CORROBORATED

        outcome, confirmed = await driver.confirm_detached(row, exact)
        after = driver.snapshot()
        assert after is not None
        if submit_optimistic:
            # One-shot settlement was consumed, not silently revived by a
            # later sample. This path remains unresolved and retains its hold.
            assert (outcome, confirmed) == (Result.UNKNOWN, None) and after is before
        else:
            assert outcome is Result.CONFIRMED and confirmed is not None
            assert confirmed.phase is Phase.CONFIRMED and confirmed.admission == row.admission
            assert confirmed.confirmed_at == exact.observed and after.revision == before.revision + 1
            assert after.rows == (confirmed,)
        assert await driver.confirm_detached(row, exact) == (Result.UNKNOWN, None)
        assert await submit() is GatewayStatus.EXISTING and endpoint.invocations == 1
        _, persisted = _unpack_record(await hass.async_add_executor_job(lease.path.read_bytes))
        assert persisted == after and after.in_flight == before.in_flight and after.claims == before.claims
        await hass.async_block_till_done()
        assert not calls and receipts == [FakeReceipt.UNKNOWN]
    finally:
        unlisten()
        await driver.close()
