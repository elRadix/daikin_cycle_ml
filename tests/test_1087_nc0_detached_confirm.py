"""One exact strictly later independent readback may confirm a live admitted hold."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

import pytest
from homeassistant.core import HomeAssistant

from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import CommitDisposition
from custom_components.daikin_cycle_ml.storage.native_control_snapshot_async import RunSync
from tests import native_mock_prepared_async as detached
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, MockEnvelope
from tests.native_mock_journal import (
    MAX_MOCK_EVIDENCE_AGE_S, CorrelatedMockReadback, FakeReservationStore, FixtureAuthority, FixtureEligibility, Phase, Reservation, Result, SelectedMockScope,
)
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_journal import BINDING, MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

_T = TypeVar("_T")
ENVELOPE = MockEnvelope(ACTION, BINDING, 2)


class Live:
    def __init__(self) -> None:
        self.gate = ELIGIBLE
        self.scope = MARK_SCOPE

    def select_gate(self) -> FixtureEligibility:
        return self.gate

    def select_scope(self) -> SelectedMockScope:
        return self.scope

    def observed_at(self):
        return self.scope.now

    def at(self, tick: int) -> None:
        self.gate = replace(self.gate, now=tick)
        self.scope = replace(self.scope, now=replace(self.scope.now, seconds=tick))


@asynccontextmanager
async def opened(
    hass: HomeAssistant, path: Path, run: RunSync | None = None,
) -> AsyncIterator[tuple[DetachedPrepared, Live, IndependentMockEndpoint, EndpointJournalSource, Reservation]]:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, path, BASE)
    live = Live()
    endpoint = IndependentMockEndpoint(BINDING, "confirmed-proof", live.observed_at)
    source = EndpointJournalSource(endpoint)
    fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job if run is None else run,
                               live.select_gate, live.select_scope, source=source)
    try:
        assert (await fixture.reserve(ACTION))[0] is Result.PREPARED
        live.gate = MARK
        marker = await fixture.mark_for_final(ACTION, MARK_SCOPE)
        assert marker is not None
        live.gate = replace(MARK, expected_revision=2)
        assert await fixture.verify_final(marker)
        receipt, witness = fixture.consume_for_admission(marker, ACTION, lambda _: endpoint.invoke(ENVELOPE))
        assert receipt is FakeReceipt.ACK and witness is not None
        admission = source.select_admission(ACTION, BINDING, 2)
        status, admitted = await fixture.record_detached_admission(witness, admission)
        assert status is Result.ADMITTED and admitted is not None
        live.gate = replace(live.gate, expected_revision=3)
        yield fixture, live, endpoint, source, admitted
    finally:
        fixture.fence()
        async with asyncio.timeout(5):
            while fixture.busy:
                await asyncio.sleep(0)
        await fixture.close()


def _reading(
    live: Live, endpoint: IndependentMockEndpoint, source: EndpointJournalSource, admitted: Reservation,
) -> CorrelatedMockReadback:
    live.at(MARK.expires_at)  # This is readback, not actuation. The action TTL has ended.
    assert admitted.admission is not None
    event = endpoint.select_admission(ENVELOPE)
    assert event is not None
    observation = endpoint.observe(event, ACTION.wanted)
    assert observation is not None
    reading = source.select_readback(admitted.admission, observation.sequence)
    assert reading is not None
    return reading


async def test_exact_later_readback_confirms_without_releasing_or_restoring(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, admitted):
        # Actual later evidence may arrive on a subsequent task turn.
        await asyncio.sleep(0)
        reading = _reading(live, endpoint, source, admitted)
        assert await fixture.confirm_detached(replace(admitted), reading) == (Result.UNKNOWN, None)
        before = fixture.snapshot()
        assert before is not None
        sync = FakeReservationStore(before, authority=FixtureAuthority(scopes=(live.scope,)), source=source)
        status, confirmed = await fixture.confirm_detached(admitted, reading)
        assert status is Result.CONFIRMED and confirmed is not None
        assert confirmed.phase is Phase.CONFIRMED and confirmed.confirmed_at == reading.observed
        assert sync.record_correlated_outcome(ACTION, before.revision, live.scope, reading) == (status, confirmed)
        assert confirmed.confirmed_sequence == reading.sequence and confirmed.restore is None
        current = fixture.snapshot()
        assert current is not None and current.revision == 4 and current.in_flight == {ACTION.owner.resource}
        assert current.claims == {ACTION.nonce} and confirmed.restore_original == ACTION.original
        assert await fixture.confirm_detached(admitted, reading) == (Result.UNKNOWN, None)
        assert endpoint.invocations == 1
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.rows == (confirmed,) and recovered.in_flight == {ACTION.owner.resource}
    finally:
        await hass.async_add_executor_job(lease.close)


@pytest.mark.parametrize("bad", ["no-readback", "same-value-sibling", "same-time", "same-sequence", "other-id", "stale", "owner"])
async def test_noncausal_or_stale_readback_does_not_confirm(
    hass: HomeAssistant, tmp_path: Path, bad: str,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, admitted):
        if bad == "no-readback":
            live.at(MARK.expires_at)
            assert admitted.admission is not None
            event = admitted.admission
            reading = CorrelatedMockReadback(
                ACTION, BINDING, event.admission_id, event.sequence, event.sequence + 1,
                live.scope.now, ACTION.wanted, True,
            )
        else:
            reading = _reading(live, endpoint, source, admitted)
            assert admitted.admission is not None
            if bad == "same-value-sibling":
                sibling = replace(BINDING.endpoint, channel="sibling")
                reading = replace(reading, binding=replace(BINDING, endpoint=sibling))
            elif bad == "same-time":
                reading = replace(reading, observed=admitted.admission.observed)
            elif bad == "same-sequence":
                reading = replace(reading, sequence=admitted.admission.sequence)
            elif bad == "other-id":
                reading = replace(reading, admission_id="other-causal-event")
            elif bad == "stale":
                live.at(MARK.now + MAX_MOCK_EVIDENCE_AGE_S + 1)
            else:
                live.gate = replace(live.gate, current_owner=replace(ACTION.owner, principal_scope="other"))
        assert await fixture.confirm_detached(admitted, reading) == (Result.UNKNOWN, None)
        assert await fixture.confirm_detached(admitted, reading) == (Result.UNKNOWN, None)
        current = fixture.snapshot()
        assert current is not None and current.rows == (admitted,) and current.in_flight == {ACTION.owner.resource}
        assert endpoint.invocations == 1


async def test_acknowledged_admission_cannot_be_reconfirmed_from_reopened_evidence(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (_, live, endpoint, source, admitted):
        reading = _reading(live, endpoint, source, admitted)
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    fixture = DetachedPrepared(lease, recovered, hass.async_add_executor_job, live.select_gate, live.select_scope, source=source)
    try:
        assert recovered.revision == 3 and recovered.rows[0].phase is Phase.ADMITTED
        assert await fixture.confirm_detached(recovered.rows[0], reading) == (Result.UNKNOWN, None)
        assert await fixture.confirm_detached(admitted, reading) == (Result.UNKNOWN, None)
        assert endpoint.invocations == 1
    finally:
        await fixture.close()


async def test_known_precommit_failure_never_retries_confirmation(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, admitted):
        reading = _reading(live, endpoint, source, admitted)
        calls = []

        def refused(_lease, _driver, plan):
            calls.append(plan.row.phase)
            return detached.ByteReplaceResult(CommitDisposition.BEFORE_COMMIT_FAILURE, True)

        monkeypatch.setattr(detached, "_save_transition", refused)
        assert await fixture.confirm_detached(admitted, reading) == (Result.UNKNOWN, None)
        assert await fixture.confirm_detached(admitted, reading) == (Result.UNKNOWN, None)
        assert calls == [Phase.CONFIRMED] and endpoint.invocations == 1
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 3 and recovered.rows[0].phase is Phase.ADMITTED
    finally:
        await hass.async_add_executor_job(lease.close)


@pytest.mark.parametrize("gap", ["ack-lost", "owner-change"])
async def test_real_confirmation_bytes_without_live_authority_do_not_report_confirmation(
    hass: HomeAssistant, tmp_path: Path, gap: str,
) -> None:
    calls = 0
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal calls
        calls += 1
        if calls != 5:
            return await hass.async_add_executor_job(work)

        def after_real_bytes() -> _T:
            result = work()
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                pytest.fail("fixture expected to release")
            return result

        result = await hass.async_add_executor_job(after_real_bytes)
        if gap == "ack-lost":
            raise ValueError("lost confirmation result")
        return result

    async with opened(hass, tmp_path, executor) as (fixture, live, endpoint, source, admitted):
        reading = _reading(live, endpoint, source, admitted)
        task = asyncio.create_task(fixture.confirm_detached(admitted, reading))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            if gap == "owner-change":
                live.gate = replace(live.gate, current_owner=replace(ACTION.owner, principal_scope="other"))
        finally:
            release.set()
        assert await task == (Result.UNKNOWN, None)
        assert fixture.snapshot() is None
        assert await fixture.confirm_detached(admitted, reading) == (Result.UNKNOWN, None)
        assert endpoint.invocations == 1
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 4 and recovered.rows[0].phase is Phase.CONFIRMED
        assert recovered.in_flight == {ACTION.owner.resource} and recovered.rows[0].restore is None
    finally:
        await hass.async_add_executor_job(lease.close)
