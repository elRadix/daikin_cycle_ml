"""Checked callback sees the existing live guard, not a stale marker or cold permit."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from homeassistant.core import HomeAssistant
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import FakeReceipt, MockEnvelope
from tests.native_mock_journal import Result, SelectedMockScope
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import CheckedFinal, DetachedPrepared
from tests.test_1087_native_mock_gateway_act import (
    ACT,
    ACT_BINDING,
    ACT_CONTEXT,
    ACT_EMPTY,
    ACT_LIMITS,
    ACT_REQUEST,
    NOW,
)
from tests.test_1087_native_mock_journal import BINDING, MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE


@pytest.mark.parametrize("cut", ["transport", "admission", "old-clock", "different-epoch", "wrong-revision"])
async def test_checked_ask_final_is_exact_current_scope_on_the_owned_live_marker(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    lease, enrollment = await hass.async_add_executor_job(SnapshotFile.enroll_scoped_pristine, tmp_path, BASE)
    gate, scope = replace(ELIGIBLE, expires_at=MARK.now + 3), MARK_SCOPE
    endpoint = IndependentMockEndpoint(BINDING, "checked-ask-final", lambda: scope.now)
    source = EndpointJournalSource(endpoint)
    driver = DetachedPrepared(lease, BASE, hass.async_add_executor_job, lambda: gate, lambda: scope, source=source)
    counted: list[CheckedFinal] = []
    try:
        assert (await driver.reserve(ACTION))[0] is Result.PREPARED
        gate = replace(gate, expected_revision=1)
        allowance = await driver.mark_for_final(ACTION, MARK_SCOPE)
        assert allowance is not None
        gate = replace(gate, expected_revision=2)
        assert await driver.verify_final(allowance)
        now = MARK.now + (-1 if cut == "old-clock" else 1)
        gate = replace(gate, now=now, expected_revision=3 if cut == "wrong-revision" else 2)
        scope = replace(scope, now=replace(scope.now, seconds=now,
                                         epoch="wrong-epoch" if cut == "different-epoch" else scope.now.epoch))

        def invoke(checked: CheckedFinal) -> FakeReceipt:
            counted.append(checked)
            assert checked.row is allowance.row and checked.owner == ACTION.owner
            assert checked.revision == checked.row.marker_revision == 2
            assert checked.scope == scope and checked.scope.now.seconds == now
            assert checked.scope.now != MARK_SCOPE.now and driver.busy
            return endpoint.invoke(MockEnvelope(ACTION, checked.scope.binding, checked.revision))

        if cut == "transport":
            assert driver.consume_final_bound(allowance, ACTION, invoke) is FakeReceipt.ACK
        else:
            receipt, witness = driver.consume_for_admission_bound(allowance, ACTION, invoke)
            if cut == "admission":
                assert receipt is FakeReceipt.ACK and witness is not None
                event = source.select_admission(ACTION, BINDING, 2)
                assert event is not None and event.observed == scope.now
                assert (await driver.record_detached_admission(witness, event))[0] is Result.ADMITTED
            else:
                assert receipt is None and witness is None
        assert endpoint.invocations == len(counted) == int(cut in {"transport", "admission"})
        assert driver.consume_final_bound(allowance, ACTION, lambda _: pytest.fail("spent callback")) is None
    finally:
        await driver.close()
    assert SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ACTION.owner.resource, ACTION.action_id) is not None


@pytest.mark.parametrize("advance", [False, True])
async def test_checked_act_final_preserves_separate_claim_and_reselected_clock(
    hass: HomeAssistant, tmp_path: Path, advance: bool,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, ACT_EMPTY)
    chosen = DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 0)
    endpoint = IndependentMockEndpoint(ACT_BINDING, "checked-act-final", lambda: chosen.current.now)
    source = EndpointJournalSource(endpoint)
    driver = DetachedPrepared(lease, ACT_EMPTY, hass.async_add_executor_job, lambda: ELIGIBLE,
                              source=source, select_act=lambda: chosen)
    try:
        assert (await driver.reserve_detached_act(ACT_REQUEST))[0] is Result.PREPARED
        chosen = replace(chosen, expected_revision=1)
        allowance = await driver.mark_detached_act_for_final(ACT_REQUEST, SelectedMockScope(ACT_BINDING, ACT_LIMITS, NOW))
        assert allowance is not None
        chosen = replace(chosen, expected_revision=2)
        assert await driver.verify_act_final(allowance)
        later = replace(NOW, seconds=NOW.seconds + int(advance))
        chosen = replace(chosen, current=replace(ACT_CONTEXT, now=later))

        def invoke(checked: CheckedFinal) -> FakeReceipt:
            assert checked.row is allowance.row and checked.row.action.act_key == ACT.act_key
            assert checked.row.action.nonce is None and checked.owner == ACT.owner
            assert checked.revision == checked.row.marker_revision == 2
            assert checked.scope == SelectedMockScope(ACT_BINDING, ACT_LIMITS, later)
            return endpoint.invoke(MockEnvelope(ACT, checked.scope.binding, checked.revision))

        receipt, witness = driver.consume_act_for_admission_bound(allowance, ACT_REQUEST, invoke)
        assert receipt is FakeReceipt.ACK and witness is not None
        event = source.select_admission(ACT, ACT_BINDING, 2)
        assert event is not None and event.observed == later
        outcome, _ = await driver.record_detached_act_admission(witness, event)
        # The existing Act settlement separately requires exact marker-scope
        # agreement; a checked later callback cannot upgrade that result.
        assert outcome is (Result.UNKNOWN if advance else Result.ADMITTED)
        assert driver.consume_act_for_admission_bound(allowance, ACT_REQUEST, lambda _: pytest.fail("spent Act")) == (None, None)
        assert endpoint.invocations == 1
    finally:
        await driver.close()
