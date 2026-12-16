"""One exact restore risk record, with renewed held read and earmark, never a handoff."""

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
from tests.native_mock_detached_restore import DetachedRestoreSelection
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_journal import FakeReservationStore, FixtureAuthority, Reservation, RestorePhase, Result
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_nc0_detached_restore_prepared import ENVELOPE, REQUEST, Live, opened
from tests.test_nc0_fake_reservation import ACTION

_T = TypeVar("_T")


def _renew(
    live: Live, endpoint: IndependentMockEndpoint, source: EndpointJournalSource, prepared: Reservation,
) -> DetachedRestoreSelection:
    selection = live.restore
    assert selection is not None and selection.reserve is not None and prepared.admission is not None
    live.at(13)
    event = endpoint.select_admission(ENVELOPE)
    assert event is not None
    observation = endpoint.observe(event, ACTION.wanted)
    assert observation is not None
    held = source.select_readback(prepared.admission, observation.sequence)
    assert held is not None
    revised_budget = selection.budget_revision + 1
    reserve = replace(selection.reserve, observed=live.scope.now, budget_revision=revised_budget)
    return replace(selection, scope=live.scope, held=held, reserve=reserve, budget_revision=revised_budget,
                   backend=replace(selection.backend, observed=live.scope.now), current_revision=5)


