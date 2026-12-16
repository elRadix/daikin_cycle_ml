"""One restore-specific offline callback and exact admission, without release."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

import pytest
from homeassistant.core import HomeAssistant

from custom_components.daikin_cycle_ml.engine.native_backend_contract import Writers
from tests.native_mock_detached_restore import DetachedRestoreSelection
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, MockEnvelope
from tests.native_mock_journal import AdmittedEvent, Reservation, RestorePhase, Result
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared, RestoreAdmissionWitness, RestoreFinalAllowance
from tests.test_1087_nc0_detached_restore_mark import _renew
from tests.test_1087_nc0_detached_restore_prepared import ENVELOPE, REQUEST, Live, opened
from tests.test_1087_native_mock_journal import BINDING
from tests.test_nc0_fake_reservation import ACTION

_T = TypeVar("_T")


def _final_sample(
    live: Live, endpoint: IndependentMockEndpoint, source: EndpointJournalSource, marked: Reservation,
) -> DetachedRestoreSelection:
    prior = live.restore
    assert prior is not None and prior.reserve is not None and marked.admission is not None
    live.at(14)
    original_event = endpoint.select_admission(ENVELOPE)
    assert original_event is not None
    reading = endpoint.observe(original_event, ACTION.wanted)
    assert reading is not None
    held = source.select_readback(marked.admission, reading.sequence)
    assert held is not None
    budget_revision = prior.budget_revision + 1
    reserve = replace(prior.reserve, observed=live.scope.now, budget_revision=budget_revision)
    return replace(prior, scope=live.scope, held=held, reserve=reserve, budget_revision=budget_revision,
                   backend=replace(prior.backend, observed=live.scope.now), current_revision=6)


async def _verified(
    fixture: DetachedPrepared, live: Live, endpoint: IndependentMockEndpoint,
    source: EndpointJournalSource, confirmed: Reservation,
) -> RestoreFinalAllowance:
    status, prepared = await fixture.prepare_detached_restore(confirmed, REQUEST)
    assert status is Result.RESTORE_PREPARED and prepared is not None
    live.restore = _renew(live, endpoint, source, prepared)
    allowance = await fixture.mark_restore_for_final(prepared)
    assert allowance is not None
    assert not await fixture.verify_final(allowance)  # Original permit namespace stays separate.
    assert await fixture.verify_restore_final(allowance)
    live.restore = _final_sample(live, endpoint, source, allowance.row)
    return allowance


def _spend(
    fixture: DetachedPrepared, allowance: RestoreFinalAllowance, endpoint: IndependentMockEndpoint,
    source: EndpointJournalSource,
) -> tuple[RestoreAdmissionWitness, AdmittedEvent]:
    saved = allowance.row.restore
    assert saved is not None and saved.mark_revision is not None

    def invoke(held, action):
        assert held is allowance.row and action == saved.action
        assert action.nonce == REQUEST.nonce and action.nonce != ACTION.nonce
        assert action.wanted == ACTION.original and action.original == ACTION.wanted
        return endpoint.invoke(MockEnvelope(action, BINDING, saved.mark_revision))

    receipt, witness = fixture.consume_restore_for_admission(allowance, REQUEST, invoke)
    assert receipt is FakeReceipt.ACK and witness is not None and endpoint.invocations == 2
    event = source.select_admission(saved.action, BINDING, saved.mark_revision)
    assert event is not None
    return witness, event


async def test_exact_restore_event_records_once_and_keeps_hold_and_claims(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        allowance = await _verified(fixture, live, endpoint, source, confirmed)
        assert fixture.consume_for_admission(allowance, ACTION, lambda _: pytest.fail("original route")) == (None, None)
        witness, event = _spend(fixture, allowance, endpoint, source)
        assert await fixture.record_detached_restore_admission(replace(witness), event) == (Result.UNKNOWN, None)
        status, admitted = await fixture.record_detached_restore_admission(witness, event)
        assert status is Result.RESTORE_ADMITTED and admitted is not None and admitted.restore is not None
        assert admitted.restore.phase is RestorePhase.ADMITTED and admitted.restore.event == event
        assert admitted.restore.released_reading is None and admitted.confirmed_at == confirmed.confirmed_at
        assert await fixture.record_detached_restore_admission(witness, event) == (Result.UNKNOWN, None)
        assert fixture.consume_restore_for_admission(allowance, REQUEST, lambda *_: pytest.fail("replay")) == (None, None)
        after = fixture.snapshot()
        assert after is not None and after.revision == 7 and after.in_flight == {ACTION.owner.resource}
        assert after.claims == {ACTION.nonce, REQUEST.nonce}
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    reread = DetachedPrepared(lease, recovered, hass.async_add_executor_job, lambda: live.gate, lambda: live.scope,
                              source=source, select_restore=live.select_restore)
    try:
        assert recovered == after and recovered.rows == (admitted,)
        assert not await reread.verify_restore_final(allowance)
        assert await reread.record_detached_restore_admission(witness, event) == (Result.UNKNOWN, None)
        assert endpoint.invocations == 2
    finally:
        await reread.close()


@pytest.mark.parametrize("cut", ["plain-mark", "plain-yield", "external", "stale-held", "no-new-reserve", "wrong-restore", "stop"])
async def test_invalid_or_expired_restore_allowance_never_invokes(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        if cut == "plain-mark":
            status, prepared = await fixture.prepare_detached_restore(confirmed, REQUEST)
            assert status is Result.RESTORE_PREPARED and prepared is not None
            live.restore = _renew(live, endpoint, source, prepared)
            assert (await fixture.mark_detached_restore(prepared))[0] is Result.RESTORE_RISK
            assert await fixture.mark_restore_for_final(prepared) is None
            assert endpoint.invocations == 1
            return
        allowance = await _verified(fixture, live, endpoint, source, confirmed)
        current = live.restore
        assert current is not None and current.reserve is not None
        marked_selection = allowance._selection
        assert marked_selection.reserve is not None
        request = REQUEST
        if cut == "plain-yield":
            await asyncio.sleep(0)
        elif cut == "external":
            assert current.held is not None and current.held.value == ACTION.wanted
            live.restore = replace(current, backend=replace(current.backend, writers=Writers.EXTERNAL_OWNER))
        elif cut == "stale-held":
            live.restore = replace(current, held=marked_selection.held)
        elif cut == "no-new-reserve":
            live.restore = replace(current, reserve=replace(current.reserve, observed=marked_selection.reserve.observed))
        elif cut == "wrong-restore":
            request = replace(REQUEST, nonce=ACTION.nonce)
        else:
            fixture.fence()
        assert fixture.consume_restore_for_admission(allowance, request, lambda *_: pytest.fail("unwanted")) == (None, None)
        live.restore = current
        assert fixture.consume_restore_for_admission(allowance, REQUEST, lambda *_: pytest.fail("replay")) == (None, None)
        assert endpoint.invocations == 1


@pytest.mark.parametrize("bad", ["transport-only", "original-event", "faulting", "already-exists"])
async def test_restore_cannot_adopt_original_or_preexisting_event(
    hass: HomeAssistant, tmp_path: Path, bad: str,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        allowance = await _verified(fixture, live, endpoint, source, confirmed)
        if bad == "transport-only":
            receipt, witness = fixture.consume_restore_for_admission(allowance, REQUEST, lambda *_: FakeReceipt.ACK)
            assert receipt is FakeReceipt.ACK and witness is not None
            assert await fixture.record_detached_restore_admission(witness, None) == (Result.UNKNOWN, None)
            assert endpoint.invocations == 1
        elif bad == "faulting":
            def failed(*_):
                raise ValueError("fixture failure before selected event")
            assert fixture.consume_restore_for_admission(allowance, REQUEST, failed) == (None, None)
            assert fixture.consume_restore_for_admission(allowance, REQUEST, lambda *_: pytest.fail("retry")) == (None, None)
        elif bad == "already-exists":
            saved = allowance.row.restore
            assert saved is not None and saved.mark_revision is not None
            assert endpoint.invoke(MockEnvelope(saved.action, BINDING, saved.mark_revision)) is FakeReceipt.ACK
            assert fixture.consume_restore_for_admission(allowance, REQUEST, lambda *_: pytest.fail("extra count")) == (None, None)
            assert endpoint.invocations == 2
        else:
            witness, _ = _spend(fixture, allowance, endpoint, source)
            original = source.select_admission(ACTION, BINDING, 2)
            assert await fixture.record_detached_restore_admission(witness, original) == (Result.UNKNOWN, None)
        state = fixture.snapshot()
        assert state is not None and state.revision == 6 and state.in_flight == {ACTION.owner.resource}


@pytest.mark.parametrize("gap", ["ack-lost", "takeover", "cancel"])
async def test_possible_durable_restore_admission_without_live_ack_never_releases(
    hass: HomeAssistant, tmp_path: Path, gap: str,
) -> None:
    calls = 0
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal calls
        calls += 1
        if calls != 9:
            return await hass.async_add_executor_job(work)

        def after_real_bytes() -> _T:
            result = work()
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                pytest.fail("fixture expected to release")
            return result

        result = await hass.async_add_executor_job(after_real_bytes)
        if gap == "ack-lost":
            raise ValueError("lost restore admission result")
        return result

    async with opened(hass, tmp_path, executor) as (fixture, live, endpoint, source, confirmed):
        async def run():
            allowance = await _verified(fixture, live, endpoint, source, confirmed)
            witness, event = _spend(fixture, allowance, endpoint, source)
            return await fixture.record_detached_restore_admission(witness, event)

        task = asyncio.create_task(run())
        try:
            await asyncio.wait_for(entered.wait(), 5)
            if gap == "takeover":
                assert live.restore is not None
                live.restore = replace(live.restore, backend=replace(live.restore.backend, writers=Writers.EXTERNAL_OWNER))
            elif gap == "cancel":
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert fixture.busy
        finally:
            release.set()
        if gap != "cancel":
            assert await task == (Result.UNKNOWN, None)
        assert fixture.snapshot() is None and endpoint.invocations == 2
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 7 and recovered.in_flight == {ACTION.owner.resource}
        restored = recovered.rows[0].restore
        assert restored is not None and restored.phase is RestorePhase.ADMITTED and restored.released_reading is None
    finally:
        await hass.async_add_executor_job(lease.close)

async def test_stale_selected_held_reading_cannot_reach_detached_final(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        allowance = await _verified(fixture, live, endpoint, source, confirmed)
        selection = live.restore
        assert selection is not None and selection.held is not None and confirmed.admission is not None
        live.at(15)
        event = endpoint.select_admission(ENVELOPE)
        assert event is not None and endpoint.observe(event, ACTION.original) is not None
        latest = source.select_latest_readback(confirmed.admission)
        assert latest is not None and latest.value == ACTION.original and latest.sequence > selection.held.sequence
        live.restore = replace(selection, scope=live.scope)

        def invoke(*_):
            pytest.fail("stale held observation must not invoke")

        for _ in range(2):
            assert fixture.consume_restore_for_admission(allowance, REQUEST, invoke) == (None, None)
        current = fixture.snapshot()
        assert current is not None and current.rows == (allowance.row,)
        assert current.in_flight == {ACTION.owner.resource}
        assert current.claims == {ACTION.nonce, REQUEST.nonce} and endpoint.invocations == 1
