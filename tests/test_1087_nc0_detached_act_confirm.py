"""One exact Act admission can record observation, not another fake operation."""

import asyncio
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest

from custom_components.daikin_cycle_ml.engine.native_backend_contract import Writers
from homeassistant.core import HomeAssistant
from tests import native_mock_prepared_async as detached
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import MockEnvelope
from tests.native_mock_journal import Phase, RestoreRequest, Result
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedActObservation, DetachedPrepared
from tests.test_1087_native_mock_gateway_act import (
    ACT,
    ACT_BACKEND,
    ACT_BINDING,
    ACT_CONTEXT,
    ACT_EMPTY,
    ACT_KEY,
    ACT_REQUEST,
    NOW,
    _act_scope,
)
from tests.test_nc0_fake_reservation import ELIGIBLE


@pytest.mark.parametrize("cut", [
    "exact-post-expiry", "copied-row", "missing", "same-sequence", "other-cause", "wrong-value",
    "external", "owner-change", "wrong-revision", "stale-backend", "unselected", "owner-during-ack", "superseded",
    "superseded-during-ack", "stale-selector", "stale-selector-during-ack",
])
async def test_exact_act_confirmation_uses_observation_not_fresh_command_authority(
    hass: HomeAssistant, tmp_path: Path, cut: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, ACT_EMPTY)
    chosen_act = [DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 0)]
    chosen_observation: list[DetachedActObservation | None] = [None]
    clock = [NOW]
    endpoint = IndependentMockEndpoint(ACT_BINDING, "detached-act-observation", lambda: clock[0])
    source = EndpointJournalSource(endpoint)
    fixture = DetachedPrepared(
        lease, ACT_EMPTY, hass.async_add_executor_job, lambda: ELIGIBLE,
        select_act=lambda: chosen_act[0], select_act_observation=lambda: chosen_observation[0], source=source,
    )
    try:
        assert (await fixture.reserve_detached_act(ACT_REQUEST))[0] is Result.PREPARED
        chosen_act[0] = replace(chosen_act[0], expected_revision=1)
        allowance = await fixture.mark_detached_act_for_final(ACT_REQUEST, _act_scope(NOW.seconds))
        assert allowance is not None
        chosen_act[0] = replace(chosen_act[0], expected_revision=2)
        assert await fixture.verify_act_final(allowance)
        envelope = MockEnvelope(ACT, ACT_BINDING, 2)
        _, witness = fixture.consume_act_for_admission(allowance, ACT_REQUEST, lambda _: endpoint.invoke(envelope))
        assert witness is not None
        event = source.select_admission(ACT, ACT_BINDING, 2)
        assert event is not None
        result, admitted = await fixture.record_detached_act_admission(witness, event)
        assert result is Result.ADMITTED and admitted is not None

        # The command grant is now expired and not reselected for reporting.
        chosen_act[0] = None
        clock[0] = replace(NOW, seconds=ACT_CONTEXT.expires_at + 1)
        endpoint_event = endpoint.select_admission(envelope)
        assert endpoint_event is not None
        observation = endpoint.observe(endpoint_event, ACT.wanted)
        assert observation is not None
        independent = source.select_readback(event, observation.sequence)
        assert independent is not None and independent.observed.seconds > admitted.expires_at
        current = DetachedActObservation(
            ACT, ACT.owner, _act_scope(clock[0].seconds), 3, replace(ACT_BACKEND, observed=clock[0]), 3, independent,
        )
        proposal = admitted
        reading = independent
        if cut == "copied-row":
            proposal = replace(admitted)
        elif cut == "missing":
            reading = None
        elif cut == "same-sequence":
            reading = replace(independent, sequence=event.sequence)
        elif cut == "other-cause":
            reading = replace(independent, admission_id="other-causal-event")
        elif cut == "wrong-value":
            reading = replace(independent, value=ACT.original)
        elif cut == "external":
            current = replace(current, backend=replace(current.backend, writers=Writers.EXTERNAL_OWNER))
        elif cut == "owner-change":
            current = replace(current, current_owner=replace(ACT.owner, fence=replace(ACT.owner.fence, generation=40)))
        elif cut == "wrong-revision":
            current = replace(current, expected_revision=4)
        elif cut == "stale-backend":
            current = replace(current, backend=replace(current.backend, observed=NOW))
        elif cut == "stale-selector":
            # A stale selector still declares the old observation at the same tick.
            assert endpoint.observe(endpoint_event, ACT.original) is not None
        elif cut == "superseded":
            clock[0] = replace(clock[0], seconds=clock[0].seconds + 1)
            newer = endpoint.observe(endpoint_event, ACT.original)
            assert newer is not None
            latest = source.select_readback(event, newer.sequence)
            assert latest is not None and latest.sequence > independent.sequence
            assert latest.observed.seconds > independent.observed.seconds and latest.value != independent.value
            current = replace(current, scope=_act_scope(clock[0].seconds), latest_reading=latest)
        chosen_observation[0] = None if cut == "unselected" else current

        # The old Ask API cannot consume the Act basis; no fallback is permitted.
        assert await fixture.confirm_detached(admitted, independent) == (Result.UNKNOWN, None)
        late = cut.endswith("-during-ack")
        if late:
            loop = asyncio.get_running_loop()
            committed = asyncio.Event()
            allow_return = Event()
            persist = detached._save_transition

            def held_reply(storage, driver, plan):
                receipt = persist(storage, driver, plan)
                loop.call_soon_threadsafe(committed.set)
                assert allow_return.wait(5)
                return receipt

            monkeypatch.setattr(detached, "_save_transition", held_reply)
            task = asyncio.create_task(fixture.confirm_detached_act(proposal, reading))
            try:
                await asyncio.wait_for(committed.wait(), 5)
                if cut == "owner-during-ack":
                    chosen_observation[0] = replace(
                        current, current_owner=replace(ACT.owner, fence=replace(ACT.owner.fence, generation=40)),
                    )
                else:
                    # Same fixture clock, owner, backend and scope; only the
                    # independently selected observation advances in sequence.
                    newer = endpoint.observe(endpoint_event, ACT.original)
                    assert newer is not None
                    latest = source.select_readback(event, newer.sequence)
                    assert latest is not None and latest.sequence > independent.sequence
                    assert latest.observed == independent.observed and latest.value != independent.value
                    if cut != "stale-selector-during-ack":
                        chosen_observation[0] = replace(current, latest_reading=latest)
            finally:
                allow_return.set()
                result, confirmed = await task
        else:
            result, confirmed = await fixture.confirm_detached_act(proposal, reading)
        exact = cut == "exact-post-expiry"
        assert result is (Result.CONFIRMED if exact else Result.UNKNOWN)
        if exact:
            assert confirmed is not None and confirmed.confirmed_at == independent.observed
            assert confirmed.confirmed_sequence == independent.sequence and confirmed.restore is None
            restore = RestoreRequest(ACT, "not-an-act", "not-a-permit", ACT.original)
            assert await fixture.prepare_detached_restore(confirmed, restore) == (Result.DENIED, None)
        else:
            assert confirmed is None
        if cut != "copied-row":
            assert await fixture.confirm_detached_act(admitted, independent) == (Result.UNKNOWN, None)
        after = fixture.snapshot()
        if late:
            assert after is None
        else:
            assert after is not None and after.act_claims == {ACT_KEY} and not after.claims
            assert after.in_flight == {ACT.owner.resource}
        assert endpoint.invocations == 1
    finally:
        await fixture.close()

    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        if not late:
            assert recovered == after
        (row,) = recovered.rows
        # Late owner/readback drift withholds the acknowledgement even if bytes
        # were committed. There is still no new permit or durable hold release.
        assert row.phase is (Phase.CONFIRMED if exact or late else Phase.ADMITTED)
        assert recovered.act_claims == {ACT_KEY} and not recovered.claims
        assert recovered.in_flight == {ACT.owner.resource}
        assert row.restore is None and endpoint.invocations == 1
    finally:
        await hass.async_add_executor_job(reopened.close)
