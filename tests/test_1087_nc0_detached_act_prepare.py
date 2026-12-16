"""Absolute-LWT Act reserve and MARK-only allowance using separate typed claims."""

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

from custom_components.daikin_cycle_ml.engine.native_backend_contract import Writers
from custom_components.daikin_cycle_ml.engine.native_control_contracts import Role, Unit
from custom_components.daikin_cycle_ml.storage.native_control_snapshot_async import RunSync
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_journal import ActClaimKey, ActEligibility, FakeReservationStore, FixtureAuthority, Phase, RestoreRequest, Result
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_gateway_act import (
    ACT, ACT_CONTEXT, ACT_EMPTY, ACT_GRANT, ACT_KEY, ACT_PROPOSAL, ACT_REQUEST, BUDGET, EVIDENCE,
    NOW, READINESS, SELECTION, _act_fixtures, _act_scope,
)
from tests.test_nc0_fake_reservation import ACTION, ELIGIBLE

_T = TypeVar("_T")
RESTORE_REQUEST = RestoreRequest(ACT, "not-the-act", "separate-restore", ACT.original)


@asynccontextmanager
async def opened(
    hass: HomeAssistant, path: Path, run: RunSync | None = None,
) -> AsyncIterator[tuple[DetachedPrepared, list[DetachedActSelection | None]]]:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, path, ACT_EMPTY)
    chosen: list[DetachedActSelection | None] = [DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 0)]
    fixture = DetachedPrepared(lease, ACT_EMPTY, hass.async_add_executor_job if run is None else run,
                               lambda: ELIGIBLE, select_act=lambda: chosen[0])
    try:
        yield fixture, chosen
    finally:
        fixture.fence()
        async with asyncio.timeout(5):
            while fixture.busy:
                await asyncio.sleep(0)
        await fixture.close()


async def test_exact_absolute_lwt_reserve_and_mark_never_reuse_ask_or_restore_allowance(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    scope = _act_scope(NOW.seconds)
    async with opened(hass, tmp_path) as (fixture, chosen):
        assert await fixture.reserve(ACT) == (Result.DENIED, None)
        assert await fixture.mark_for_final(ACT, scope) is None
        status, held = await fixture.reserve_detached_act(ACT_REQUEST)
        assert status is Result.PREPARED and held is not None and held.act_selection == SELECTION
        before = fixture.snapshot()
        assert before is not None and before.act_claims == {ACT_KEY} and not before.claims
        assert before.in_flight == {ACT.owner.resource}
        chosen[0] = DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 1)
        assert await fixture.mark_detached_act_for_final(ACT_REQUEST, replace(scope, limits=replace(
            scope.limits, maximum=scope.limits.maximum + 1,
        ))) is None
        allowance = await fixture.mark_detached_act_for_final(ACT_REQUEST, scope)
        assert allowance is not None and allowance.row.phase is Phase.DISPATCH_RISK
        assert allowance.row.marker_scope == scope and allowance.row.admission is None
        assert not await fixture.verify_final(allowance)
        assert not await fixture.verify_restore_final(allowance)
        chosen[0] = DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 2)
        assert await fixture.verify_act_final(allowance)
        # This slice implements no detached Act invocation. Neither existing
        # mode-specific final port accepts an Act token.
        assert fixture.consume_for_admission(allowance, ACT, lambda _: pytest.fail("Ask route")) == (None, None)
        assert fixture.consume_restore_for_admission(allowance, RESTORE_REQUEST, lambda *_: pytest.fail("restore route")) == (
            None, None,
        )
        mirror = FakeReservationStore(ACT_EMPTY, authority=FixtureAuthority(
            scopes=(scope,), act_selections=(SELECTION,),
        ))
        assert mirror.reserve_act(ACT, ActEligibility(SELECTION, 0, NOW)) == (status, held)
        assert mirror.mark_act_dispatch_risk(ACT, ActEligibility(SELECTION, 1, NOW), scope) == (
            Result.DISPATCH_RISK, allowance.row,
        )
        after = fixture.snapshot()
        assert after == mirror.snapshot
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    reread = DetachedPrepared(lease, recovered, hass.async_add_executor_job, lambda: ELIGIBLE,
                              select_act=lambda: DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 2))
    try:
        assert recovered == after and recovered.act_claims == {ACT_KEY} and not recovered.claims
        assert await reread.mark_detached_act_for_final(ACT_REQUEST, scope) is None
        assert not await reread.verify_act_final(allowance)
    finally:
        await reread.close()


