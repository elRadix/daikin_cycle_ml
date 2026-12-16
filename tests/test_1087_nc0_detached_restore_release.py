"""One causal offline restore readback may release the exact hold, not command anything."""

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
from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import CommitDisposition
from tests import native_mock_prepared_async as detached
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import MockEnvelope
from tests.native_mock_journal import (
    CorrelatedMockReadback, FakeReservationStore, FixtureAuthority, Reservation, RestorePhase, Result,
)
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_nc0_detached_restore_final import _spend, _verified
from tests.test_1087_nc0_detached_restore_prepared import REQUEST, Live, opened
from tests.test_1087_native_mock_journal import BINDING
from tests.test_nc0_fake_reservation import ACTION, ELIGIBLE

_T = TypeVar("_T")


async def _admitted(
    fixture: DetachedPrepared, live: Live, endpoint: IndependentMockEndpoint,
    source: EndpointJournalSource, confirmed: Reservation,
) -> Reservation:
    allowance = await _verified(fixture, live, endpoint, source, confirmed)
    witness, event = _spend(fixture, allowance, endpoint, source)
    status, admitted = await fixture.record_detached_restore_admission(witness, event)
    assert status is Result.RESTORE_ADMITTED and admitted is not None
    return admitted


def _readback(
    live: Live, endpoint: IndependentMockEndpoint, source: EndpointJournalSource, admitted: Reservation,
) -> CorrelatedMockReadback:
    saved, selected = admitted.restore, live.restore
    assert saved is not None and saved.event is not None and saved.mark_revision is not None
    assert selected is not None and selected.reserve is not None
    live.at(15)
    event = endpoint.select_admission(MockEnvelope(saved.action, BINDING, saved.mark_revision))
    assert event is not None
    observation = endpoint.observe(event, ACTION.original)
    assert observation is not None
    reading = source.select_readback(saved.event, observation.sequence)
    assert reading is not None
    budget_revision = selected.budget_revision + 1
    reserve = replace(selected.reserve, observed=live.scope.now, budget_revision=budget_revision)
    live.restore = replace(
        selected, scope=live.scope, held=reading, reserve=reserve, budget_revision=budget_revision,
        backend=replace(selected.backend, observed=live.scope.now), current_revision=7,
    )
    return reading


def _publish_contrary_restore_observation(live, endpoint, source, admitted, old):
    saved = admitted.restore
    assert saved is not None and saved.event is not None and saved.mark_revision is not None
    event = endpoint.select_admission(MockEnvelope(saved.action, BINDING, saved.mark_revision))
    assert event is not None
    live.at(16)
    assert endpoint.observe(event, ACTION.wanted) is not None
    latest = source.select_latest_readback(saved.event)
    assert latest is not None and latest.sequence > old.sequence and latest.value == ACTION.wanted


