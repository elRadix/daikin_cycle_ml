"""One independently authorized Apply Once call at the existing inert FINAL gate."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeVar, cast

import pytest

from homeassistant.core import HomeAssistant
from tests.native_mock_apply_once_policy import (
    ApplyOnceKey,
    ApplyOnceRequest,
    SelectedApplyOnceGrant,
)
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, MockActBudget
from tests.native_mock_gateway_async import (
    MockApplyOnceContext,
    MockApplyOnceRequest,
    run_detached_mock_apply_once,
    select_mock_apply_once,
)
from tests.native_mock_journal import ActClaimKey, Action, Owner, Phase
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile, _unpack_record
from tests.native_mock_prepared_async import (
    ApplyOnceFinalAllowance,
    DetachedApplyOnceSelection,
    DetachedPrepared,
)
from tests.test_1087_native_mock_gateway_integration import (
    ACTION,
    BINDING,
    CAPABILITY,
    CONTEXT,
    EMPTY,
    FACTS,
    ISSUED,
    NOW,
    OBSERVED,
    PROPOSAL,
)

_T = TypeVar("_T")


def _make(tick: int) -> tuple[MockApplyOnceRequest, MockApplyOnceContext]:
    key = ApplyOnceKey("fixture-issuer", "once-A")
    action = replace(ACTION, nonce=None, apply_once_key=key)
    manual = ApplyOnceRequest(PROPOSAL, "manual-A")
    grant = SelectedApplyOnceGrant(1, manual, key, CAPABILITY, FACTS.principal_scope, FACTS.feature,
                                  FACTS.policy_revision, ISSUED, 10)
    common = replace(CONTEXT, action=action, grant=None, replay=None, now=replace(NOW, seconds=tick), expires_at=19)
    reserve = MockActBudget(action, FACTS.policy_revision, OBSERVED, 20, 10, 2, 4)
    return MockApplyOnceRequest(action, manual, grant), MockApplyOnceContext(common, grant, reserve)


@pytest.mark.parametrize("cut", [  # type: ignore[untyped-decorator]
    "exact", "transport-unknown", "deadline", "ask-claim", "act-claim", "nested-owner",
    "wrong-manual", "wrong-grant", "forged-selected-action", "late-deadline", "late-reserve",
    "late-wrapper-grant-substitution", "wrapper-clock-substitution", "split-manual", "split-proposal-window",
])
async def test_common_apply_once_gateway_only_spends_exact_current_one_shot(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut: str,
) -> None:
    tick = 19 if cut == "deadline" else 18
    raw, wrapper_current = _make(tick)
    issued, issued_current = _make(tick)
    assert raw is not issued and raw.grant is not issued.grant and wrapper_current is not issued_current
    exact_raw, exact_wrapper, exact_issued = raw, wrapper_current, issued_current
    if cut == "ask-claim":
        raw = replace(raw, action=replace(raw.action, nonce=ACTION.nonce))
    elif cut == "act-claim":
        key = ActClaimKey(ACTION.owner.resource, ACTION.action_id)
        raw = replace(raw, action=replace(raw.action, act_key=key))
    elif cut == "nested-owner":
        malformed = replace(raw.action, owner=cast(Owner, None))
        raw = replace(raw, action=malformed)
        wrapper_current = replace(wrapper_current, common=replace(wrapper_current.common, action=malformed))
    elif cut == "wrong-manual":
        raw = replace(raw, request=replace(raw.request, manual_request_id="substituted-manual"))
    elif cut == "wrong-grant":
        wrapper_current = replace(wrapper_current, grant=replace(wrapper_current.grant,
                                                                key=ApplyOnceKey("fixture-issuer", "different")))
    elif cut == "forged-selected-action":
        class _EqualAction:
            def __eq__(self, _other: object) -> bool:
                return True

        hostile = replace(wrapper_current.common, action=cast(Action, _EqualAction()))
        wrapper_current = replace(wrapper_current, common=hostile)
    elif cut in {"split-manual", "split-proposal-window"}:
        if cut == "split-manual":
            manual = replace(raw.request, manual_request_id="different-but-valid")
        else:
            intent = replace(raw.request.intent, issued=replace(raw.request.intent.issued, seconds=8), ttl_s=12)
            manual = replace(raw.request, intent=intent)
            wrapper_current = replace(wrapper_current, common=replace(wrapper_current.common, proposal=intent))
        grant = replace(raw.grant, request=manual)
        raw = replace(raw, request=manual, grant=grant)
        wrapper_current = replace(wrapper_current, grant=grant)
        declared = select_mock_apply_once(raw, wrapper_current, 0)
        selected = select_mock_apply_once(issued, issued_current, 0)
        assert declared is not None and selected is not None and raw.request != issued.request
        assert declared.scope == selected.scope and declared.eligibility.selection.action == selected.eligibility.selection.action
        assert declared.eligibility.selection.proposal_expires_at == selected.eligibility.selection.proposal_expires_at
    lease, enrollment = await hass.async_add_executor_job(SnapshotFile.enroll_apply_once_pristine, tmp_path, EMPTY)
    original_bytes = await hass.async_add_executor_job(lease.path.read_bytes)
    endpoint = IndependentMockEndpoint(BINDING, "joined-apply-once", lambda: issued_current.common.now,
                                       lose_transport_ack=cut == "transport-unknown")
    source = EndpointJournalSource(endpoint)
    submissions = 0

    async def execute(work: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        return await hass.async_add_executor_job(work)

    def independently_selected() -> DetachedApplyOnceSelection | None:
        durable = fixture.snapshot()
        return None if durable is None else select_mock_apply_once(issued, issued_current, durable.revision)

    fixture = DetachedPrepared(lease, EMPTY, execute, lambda: pytest.fail("no borrowed Ask gate"),
                               source=source, select_apply_once=independently_selected)
    actual_verify = fixture.verify_apply_once_final
    late = cut in {"late-deadline", "late-reserve", "late-wrapper-grant-substitution", "wrapper-clock-substitution"}

    async def verify_and_change(allowance: ApplyOnceFinalAllowance) -> bool:
        nonlocal issued_current, wrapper_current
        assert await actual_verify(allowance)
        if cut == "late-deadline":
            expired = replace(issued_current.common, now=replace(NOW, seconds=19))
            issued_current = replace(issued_current, common=expired)
            wrapper_current = replace(wrapper_current, common=expired)
        elif cut == "late-reserve":
            depleted = replace(issued_current.reserve, available=5)
            issued_current = replace(issued_current, reserve=depleted)
            wrapper_current = replace(wrapper_current, reserve=depleted)
        elif cut == "late-wrapper-grant-substitution":
            selected = select_mock_apply_once(issued, issued_current, 2)
            assert selected is not None and selected.scope.now == exact_issued.common.now
            wrapper_current = replace(wrapper_current, grant=replace(
                wrapper_current.grant, key=ApplyOnceKey("fixture-issuer", "substituted-after-mark"),
            ))
            assert select_mock_apply_once(issued, issued_current, 2) == selected
        else:
            changed = replace(wrapper_current.common, now=replace(NOW, seconds=17))
            wrapper_current = replace(wrapper_current, common=changed)
        return True

    if late:
        monkeypatch.setattr(fixture, "verify_apply_once_final", verify_and_change)

    try:
        status = await run_detached_mock_apply_once(raw, fixture, lambda: wrapper_current, source)
        calls = int(cut in {"exact", "transport-unknown"})
        if calls or late:
            assert status is (GatewayStatus.MOCK_ADMISSION_RECORDED if calls else GatewayStatus.HANDOFF_OUTCOME_UNKNOWN)
            assert submissions == 3 + calls
            marked = fixture.snapshot()
            assert marked is not None and marked.revision == 2 + calls and len(marked.rows) == 1
            row, = marked.rows
            assert row.phase is (Phase.ADMITTED if calls else Phase.DISPATCH_RISK)
            assert row.marker_revision == 2 and row.restore is None and row.confirmed_sequence is None
            assert row.apply_once_selection is not None and row.expires_at == 19
            assert marked.apply_once_claims == {raw.action.apply_once_key}
            assert not marked.claims and not marked.act_claims
            assert marked.in_flight == {ACTION.owner.resource}
            event = source.select_admission(raw.action, BINDING, 2)
            assert row.admission == event and (event is not None) == bool(calls)
            if event is not None:
                assert event.observed.seconds == 18
            previous = await hass.async_add_executor_job(lease.path.read_bytes)
            wrapper_current, issued_current = exact_wrapper, exact_issued
            assert await run_detached_mock_apply_once(exact_raw, fixture, lambda: wrapper_current, source) is (
                GatewayStatus.EXISTING
            )
            assert await hass.async_add_executor_job(lease.path.read_bytes) == previous
            assert submissions == 3 + calls
        else:
            assert status is GatewayStatus.DENIED and submissions == 0
            assert fixture.snapshot() == EMPTY
            previous = await hass.async_add_executor_job(lease.path.read_bytes)
            assert previous == original_bytes
        assert endpoint.invocations == calls and not fixture.busy
        assert fixture._allowance is None and fixture._admission_witness is None
    finally:
        await fixture.close()
    assert _unpack_record(previous)[0] == enrollment.lineage and lease.path.read_bytes() == previous
    assert SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ACTION.owner.resource, ACTION.action_id) is None
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)
