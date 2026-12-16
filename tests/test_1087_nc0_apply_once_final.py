"""One checked inert Apply Once callback under the same V3 journal lease."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeVar, cast

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_contracts import Fence, ResourceKey
from homeassistant.core import HomeAssistant
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, MockEnvelope
from tests.native_mock_journal import FakeReservationStore, Owner, Phase, Result, SelectedMockScope
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile, _unpack_record
from tests.native_mock_prepared_async import (
    CheckedFinal,
    DetachedApplyOnceSelection,
    DetachedPrepared,
)
from tests.test_1087_nc0_apply_once_journal import AUTHORITY, GATE, KEY, ONCE, SELECTION, STATE
from tests.test_nc0_fake_reservation import ELIGIBLE

_T = TypeVar("_T")


@pytest.mark.parametrize("cut", [
    "exact", "transport-unknown", "changed-before-verify", "expired-before-final",
    "old-clock-before-final", "verified-clock-rollback", "source-revision", "lost-mark-ack",
    "revoked-at-handoff", "callback-raises",
])
async def test_exact_live_apply_once_final_never_upgrades_held_marker(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    lease, enrollment = await hass.async_add_executor_job(SnapshotFile.enroll_apply_once_pristine, tmp_path, STATE)
    scope = SelectedMockScope(SELECTION.binding, SELECTION.limits, GATE.now)
    chosen: DetachedApplyOnceSelection | None = DetachedApplyOnceSelection(GATE, scope)
    endpoint = IndependentMockEndpoint(scope.binding, "apply-once-bound-fixture", lambda: scope.now,
                                       lose_transport_ack=cut == "transport-unknown")
    source = EndpointJournalSource(endpoint)
    calls = 0

    async def execute(work: Callable[[], _T]) -> _T:
        nonlocal calls
        calls += 1
        attempt = calls
        result = await hass.async_add_executor_job(work)
        if cut == "lost-mark-ack" and attempt == 2:
            raise TimeoutError("real MARK result discarded")
        return result

    fixture = DetachedPrepared(lease, STATE, execute, lambda: ELIGIBLE, source=source,
                               select_apply_once=lambda: chosen)
    attempted = []

    def advance(tick: int, revision: int, *, current_scope: SelectedMockScope | None = None) -> None:
        nonlocal chosen, scope
        clock = replace(scope.now, seconds=tick)
        scope = replace(current_scope or scope, now=clock)
        chosen = DetachedApplyOnceSelection(replace(GATE, now=clock, expected_revision=revision), scope)

    def invoke(checked: CheckedFinal) -> FakeReceipt:
        nonlocal chosen
        attempted.append(checked)
        assert checked.row.action == ONCE and checked.owner == ONCE.owner
        assert checked.revision == checked.row.marker_revision == 2 and checked.scope == scope
        result = endpoint.invoke(MockEnvelope(ONCE, scope.binding, checked.revision))
        if cut == "revoked-at-handoff":
            chosen = None
        if cut == "callback-raises":
            raise ValueError("the inert callback may have happened")
        return result

    try:
        assert (await fixture.reserve_detached_apply_once(ONCE))[0] is Result.PREPARED
        advance(10 if cut == "verified-clock-rollback" else 11, 1)
        allowance = await fixture.mark_detached_apply_once_for_final(ONCE, scope)
        if cut == "lost-mark-ack":
            assert allowance is None and fixture.snapshot() is None
            assert await fixture.mark_detached_apply_once_for_final(ONCE, scope) is None
        else:
            assert allowance is not None
            advance(12 if cut == "verified-clock-rollback" else 11, 2)
            if cut == "changed-before-verify":
                assert chosen is not None
                revised = replace(chosen.eligibility.selection, policy_revision=SELECTION.policy_revision + 1)
                chosen = replace(chosen, eligibility=replace(chosen.eligibility, selection=revised))
                assert not await fixture.verify_apply_once_final(allowance)
                assert fixture.consume_apply_once_for_admission_bound(allowance, ONCE, invoke) is None
            else:
                assert not await fixture.verify_final(allowance)
                assert await fixture.verify_apply_once_final(allowance)
                if cut == "expired-before-final":
                    advance(SELECTION.expires_at, 2)
                elif cut == "old-clock-before-final":
                    advance(10, 2)
                elif cut == "verified-clock-rollback":
                    # Above the historic MARK but below our exact byte verification.
                    advance(11, 2)
                elif cut == "transport-unknown":
                    advance(11, 2)  # Equality with the verified clock is allowed.
                elif cut == "source-revision":
                    foreign = replace(scope, binding=replace(scope.binding, source_revision=scope.binding.source_revision + 1))
                    advance(11, 2, current_scope=foreign)
                else:
                    advance(12, 2)  # Current check is not inferred from the historical MARK tick.
                result = fixture.consume_apply_once_for_admission_bound(allowance, ONCE, invoke)
                expected = {"exact": FakeReceipt.ACK, "transport-unknown": FakeReceipt.UNKNOWN}.get(cut)
                assert result is expected
                assert fixture.consume_apply_once_for_admission_bound(allowance, ONCE, invoke) is None
            assert fixture.snapshot() is not None and fixture.snapshot().revision == 2
            assert fixture.snapshot().rows == (allowance.row,)
            assert await fixture.mark_detached_apply_once_for_final(ONCE, scope) is None
        assert fixture._allowance is None and fixture._admission_witness is None and not fixture.busy
        assert endpoint.invocations == len(attempted) == int(cut in {
            "exact", "transport-unknown", "revoked-at-handoff", "callback-raises",
        })
        raw = await hass.async_add_executor_job(lease.path.read_bytes)
    finally:
        await fixture.close()
    assert _unpack_record(raw)[0] == enrollment.lineage and lease.path.read_bytes() == raw
    _, persisted = _unpack_record(raw)
    row, = persisted.rows
    assert row.phase is Phase.DISPATCH_RISK and row.admission is None and row.restore is None
    assert persisted.in_flight == {ONCE.owner.resource} and persisted.apply_once_claims == {KEY}
    assert not persisted.act_claims and not persisted.claims
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)


@pytest.mark.parametrize("kind", ["owner", "resource", "fence"])
async def test_malformed_nested_owner_never_mutates_or_submits(hass: HomeAssistant, tmp_path: Path, kind: str) -> None:
    lease, _ = await hass.async_add_executor_job(SnapshotFile.enroll_apply_once_pristine, tmp_path, STATE)
    match kind:
        case "owner":
            bad = replace(ONCE, owner=cast(Owner, None))
        case "resource":
            bad = replace(ONCE, owner=replace(ONCE.owner, resource=cast(ResourceKey, [])))
        case _:
            bad = replace(ONCE, owner=replace(ONCE.owner, fence=cast(Fence, None)))
    selected = replace(SELECTION, action=bad)
    gate = replace(GATE, selection=selected)
    scope = SelectedMockScope(SELECTION.binding, SELECTION.limits, gate.now)
    choice = DetachedApplyOnceSelection(gate, scope)

    cleaning = False

    async def no_worker(work: Callable[[], _T]) -> _T:
        assert cleaning, "malformed nested owner must not schedule persistence"
        return await hass.async_add_executor_job(work)

    fixture = DetachedPrepared(lease, STATE, no_worker, lambda: ELIGIBLE, select_apply_once=lambda: choice)
    try:
        assert FakeReservationStore(STATE, authority=AUTHORITY).reserve_apply_once(bad, gate) == (Result.DENIED, None)
        assert await fixture.reserve_detached_apply_once(bad) == (Result.DENIED, None)
        assert await fixture.mark_detached_apply_once(bad, scope) == (Result.DENIED, None)
        assert await fixture.mark_detached_apply_once_for_final(bad, scope) is None
        assert fixture.snapshot() == STATE
    finally:
        # The assertion above applies only before the normal fixture close.
        cleaning = True
        await fixture.close()