async def test_exact_restore_issued_later_readback_releases_only_hold_retaining_both_claims(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        admitted = await _admitted(fixture, live, endpoint, source, confirmed)
        prior = fixture.snapshot()
        assert prior is not None and prior.in_flight == {ACTION.owner.resource}
        await asyncio.sleep(0)  # Settlement evidence can arrive in a later loop turn.
        reading = _readback(live, endpoint, source, admitted)
        assert live.restore is not None and live.restore.scope is not None
        assert await fixture.settle_detached_restore(replace(admitted), reading) == (Result.UNKNOWN, None)
        shadow = FakeReservationStore(prior, authority=FixtureAuthority(scopes=(live.restore.scope,)), source=source)
        status, released = await fixture.settle_detached_restore(admitted, reading)
        assert status is Result.RELEASED and released is not None and released.restore is not None
        assert shadow.settle_restore(ACTION, 7, live.restore.scope, reading) == (status, released)
        assert released.restore.phase is RestorePhase.RELEASED and released.restore.released_reading == reading
        assert reading.value == ACTION.original and released.restore.event == admitted.restore.event
        assert released.confirmed_at == confirmed.confirmed_at and endpoint.invocations == 2
        after = fixture.snapshot()
        assert after == shadow.snapshot and after is not None and after.revision == 8
        assert after.in_flight == frozenset() and after.claims == {ACTION.nonce, REQUEST.nonce}
        assert await fixture.settle_detached_restore(admitted, reading) == (Result.UNKNOWN, None)
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered == after and recovered.rows == (released,)
    finally:
        await hass.async_add_executor_job(lease.close)


@pytest.mark.parametrize("cut", [
    "missing", "same-value-sibling", "other-event", "same-sequence", "same-time", "wrong-value", "superseded", "stale-source-selector",
    "external", "wrong-permit", "missing-earmark", "owner-revision", "expiry",
])
async def test_missing_stale_or_external_readback_preserves_the_existing_hold(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        admitted = await _admitted(fixture, live, endpoint, source, confirmed)
        assert admitted.restore is not None and admitted.restore.event is not None
        genuine = _readback(live, endpoint, source, admitted)
        selection = live.restore
        assert selection is not None and selection.scope is not None and selection.permit is not None
        reading: CorrelatedMockReadback | None = genuine
        if cut == "missing":
            reading = None
        elif cut == "same-value-sibling":
            alias = replace(BINDING, endpoint=replace(BINDING.endpoint, channel="sibling"))
            reading = replace(genuine, binding=alias)
        elif cut == "other-event":
            assert admitted.admission is not None
            reading = replace(genuine, admission_id=admitted.admission.admission_id)
        elif cut == "same-sequence":
            reading = replace(genuine, sequence=admitted.restore.event.sequence)
        elif cut == "same-time":
            reading = replace(genuine, observed=admitted.restore.event.observed)
        elif cut == "wrong-value":
            reading = replace(genuine, value=ACTION.wanted)
        elif cut == "superseded":
            assert admitted.restore.mark_revision is not None
            event = endpoint.select_admission(MockEnvelope(admitted.restore.action, BINDING, admitted.restore.mark_revision))
            assert event is not None
            live.at(16)
            newer = endpoint.observe(event, ACTION.original)
            assert newer is not None
            latest = source.select_readback(admitted.restore.event, newer.sequence)
            assert latest is not None and latest.sequence > genuine.sequence and latest.observed.seconds > genuine.observed.seconds
            live.restore = replace(selection, scope=live.scope, held=latest)
        elif cut == "stale-source-selector":
            _publish_contrary_restore_observation(live, endpoint, source, admitted, genuine)
            live.restore = replace(selection, scope=live.scope)
        elif cut == "external":
            assert genuine.value == ACTION.original
            live.restore = replace(selection, backend=replace(selection.backend, writers=Writers.EXTERNAL_OWNER))
        elif cut == "wrong-permit":
            live.restore = replace(selection, permit=replace(selection.permit, permit_id="unselected"))
        elif cut == "missing-earmark":
            live.restore = replace(selection, reserve=None)
        elif cut == "owner-revision":
            new_fence = replace(ACTION.owner.fence, generation=ACTION.owner.fence.generation + 1)
            live.restore = replace(selection, current_owner=replace(ACTION.owner, fence=new_fence))
        else:
            live.restore = replace(selection, scope=replace(
                selection.scope, now=replace(selection.scope.now, seconds=selection.permit.expires_at),
            ))
        assert await fixture.settle_detached_restore(admitted, reading) == (Result.UNKNOWN, None)
        assert await fixture.settle_detached_restore(admitted, genuine) == (Result.UNKNOWN, None)
        current = fixture.snapshot()
        assert current is not None and current.revision == 7 and current.rows == (admitted,)
        assert current.in_flight == {ACTION.owner.resource} and current.claims == {ACTION.nonce, REQUEST.nonce}
        assert endpoint.invocations == 2


async def test_known_failed_before_release_keeps_admitted_hold(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        admitted = await _admitted(fixture, live, endpoint, source, confirmed)
        reading = _readback(live, endpoint, source, admitted)
        attempts = []

        def refused(_lease, _driver, plan):
            attempts.append(plan.row.restore.phase)
            return detached.ByteReplaceResult(CommitDisposition.BEFORE_COMMIT_FAILURE, True)

        monkeypatch.setattr(detached, "_save_transition", refused)
        assert await fixture.settle_detached_restore(admitted, reading) == (Result.UNKNOWN, None)
        assert await fixture.settle_detached_restore(admitted, reading) == (Result.UNKNOWN, None)
        assert attempts == [RestorePhase.RELEASED] and endpoint.invocations == 2
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 7 and recovered.rows == (admitted,)
        assert recovered.in_flight == {ACTION.owner.resource}
    finally:
        await hass.async_add_executor_job(lease.close)


@pytest.mark.parametrize("gap", ["ack-lost", "takeover", "cancel", "stale-source-selector"])
async def test_late_unknown_may_leave_terminal_bytes_but_reopen_cannot_authorize_new_work(
    hass: HomeAssistant, tmp_path: Path, gap: str,
) -> None:
    calls = 0
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal calls
        calls += 1
        if calls != 10:
            return await hass.async_add_executor_job(work)

        def after_real_bytes() -> _T:
            result = work()
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                pytest.fail("fixture expected to release")
            return result

        result = await hass.async_add_executor_job(after_real_bytes)
        if gap == "ack-lost":
            raise ValueError("lost restore release result")
        return result

    async with opened(hass, tmp_path, executor) as (fixture, live, endpoint, source, confirmed):
        admitted = await _admitted(fixture, live, endpoint, source, confirmed)
        reading = _readback(live, endpoint, source, admitted)
        original_selection = live.restore
        task = asyncio.create_task(fixture.settle_detached_restore(admitted, reading))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            if gap == "takeover":
                assert live.restore is not None
                live.restore = replace(live.restore, backend=replace(live.restore.backend, writers=Writers.EXTERNAL_OWNER))
            elif gap == "stale-source-selector":
                _publish_contrary_restore_observation(live, endpoint, source, admitted, reading)
                assert live.restore == original_selection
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
    fresh = replace(ACTION, action_id="new-action", nonce="new-ask-claim")
    gate = replace(ELIGIBLE, selected_action=fresh, expected_revision=8, now=15, expires_at=18)
    reread = DetachedPrepared(lease, recovered, hass.async_add_executor_job, lambda: gate, lambda: live.scope,
                              source=source, select_restore=lambda: original_selection)
    try:
        released = recovered.rows[0]
        assert recovered.revision == 8 and recovered.in_flight == frozenset()
        assert released.restore is not None and released.restore.phase is RestorePhase.RELEASED
        assert released.restore.released_reading == reading and recovered.claims == {ACTION.nonce, REQUEST.nonce}
        # Even with an otherwise eligible distinct Ask action, a reopened
        # terminal byte row is evidence, not proof of new writer exclusivity.
        assert (FakeReservationStore(recovered).reserve(fresh, gate))[0] is Result.PREPARED
        assert await reread.reserve(fresh) == (Result.DENIED, None)
        assert await reread.prepare_detached_restore(released, REQUEST) == (Result.UNKNOWN, None)
        assert await reread.settle_detached_restore(released, reading) == (Result.UNKNOWN, None)
        assert reread._allowance is None and endpoint.invocations == 2
    finally:
        await reread.close()