@pytest.mark.parametrize("cut", [
    "no-selector", "stopped", "ask-nonce", "cap", "dhw", "readiness", "backtest", "stale-readiness",
    "low-headroom", "zero-reserve", "policy", "owner", "revision", "legacy", "clock",
])
async def test_absent_or_unqualified_independent_act_authority_abstains(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    async with opened(hass, tmp_path) as (fixture, chosen):
        current, request, rev = ACT_CONTEXT, ACT_REQUEST, 0
        if cut == "stopped":
            current = replace(current, stopped=True)
        elif cut == "ask-nonce":
            action = replace(ACT, nonce=ACTION.nonce)
            request, current = replace(request, action=action), replace(current, action=action)
        elif cut == "cap":
            current, request = _act_fixtures(Role.CAP_VALUE, Unit.WATT)
        elif cut == "dhw":
            current, request = _act_fixtures(Role.DHW_TARGET, Unit.CELSIUS)
        elif cut == "readiness":
            current = replace(current, act_evidence=replace(EVIDENCE, readiness=replace(READINESS, ready=False)))
        elif cut == "backtest":
            current = replace(current, act_evidence=replace(EVIDENCE, readiness=replace(READINESS, backtest_passed=False)))
        elif cut == "stale-readiness":
            current = replace(current, act_evidence=replace(EVIDENCE, readiness=replace(
                READINESS, readiness_observed=replace(NOW, seconds=NOW.seconds - 5),
            )))
        elif cut == "low-headroom":
            current = replace(current, act_evidence=replace(EVIDENCE, budget=replace(BUDGET, available=4)))
        elif cut == "zero-reserve":
            current = replace(current, act_evidence=replace(EVIDENCE, budget=replace(BUDGET, restore_reserve=0)))
        elif cut == "policy":
            current = replace(current, facts=replace(current.facts, policy_revision=current.facts.policy_revision + 1))
        elif cut == "owner":
            current = replace(current, action=replace(ACT, owner=replace(ACT.owner, principal_scope="elsewhere")))
        elif cut == "revision":
            rev = 1
        elif cut == "legacy":
            current = replace(current, backend=replace(current.backend, writers=Writers.LEGACY_ACTIVE))
        elif cut == "clock":
            current = replace(current, now=replace(NOW, epoch="other"))
        chosen[0] = None if cut == "no-selector" else DetachedActSelection(request, current, rev)
        assert await fixture.reserve_detached_act(request) == (Result.DENIED, None)
        assert fixture.snapshot() == ACT_EMPTY


async def test_act_identifier_can_equal_ask_nonce_but_consumes_only_typed_claim(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, chosen):
        raw = ACTION.nonce
        assert raw is not None
        proposal = replace(ACT_PROPOSAL, proposal_id=raw)
        key = ActClaimKey(ACT.owner.resource, raw)
        action = replace(ACT, action_id=raw, act_key=key)
        typed = replace(SELECTION, action=action)
        evidence = replace(EVIDENCE, selection=typed, budget=replace(BUDGET, action=action))
        current = replace(ACT_CONTEXT, action=action, proposal=proposal, act_evidence=evidence)
        request = replace(ACT_REQUEST, action=action, proposal=proposal)
        chosen[0] = DetachedActSelection(request, current, 0)
        assert (await fixture.reserve_detached_act(request))[0] is Result.PREPARED
        snap = fixture.snapshot()
        assert snap is not None and snap.act_claims == {key} and not snap.claims


async def test_act_no_live_gate_at_verify_never_restores_the_allowance(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    async with opened(hass, tmp_path) as (fixture, chosen):
        assert (await fixture.reserve_detached_act(ACT_REQUEST))[0] is Result.PREPARED
        # The grant remains current, but cannot nominate a different durable Act selection.
        alternate = replace(SELECTION, issued=replace(SELECTION.issued, seconds=SELECTION.issued.seconds + 1),
                            ttl_s=SELECTION.ttl_s - 1)
        changed = replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, selection=alternate))
        chosen[0] = DetachedActSelection(ACT_REQUEST, changed, 1)
        assert await fixture.mark_detached_act_for_final(ACT_REQUEST, _act_scope(NOW.seconds)) is None
        chosen[0] = DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 1)
        allowance = await fixture.mark_detached_act_for_final(ACT_REQUEST, _act_scope(NOW.seconds))
        assert allowance is not None
        chosen[0] = DetachedActSelection(
            ACT_REQUEST, replace(ACT_CONTEXT, act_evidence=replace(EVIDENCE, budget=replace(BUDGET, restore_reserve=0))), 2,
        )
        assert not await fixture.verify_act_final(allowance)
        chosen[0] = DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 2)
        assert not await fixture.verify_act_final(allowance)
        assert fixture.snapshot() is not None and fixture.snapshot().act_claims == {ACT_KEY}


@pytest.mark.parametrize("gap", ["ack-lost", "stop"])
async def test_no_direct_live_act_marker_ack_arms_nothing_even_if_bytes_committed(
    hass: HomeAssistant, tmp_path: Path, gap: str,
) -> None:
    calls = 0
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal calls
        calls += 1
        if calls != 2:
            return await hass.async_add_executor_job(work)

        def after_real_bytes() -> _T:
            result = work()
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                pytest.fail("fixture expected to release")
            return result

        result = await hass.async_add_executor_job(after_real_bytes)
        if gap == "ack-lost":
            raise ValueError("detached Act marker ACK lost")
        return result

    async with opened(hass, tmp_path, executor) as (fixture, chosen):
        assert (await fixture.reserve_detached_act(ACT_REQUEST))[0] is Result.PREPARED
        chosen[0] = DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 1)
        waiter = asyncio.create_task(fixture.mark_detached_act_for_final(ACT_REQUEST, _act_scope(NOW.seconds)))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            if gap == "stop":
                fixture.fence()
        finally:
            release.set()
        assert await waiter is None and fixture.snapshot() is None
        assert fixture._allowance is None
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    watcher = DetachedPrepared(lease, recovered, hass.async_add_executor_job, lambda: ELIGIBLE,
                               select_act=lambda: DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 2))
    try:
        assert recovered.revision == 2 and recovered.act_claims == {ACT_KEY} and not recovered.claims
        assert recovered.rows[0].phase is Phase.DISPATCH_RISK and recovered.rows[0].admission is None
        assert await watcher.mark_detached_act_for_final(ACT_REQUEST, _act_scope(NOW.seconds)) is None
    finally:
        await watcher.close()
