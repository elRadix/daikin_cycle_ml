"""One independently issued mock admission may settle one spent live attempt."""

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
from tests.native_mock_journal import AdmittedEvent, FixtureEligibility, Phase, Reservation, Result
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import AdmissionWitness, DetachedPrepared, FinalAllowance
from tests.test_1087_native_mock_journal import BINDING, MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

_T = TypeVar("_T")


@asynccontextmanager
async def opened(
    hass: HomeAssistant, path: Path, run: RunSync | None = None, *, lose_transport: bool = False,
) -> AsyncIterator[tuple[DetachedPrepared, IndependentMockEndpoint, EndpointJournalSource, list[FixtureEligibility]]]:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, path, BASE)
    endpoint = IndependentMockEndpoint(BINDING, "detached-proof", lambda: MARK_SCOPE.now, lose_transport_ack=lose_transport)
    source = EndpointJournalSource(endpoint)
    current = [ELIGIBLE]
    fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job if run is None else run,
                               lambda: current[0], lambda: MARK_SCOPE, source=source)
    try:
        assert (await fixture.reserve(ACTION))[0] is Result.PREPARED
        current[0] = MARK
        yield fixture, endpoint, source, current
    finally:
        fixture.fence()
        async with asyncio.timeout(5):
            while fixture.busy:
                await asyncio.sleep(0)
        await fixture.close()


async def _verified(fixture: DetachedPrepared, current: list[FixtureEligibility]) -> FinalAllowance:
    allowance = await fixture.mark_for_final(ACTION, MARK_SCOPE)
    assert allowance is not None
    current[0] = replace(MARK, expected_revision=2)
    assert await fixture.verify_final(allowance)
    return allowance


def _envelope(row: Reservation) -> MockEnvelope:
    assert row.marker_revision is not None
    return MockEnvelope(row.action, BINDING, row.marker_revision)


def _spent(
    fixture: DetachedPrepared, allowance: FinalAllowance, endpoint: IndependentMockEndpoint, source: EndpointJournalSource,
) -> tuple[FakeReceipt, AdmissionWitness, AdmittedEvent]:
    receipt, witness = fixture.consume_for_admission(allowance, ACTION, lambda row: endpoint.invoke(_envelope(row)))
    assert receipt is not None and witness is not None
    selected = source.select_admission(ACTION, BINDING, 2)
    assert selected is not None and endpoint.invocations == 1
    return receipt, witness, selected


@pytest.mark.parametrize("lose_transport", [False, True])
async def test_exact_independent_event_is_durable_without_confirmation(
    hass: HomeAssistant, tmp_path: Path, lose_transport: bool,
) -> None:
    async with opened(hass, tmp_path, lose_transport=lose_transport) as (fixture, endpoint, source, current):
        allowance = await _verified(fixture, current)
        receipt, witness, event = _spent(fixture, allowance, endpoint, source)
        assert receipt is (FakeReceipt.UNKNOWN if lose_transport else FakeReceipt.ACK)
        assert await fixture.record_detached_admission(replace(witness), event) == (Result.UNKNOWN, None)
        assert fixture.busy
        status, admitted = await fixture.record_detached_admission(witness, event)
        assert status is Result.ADMITTED and admitted is not None and admitted.admission == event
        assert admitted.phase is Phase.ADMITTED and admitted.confirmed_at is None and admitted.restore is None
        assert await fixture.record_detached_admission(witness, event) == (Result.UNKNOWN, None)
        assert fixture.consume_for_admission(allowance, ACTION, lambda _: pytest.fail("second fake call")) == (None, None)
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    reader = DetachedPrepared(lease, recovered, hass.async_add_executor_job, lambda: current[0], lambda: MARK_SCOPE, source=source)
    try:
        assert recovered.revision == 3 and recovered.rows == (admitted,)
        assert recovered.claims == {ACTION.nonce} and recovered.in_flight == {ACTION.owner.resource}
        assert await reader.record_detached_admission(witness, event) == (Result.UNKNOWN, None)
        assert endpoint.invocations == 1
    finally:
        await reader.close()


