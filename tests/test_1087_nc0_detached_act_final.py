"""One exact Act admission through the existing inert endpoint and byte worker."""

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant

from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, MockEnvelope
from tests.native_mock_journal import AdmittedEvent, Phase, Reservation, Result, SelectedMockScope
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_gateway_act import ACT, ACT_BINDING, ACT_CONTEXT, ACT_EMPTY, ACT_KEY, ACT_LIMITS, ACT_REQUEST, BUDGET, EVIDENCE
from tests.test_1087_native_mock_gateway_integration import NOW
from tests.test_nc0_fake_reservation import ELIGIBLE


@pytest.mark.parametrize("cut", [  # type: ignore[untyped-decorator]
    "exact", "lost-transport", "revoke", "wrong-request", "prior-event", "claimed-ack",
    "low-headroom", "selector-drift", "callback-exception", "yielded", "wrong-event",
])
async def test_exact_act_final_and_independent_admission(hass: HomeAssistant, tmp_path: Path, cut: str) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, ACT_EMPTY)
    chosen = [DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 0)]
    endpoint = IndependentMockEndpoint(ACT_BINDING, "detached-act", lambda: NOW,
                                       lose_transport_ack=cut == "lost-transport")
    source = EndpointJournalSource(endpoint)
    fixture = DetachedPrepared(lease, ACT_EMPTY, hass.async_add_executor_job, lambda: ELIGIBLE,
                               select_act=lambda: chosen[0], source=source)
    try:
        assert (await fixture.reserve_detached_act(ACT_REQUEST))[0] is Result.PREPARED
        chosen[0] = replace(chosen[0], expected_revision=1)
        allowance = await fixture.mark_detached_act_for_final(ACT_REQUEST, SelectedMockScope(ACT_BINDING, ACT_LIMITS, NOW))
        assert allowance is not None
        chosen[0] = replace(chosen[0], expected_revision=2)
        assert await fixture.verify_act_final(allowance)
        envelope = MockEnvelope(ACT, ACT_BINDING, 2)
        request = ACT_REQUEST
        if cut == "revoke":
            chosen[0] = replace(chosen[0], current=replace(ACT_CONTEXT, stopped=True))
        elif cut == "low-headroom":
            chosen[0] = replace(chosen[0], current=replace(
                ACT_CONTEXT, act_evidence=replace(EVIDENCE, budget=replace(BUDGET, available=4)),
            ))
        elif cut == "wrong-request":
            request = replace(ACT_REQUEST, action=replace(ACT, action_id="wrong-act"))
        elif cut == "prior-event":
            assert endpoint.invoke(envelope) is FakeReceipt.ACK
        def invoke(_: Reservation) -> FakeReceipt:
            if cut == "callback-exception":
                endpoint.invoke(envelope)
                raise ValueError("lost fake transport result")
            return FakeReceipt.ACK if cut == "claimed-ack" else endpoint.invoke(envelope)

        receipt, witness = fixture.consume_act_for_admission(allowance, request, invoke)
        if cut in {"exact", "lost-transport", "claimed-ack", "selector-drift", "yielded", "wrong-event"}:
            assert witness is not None
            assert receipt is (FakeReceipt.UNKNOWN if cut == "lost-transport" else FakeReceipt.ACK)
            event = source.select_admission(ACT, ACT_BINDING, 2)
            if cut == "claimed-ack":
                event = AdmittedEvent(ACT, ACT_BINDING, 2, "fabricated", 1, NOW)
            else:
                assert event is not None
            if cut == "selector-drift":
                chosen[0] = replace(chosen[0], current=replace(ACT_CONTEXT, stopped=True))
            elif cut == "yielded":
                await asyncio.sleep(0)
            elif cut == "wrong-event":
                event = replace(event, sequence=event.sequence + 1)
            assert await fixture.record_detached_act_admission(replace(witness), event) == (Result.UNKNOWN, None)
            state, row = await fixture.record_detached_act_admission(witness, event)
            if cut in {"claimed-ack", "selector-drift", "yielded", "wrong-event"}:
                assert (state, row) == (Result.UNKNOWN, None)
            else:
                assert state is Result.ADMITTED and row is not None and row.admission == event
                assert row.phase is Phase.ADMITTED and row.confirmed_at is None
            assert await fixture.record_detached_act_admission(witness, event) == (Result.UNKNOWN, None)
        else:
            assert (receipt, witness) == (None, None)
        assert fixture.consume_act_for_admission(allowance, ACT_REQUEST, lambda _: pytest.fail("repeat")) == (None, None)
        snapshot = fixture.snapshot()
        assert snapshot is not None and snapshot.act_claims == {ACT_KEY} and not snapshot.claims
        assert endpoint.invocations == int(cut in {
            "exact", "lost-transport", "prior-event", "selector-drift", "callback-exception", "yielded", "wrong-event",
        })
        assert snapshot.rows[0].phase is (Phase.ADMITTED if cut in {"exact", "lost-transport"} else Phase.DISPATCH_RISK)
    finally:
        await fixture.close()
