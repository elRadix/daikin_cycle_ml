"""Existing detached V3 lease marks held Apply Once intent without arming dispatch."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

import pytest

from homeassistant.core import HomeAssistant
from tests.native_mock_journal import (
    FakeReservationStore,
    Fault,
    PersistStatus,
    Phase,
    Result,
    SelectedMockScope,
)
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile, _unpack_record
from tests.native_mock_prepared_async import DetachedApplyOnceSelection, DetachedPrepared
from tests.test_1087_nc0_apply_once_journal import GATE, KEY, ONCE, SELECTION, STATE
from tests.test_nc0_fake_reservation import ELIGIBLE

_T = TypeVar("_T")


@pytest.mark.parametrize("cut", ["exact", "expired", "reselected-grant", "reselected-manual", "scope-change", "known-refusal", "ack-lost", "late-revoke"])
async def test_live_v3_mark_preserves_claim_and_never_arms_final(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut: str,
) -> None:
    lease, enrollment = await hass.async_add_executor_job(SnapshotFile.enroll_apply_once_pristine, tmp_path, STATE)
    scope = SelectedMockScope(SELECTION.binding, SELECTION.limits, GATE.now)
    chosen: DetachedApplyOnceSelection | None = DetachedApplyOnceSelection(GATE, scope)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    writes = 0

    async def execute(work: Callable[[], _T]) -> _T:
        nonlocal writes
        writes += 1
        attempt = writes

        def run() -> _T:
            result = work()
            if attempt == 2 and cut == "late-revoke":
                loop.call_soon_threadsafe(started.set)
                assert release.wait(5)
            return result

        result = await hass.async_add_executor_job(run)
        if attempt == 2 and cut == "ack-lost":
            raise ValueError("the actual byte-worker result did not reach owner")
        return result

    fixture = DetachedPrepared(lease, STATE, execute, lambda: ELIGIBLE, select_apply_once=lambda: chosen)
    try:
        assert (await fixture.reserve_detached_apply_once(ONCE))[0] is Result.PREPARED
        before = fixture.snapshot()
        assert before is not None and before.revision == 1
        earlier, = before.rows
        assert earlier.apply_once_selection == SELECTION and earlier.phase is Phase.PREPARED
        before_bytes = await hass.async_add_executor_job(lease.path.read_bytes)
        now = replace(GATE.now, seconds=GATE.now.seconds + 1)
        if cut == "expired":
            now = replace(now, seconds=SELECTION.expires_at)
        renewed = replace(SELECTION, policy_revision=SELECTION.policy_revision + 1) if cut == "reselected-grant" else SELECTION
        if cut == "reselected-manual":
            renewed = replace(SELECTION, request=replace(SELECTION.request, manual_request_id="another-valid-request"))
        checked = replace(scope, now=now)
        if cut == "scope-change":
            checked = replace(checked, binding=replace(checked.binding, source_revision=checked.binding.source_revision + 1))
        chosen = DetachedApplyOnceSelection(replace(GATE, selection=renewed, now=now, expected_revision=1), checked)
        if cut == "known-refusal":
            original = SnapshotFile._replace

            def refuse(store: SnapshotFile, blob: bytes, fault: Fault) -> PersistStatus:
                assert fault is Fault.NONE
                return original(store, blob, Fault.BEFORE_COMMIT)

            monkeypatch.setattr(SnapshotFile, "_replace", refuse)
        if cut == "late-revoke":
            mark = asyncio.create_task(fixture.mark_detached_apply_once(ONCE, checked))
            try:
                await asyncio.wait_for(started.wait(), 5)
                assert fixture.busy
                assert await fixture.mark_detached_apply_once(ONCE, checked) == (Result.DENIED, None)
                chosen = None
            finally:
                release.set()
            result, marked = await mark
        else:
            result, marked = await fixture.mark_detached_apply_once(ONCE, checked)
        if cut in {"expired", "reselected-grant", "reselected-manual", "scope-change"}:
            assert (result, marked) == (Result.DENIED, None) and writes == 1
        elif cut == "known-refusal":
            assert (result, marked) == (Result.BEFORE_COMMIT_FAILURE, None) and writes == 2
        elif cut in {"ack-lost", "late-revoke"}:
            assert (result, marked) == (Result.UNKNOWN, None) and writes == 2
            assert fixture.snapshot() is None
            assert await fixture.mark_detached_apply_once(ONCE, checked) == (Result.UNKNOWN, None)
        else:
            assert result is Result.DISPATCH_RISK and marked is not None and writes == 2
            assert marked.marker_revision == 2 and marked.marker_scope == checked
            assert marked.apply_once_selection == SELECTION and marked.admission is None
            chosen = replace(chosen, eligibility=replace(chosen.eligibility, expected_revision=2))
            assert await fixture.mark_detached_apply_once(ONCE, checked) == (Result.EXISTING, marked)
        assert not fixture.busy and fixture._allowance is None
        assert await fixture.mark_for_final(ONCE, checked) is None
        raw = await hass.async_add_executor_job(lease.path.read_bytes)
        if cut in {"expired", "reselected-grant", "scope-change", "known-refusal"}:
            assert raw == before_bytes and fixture.snapshot() is before
    finally:
        await fixture.close()

    lineage, saved = _unpack_record(raw)
    row, = saved.rows
    risk = cut in {"exact", "ack-lost", "late-revoke"}
    assert lineage == enrollment.lineage and saved.revision == (2 if risk else 1)
    assert row.phase is (Phase.DISPATCH_RISK if risk else Phase.PREPARED)
    assert row.apply_once_selection == SELECTION and row.restore is None and row.admission is None
    assert saved.apply_once_claims == {KEY} and saved.in_flight == {ONCE.owner.resource}
    assert not saved.act_claims and not saved.claims
    cold = FakeReservationStore(saved)
    assert cold._handoff_permits == {}  # Exact historical rows do not become a live allowance.
    assert cold.record_outcome(ONCE, saved.revision, None) == (Result.DENIED, None)
    assert cold.record_correlated_outcome(ONCE, saved.revision, checked, None) == (Result.DENIED, None)
    assert cold.snapshot == saved
    assert SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ONCE.owner.resource, ONCE.action_id) is None
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)