@pytest.mark.parametrize("bad", ["no-source-event", "wrong-event", "owner-turnover", "yielded"])
async def test_ack_or_late_malformed_evidence_cannot_turn_risk_into_admission(
    hass: HomeAssistant, tmp_path: Path, bad: str,
) -> None:
    async with opened(hass, tmp_path) as (fixture, endpoint, source, current):
        allowance = await _verified(fixture, current)
        if bad == "no-source-event":
            receipt, witness = fixture.consume_for_admission(allowance, ACTION, lambda _: FakeReceipt.ACK)
            assert receipt is FakeReceipt.ACK and witness is not None and endpoint.invocations == 0
            declaration = AdmittedEvent(ACTION, BINDING, 2, "invented", 1, MARK_SCOPE.now)
        else:
            _, witness, declaration = _spent(fixture, allowance, endpoint, source)
            if bad == "wrong-event":
                declaration = replace(declaration, sequence=declaration.sequence + 1)
            elif bad == "owner-turnover":
                new = replace(ACTION.owner, fence=replace(ACTION.owner.fence, generation=900))
                current[0] = replace(current[0], current_owner=new)
            else:
                await asyncio.sleep(0)
        assert await fixture.record_detached_admission(witness, declaration) == (Result.UNKNOWN, None)
        assert fixture.snapshot() is not None and fixture.snapshot().revision == 2
        assert await fixture.record_detached_admission(witness, declaration) == (Result.UNKNOWN, None)
        assert endpoint.invocations == (0 if bad == "no-source-event" else 1)


async def test_preexisting_exact_endpoint_event_cannot_be_adopted_by_new_callback(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, endpoint, source, current):
        allowance = await _verified(fixture, current)
        assert endpoint.invoke(_envelope(allowance.row)) is FakeReceipt.ACK
        assert source.select_admission(ACTION, BINDING, 2) is not None
        result = fixture.consume_for_admission(allowance, ACTION, lambda _: pytest.fail("unwanted extra count"))
        assert result == (None, None) and endpoint.invocations == 1
        assert fixture.snapshot() is not None and fixture.snapshot().rows[0].phase is Phase.DISPATCH_RISK


async def test_known_precommit_failure_after_mock_count_stays_unknown_no_retry(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with opened(hass, tmp_path) as (fixture, endpoint, source, current):
        allowance = await _verified(fixture, current)
        _, witness, event = _spent(fixture, allowance, endpoint, source)
        calls = []

        def refused(_lease, _driver, plan):
            calls.append(plan.row.phase)
            return detached.ByteReplaceResult(CommitDisposition.BEFORE_COMMIT_FAILURE, True)

        monkeypatch.setattr(detached, "_save_transition", refused)
        assert await fixture.record_detached_admission(witness, event) == (Result.UNKNOWN, None)
        assert await fixture.record_detached_admission(witness, event) == (Result.UNKNOWN, None)
        assert calls == [Phase.ADMITTED] and endpoint.invocations == 1
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 2 and recovered.rows[0].phase is Phase.DISPATCH_RISK
    finally:
        await hass.async_add_executor_job(lease.close)


@pytest.mark.parametrize("interruption", ["lost-receipt", "cancel", "owner-turnover"])
async def test_possible_durable_admission_without_live_ack_never_replays(
    hass: HomeAssistant, tmp_path: Path, interruption: str,
) -> None:
    calls = 0
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal calls
        calls += 1
        if calls != 4:
            return await hass.async_add_executor_job(work)

        def after_real_bytes() -> _T:
            result = work()
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                pytest.fail("fixture expected to release")
            return result

        result = await hass.async_add_executor_job(after_real_bytes)
        if interruption == "lost-receipt":
            raise ValueError("independent ACK delivery failed")
        return result

    async with opened(hass, tmp_path, executor) as (fixture, endpoint, source, current):
        async def run() -> tuple[Result, Reservation | None]:
            allowance = await _verified(fixture, current)
            _, witness, event = _spent(fixture, allowance, endpoint, source)
            return await fixture.record_detached_admission(witness, event)

        task = asyncio.create_task(run())
        try:
            await asyncio.wait_for(entered.wait(), 5)
            if interruption == "cancel":
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert fixture.busy
            elif interruption == "owner-turnover":
                current[0] = replace(current[0], current_owner=replace(ACTION.owner, principal_scope="another"))
        finally:
            release.set()
        if interruption != "cancel":
            assert await task == (Result.UNKNOWN, None)
        assert fixture.snapshot() is None
        assert await fixture.mark_for_final(ACTION, MARK_SCOPE) is None
        assert endpoint.invocations == 1
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 3 and recovered.rows[0].phase is Phase.ADMITTED
        assert recovered.rows[0].confirmed_at is None
    finally:
        await hass.async_add_executor_job(lease.close)
