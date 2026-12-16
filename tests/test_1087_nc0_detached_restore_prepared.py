"""One exact separate scalar restore claim; never a marker, call, or release."""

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

from custom_components.daikin_cycle_ml.engine.native_backend_contract import BackendEvidence, Pairing, Writers
from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import CommitDisposition
from tests import native_mock_prepared_async as detached
from tests.native_mock_detached_restore import DetachedRestoreSelection, SelectedRestoreReserve
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, MockEnvelope
from tests.native_mock_journal import (
    FakeReservationStore, FixtureAuthority, Phase, Reservation, RestorePhase, RestoreRequest, Result, SelectedRestore,
)
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_journal import BINDING, MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

_T = TypeVar("_T")
REQUEST = RestoreRequest(ACTION, "restore-original", "restore-nonce", ACTION.original)
ENVELOPE = MockEnvelope(ACTION, BINDING, 2)


class Live:
    def __init__(self) -> None:
        self.gate = ELIGIBLE
        self.scope = MARK_SCOPE
        self.restore: DetachedRestoreSelection | None = None

    def now(self):
        return self.scope.now

    def select_restore(self) -> DetachedRestoreSelection | None:
        return self.restore

    def at(self, tick: int) -> None:
        self.gate = replace(self.gate, now=tick)
        self.scope = replace(self.scope, now=replace(self.scope.now, seconds=tick))


@asynccontextmanager
async def opened(
    hass: HomeAssistant, path: Path, run: detached.RunSync | None = None,
) -> AsyncIterator[tuple[DetachedPrepared, Live, IndependentMockEndpoint, EndpointJournalSource, Reservation]]:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, path, BASE)
    live = Live()
    endpoint = IndependentMockEndpoint(BINDING, "same-owned-restore-proof", live.now)
    source = EndpointJournalSource(endpoint)
    fixture = DetachedPrepared(lease, BASE, hass.async_add_executor_job if run is None else run,
                               lambda: live.gate, lambda: live.scope, source=source, select_restore=live.select_restore)
    try:
        assert (await fixture.reserve(ACTION))[0] is Result.PREPARED
        live.gate = MARK
        marker = await fixture.mark_for_final(ACTION, MARK_SCOPE)
        assert marker is not None
        live.gate = replace(MARK, expected_revision=2)
        assert await fixture.verify_final(marker)
        receipt, witness = fixture.consume_for_admission(marker, ACTION, lambda _: endpoint.invoke(ENVELOPE))
        assert receipt is FakeReceipt.ACK and witness is not None
        admitted_event = source.select_admission(ACTION, BINDING, 2)
        assert admitted_event is not None
        status, admitted = await fixture.record_detached_admission(witness, admitted_event)
        assert status is Result.ADMITTED and admitted is not None
        live.gate = replace(live.gate, expected_revision=3)
        live.at(11)
        event = endpoint.select_admission(ENVELOPE)
        assert event is not None
        first = endpoint.observe(event, ACTION.wanted)
        assert first is not None
        read = source.select_readback(admitted_event, first.sequence)
        status, confirmed = await fixture.confirm_detached(admitted, read)
        assert status is Result.CONFIRMED and confirmed is not None
        live.at(12)
        current = endpoint.observe(event, ACTION.wanted)
        assert current is not None
        held = source.select_readback(admitted_event, current.sequence)
        assert held is not None
        permit = SelectedRestore(REQUEST, live.scope, 4, 17, "independent-restore-permit")
        assert confirmed.confirmed_at is not None and confirmed.confirmed_sequence is not None
        reserve = SelectedRestoreReserve(
            REQUEST, permit.permit_id, BINDING, admitted_event.admission_id,
            confirmed.confirmed_sequence, confirmed.confirmed_at, 3, 5,
            live.scope.now, 5, protected_ticks=4, required_ticks=3, earmarked=True,
        )
        backend = BackendEvidence(BINDING, live.scope.limits, live.scope.now, Pairing.MOCK_CORROBORATED, Writers.MOCK_EXCLUSIVE)
        live.restore = DetachedRestoreSelection(permit, held, ACTION.owner, backend, 5, 3, 5, reserve)
        yield fixture, live, endpoint, source, confirmed
    finally:
        fixture.fence()
        async with asyncio.timeout(5):
            while fixture.busy:
                await asyncio.sleep(0)
        await fixture.close()