async def test_exact_restore_risk_retains_claim_and_hold_without_detached_allowance(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        status, prepared = await fixture.prepare_detached_restore(confirmed, REQUEST)
        assert status is Result.RESTORE_PREPARED and prepared is not None and prepared.restore is not None
        before = fixture.snapshot()
        assert before is not None
        assert await fixture.mark_detached_restore(prepared) == (Result.DENIED, None)
        live.restore = _renew(live, endpoint, source, prepared)
        selected = live.restore
        assert selected.scope is not None
        # The sync fixture uses the same immutable planner but keeps its legacy
        # volatile mock permit; the detached fixture has no such permit.
        mirror = FakeReservationStore(before, authority=FixtureAuthority(
            scopes=(selected.scope,), restore_permits=(prepared.restore.authorization,),
        ), source=source)
        assert await fixture.mark_detached_restore(replace(prepared)) == (Result.DENIED, None)
        status, marked = await fixture.mark_detached_restore(prepared)
        assert status is Result.RESTORE_RISK and marked is not None and marked.restore is not None
        assert mirror.mark_restore_risk(ACTION, 5, selected.scope, selected.held) == (status, marked)
        after = fixture.snapshot()
        assert after == mirror.snapshot and after is not None and after.revision == 6
        assert after.claims == before.claims and after.in_flight == before.in_flight
        assert marked.restore.phase is RestorePhase.RISK and marked.restore.mark_revision == 6
        assert marked.restore.event is None and marked.restore.released_reading is None
        assert fixture._allowance is None and endpoint.invocations == 1
        assert await fixture.mark_detached_restore(prepared) == (Result.UNKNOWN, None)

    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    reread = DetachedPrepared(lease, recovered, hass.async_add_executor_job, lambda: live.gate, lambda: live.scope,
                              source=source, select_restore=live.select_restore)
    try:
        assert recovered == after and recovered.rows == (marked,)
        assert await reread.mark_detached_restore(marked) == (Result.UNKNOWN, None)
        assert reread._allowance is None and endpoint.invocations == 1
    finally:
        await reread.close()


@pytest.mark.parametrize("cut", [
    "no-current-scope", "stale-read", "equal-read-time", "unrenewed", "budget-rollback",
    "policy-change", "reduced-cost", "same-value-takeover", "owner-change", "epoch-change", "expired",
    "stale-revision", "changed-permit", "stop",
])
async def test_stale_or_changed_held_authority_does_not_mark_risk(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        status, prepared = await fixture.prepare_detached_restore(confirmed, REQUEST)
        assert status is Result.RESTORE_PREPARED and prepared is not None and prepared.admission is not None
        old = live.restore
        assert old is not None and old.reserve is not None and old.held is not None
        extra = None
        if cut == "equal-read-time":
            event = endpoint.select_admission(ENVELOPE)
            assert event is not None
            equal_time = endpoint.observe(event, ACTION.wanted)
            assert equal_time is not None
            extra = source.select_readback(prepared.admission, equal_time.sequence)
            assert extra is not None and extra.sequence > old.held.sequence and extra.observed == old.held.observed
        selected = _renew(live, endpoint, source, prepared)
        assert selected.scope is not None and selected.reserve is not None and selected.permit is not None

        if cut == "no-current-scope":
            selected = replace(selected, scope=None)
        elif cut == "stale-read":
            selected = replace(selected, held=old.held)
        elif cut == "equal-read-time":
            selected = replace(selected, held=extra)
        elif cut == "unrenewed":
            selected = replace(selected, reserve=replace(selected.reserve, observed=old.reserve.observed))
        elif cut == "budget-rollback":
            selected = replace(selected, budget_revision=old.budget_revision - 1,
                               reserve=replace(selected.reserve, budget_revision=old.budget_revision - 1))
        elif cut == "policy-change":
            selected = replace(selected, policy_revision=old.policy_revision + 1,
                               reserve=replace(selected.reserve, policy_revision=old.policy_revision + 1))
        elif cut == "reduced-cost":
            selected = replace(selected, reserve=replace(selected.reserve, required_ticks=old.reserve.required_ticks - 1))
        elif cut == "same-value-takeover":
            assert selected.held is not None and selected.held.value == ACTION.wanted
            selected = replace(selected, backend=replace(selected.backend, writers=Writers.EXTERNAL_OWNER))
        elif cut == "owner-change":
            selected = replace(selected, current_owner=replace(ACTION.owner, principal_scope="another"))
        elif cut == "epoch-change":
            selected = replace(selected, scope=replace(selected.scope, now=replace(selected.scope.now, epoch="other")))
        elif cut == "expired":
            selected = replace(selected, scope=replace(selected.scope, now=replace(
                selected.scope.now, seconds=selected.permit.expires_at,
            )))
        elif cut == "stale-revision":
            selected = replace(selected, current_revision=4)
        elif cut == "changed-permit":
            selected = replace(selected, permit=replace(selected.permit, permit_id="renewed-string"),
                               reserve=replace(selected.reserve, permit_id="renewed-string"))
        else:
            selected = replace(selected, stopped=True)
        live.restore = selected
        assert await fixture.mark_detached_restore(prepared) == (Result.DENIED, None)
        current = fixture.snapshot()
        assert current is not None and current.revision == 5 and current.rows == (prepared,)
        assert fixture._allowance is None and endpoint.invocations == 1


@pytest.mark.parametrize("gap", ["ack-lost", "takeover", "cancel"])
async def test_restore_risk_bytes_without_live_ack_never_authorize_handoff(
    hass: HomeAssistant, tmp_path: Path, gap: str,
) -> None:
    invokes = 0
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal invokes
        invokes += 1
        if invokes != 7:
            return await hass.async_add_executor_job(work)

        def after_real_bytes() -> _T:
            result = work()
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                pytest.fail("fixture expected to release")
            return result

        result = await hass.async_add_executor_job(after_real_bytes)
        if gap == "ack-lost":
            raise ValueError("lost restore risk write acknowledgement")
        return result

    async with opened(hass, tmp_path, executor) as (fixture, live, endpoint, source, confirmed):
        status, prepared = await fixture.prepare_detached_restore(confirmed, REQUEST)
        assert status is Result.RESTORE_PREPARED and prepared is not None
        live.restore = _renew(live, endpoint, source, prepared)
        task = asyncio.create_task(fixture.mark_detached_restore(prepared))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            if gap == "takeover":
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
        assert fixture.snapshot() is None and fixture._allowance is None
        assert await fixture.mark_detached_restore(prepared) == (Result.UNKNOWN, None)
        assert endpoint.invocations == 1
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 6 and recovered.in_flight == {ACTION.owner.resource}
        restore = recovered.rows[0].restore
        assert restore is not None and restore.phase is RestorePhase.RISK and restore.event is None
    finally:
        await hass.async_add_executor_job(lease.close)


async def test_proven_failed_restore_mark_does_not_arm_or_retry(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        status, prepared = await fixture.prepare_detached_restore(confirmed, REQUEST)
        assert status is Result.RESTORE_PREPARED and prepared is not None
        live.restore = _renew(live, endpoint, source, prepared)
        calls = []

        def refused(_lease, _driver, plan):
            calls.append(plan.row.restore.phase)
            return detached.ByteReplaceResult(CommitDisposition.BEFORE_COMMIT_FAILURE, True)

        monkeypatch.setattr(detached, "_save_transition", refused)
        assert await fixture.mark_detached_restore(prepared) == (Result.BEFORE_COMMIT_FAILURE, None)
        assert await fixture.mark_detached_restore(prepared) == (Result.UNKNOWN, None)
        assert fixture._allowance is None and calls == [RestorePhase.RISK] and endpoint.invocations == 1
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered.revision == 5 and recovered.rows == (prepared,)
    finally:
        await hass.async_add_executor_job(lease.close)