async def test_exact_restore_prepare_claims_typed_original_and_preserves_owned_hold(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        assert live.restore is not None and live.restore.permit is not None
        selected = live.restore.permit
        before = fixture.snapshot()
        assert before is not None
        mirror = FakeReservationStore(before, authority=FixtureAuthority(
            scopes=(selected.scope,), restore_permits=(selected,),
        ), source=source)
        assert await fixture.prepare_detached_restore(replace(confirmed), REQUEST) == (Result.DENIED, None)
        status, prepared = await fixture.prepare_detached_restore(confirmed, REQUEST)
        assert status is Result.RESTORE_PREPARED and prepared is not None
        assert mirror.prepare_typed_restore(REQUEST, selected, live.restore.held) == (status, prepared)
        assert prepared.phase is Phase.CONFIRMED and prepared.restore is not None
        assert prepared.restore.phase is RestorePhase.PREPARED and prepared.restore.mark_revision is None
        assert prepared.restore.event is None and prepared.restore.released_reading is None
        assert prepared.restore.request.value == ACTION.original and endpoint.invocations == 1
        after = fixture.snapshot()
        assert after == mirror.snapshot and after is not None and after.revision == 5
        assert after.in_flight == before.in_flight and after.claims == {ACTION.nonce, REQUEST.nonce}
        assert await fixture.prepare_detached_restore(confirmed, REQUEST) == (Result.UNKNOWN, None)

    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    reread = DetachedPrepared(lease, recovered, hass.async_add_executor_job, lambda: live.gate, lambda: live.scope,
                              source=source, select_restore=live.select_restore)
    try:
        assert recovered == after and recovered.rows == (prepared,)
        assert await reread.prepare_detached_restore(recovered.rows[0], REQUEST) == (Result.UNKNOWN, None)
    finally:
        await reread.close()


@pytest.mark.parametrize("cut", [
    "no-selector", "no-permit", "wrong-nonce", "original", "old-reading", "sibling", "stopped",
    "external", "legacy", "unknown-writer", "no-reserve", "too-little", "not-earmarked", "stale-reserve", "wrong-revision",
])
async def test_unqualified_authority_read_or_earmark_cannot_prepare(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, _, confirmed):
        context = live.restore
        assert context is not None and context.permit is not None and context.reserve is not None and context.held is not None
        request = REQUEST
        if cut == "no-selector":
            live.restore = None
        elif cut == "no-permit":
            live.restore = replace(context, permit=None)
        elif cut == "wrong-nonce":
            request = replace(REQUEST, nonce="unselected")
        elif cut == "original":
            request = replace(REQUEST, value=replace(REQUEST.value, magnitude=42))
            live.restore = replace(context, permit=replace(context.permit, request=request),
                                   reserve=replace(context.reserve, request=request))
        elif cut == "old-reading":
            assert confirmed.confirmed_sequence is not None and confirmed.confirmed_at is not None
            live.restore = replace(context, held=replace(context.held, observed=confirmed.confirmed_at,
                                                        sequence=confirmed.confirmed_sequence))
        elif cut == "sibling":
            other = replace(BINDING, endpoint=replace(BINDING.endpoint, channel="unrelated"))
            live.restore = replace(context, held=replace(context.held, binding=other))
        elif cut == "stopped":
            live.restore = replace(context, stopped=True)
        elif cut in ("external", "legacy", "unknown-writer"):
            writer = {"external": Writers.EXTERNAL_OWNER, "legacy": Writers.LEGACY_ACTIVE,
                      "unknown-writer": Writers.UNKNOWN}[cut]
            # Reported scalar is otherwise identical to the held value.
            assert context.held.value == ACTION.wanted
            live.restore = replace(context, backend=replace(context.backend, writers=writer))
        elif cut == "no-reserve":
            live.restore = replace(context, reserve=None)
        elif cut == "too-little":
            live.restore = replace(context, reserve=replace(context.reserve, protected_ticks=2))
        elif cut == "not-earmarked":
            live.restore = replace(context, reserve=replace(context.reserve, earmarked=False))
        elif cut == "stale-reserve":
            live.restore = replace(context, reserve=replace(context.reserve, observed=MARK_SCOPE.now, max_age_s=1))
        else:
            live.restore = replace(context, budget_revision=context.budget_revision + 1)
        assert await fixture.prepare_detached_restore(confirmed, request) == (Result.DENIED, None)
        state = fixture.snapshot()
        assert state is not None and state.revision == 4 and state.rows == (confirmed,)
        assert state.in_flight == {ACTION.owner.resource} and state.claims == {ACTION.nonce}
        assert endpoint.invocations == 1


async def test_known_restore_precommit_failure_never_creates_claim(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with opened(hass, tmp_path) as (fixture, _, endpoint, _, confirmed):
        monkeypatch.setattr(detached, "_save_transition", lambda *_: detached.ByteReplaceResult(
            CommitDisposition.BEFORE_COMMIT_FAILURE, True,
        ))
        assert await fixture.prepare_detached_restore(confirmed, REQUEST) == (Result.BEFORE_COMMIT_FAILURE, None)
        assert await fixture.prepare_detached_restore(confirmed, REQUEST) == (Result.UNKNOWN, None)
        state = fixture.snapshot()
        assert state is not None and state.revision == 4 and state.rows == (confirmed,)
        assert endpoint.invocations == 1


@pytest.mark.parametrize("gap", ["ack-lost", "takeover", "cancel"])
async def test_restore_bytes_without_live_ack_never_arm_or_release(
    hass: HomeAssistant, tmp_path: Path, gap: str,
) -> None:
    calls = 0
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal calls
        calls += 1
        if calls != 6:
            return await hass.async_add_executor_job(work)

        def after_real_bytes() -> _T:
            result = work()
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                pytest.fail("fixture expected to release")
            return result

        result = await hass.async_add_executor_job(after_real_bytes)
        if gap == "ack-lost":
            raise ValueError("lost restore PREPARED result")
        return result

    async with opened(hass, tmp_path, executor) as (fixture, live, endpoint, _, confirmed):
        task = asyncio.create_task(fixture.prepare_detached_restore(confirmed, REQUEST))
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
        assert fixture.snapshot() is None
        assert await fixture.prepare_detached_restore(confirmed, REQUEST) == (Result.UNKNOWN, None)
        assert endpoint.invocations == 1
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 5
        assert recovered.in_flight == {ACTION.owner.resource}
        restore = recovered.rows[0].restore
        assert restore is not None and restore.phase is RestorePhase.PREPARED and restore.event is None
    finally:
        await hass.async_add_executor_job(lease.close)
