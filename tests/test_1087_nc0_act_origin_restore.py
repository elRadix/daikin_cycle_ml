"""One independently authorized Act-origin restore through the existing offline fixture."""

import asyncio
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_detached_restore import DetachedRestoreSelection, SelectedRestoreReserve
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, MockEnvelope, MockRestoreContext
from tests.native_mock_journal import Phase, RestorePhase, RestoreRequest, Result, SelectedRestore
from tests.native_mock_journal_file import SnapshotFile
from tests.test_1087_native_mock_gateway_act import (
    ACT,
    ACT_BACKEND,
    ACT_BINDING,
    ACT_CONTEXT,
    ACT_EMPTY,
    ACT_KEY,
    ACT_REQUEST,
    NOW,
    _act_scope,
)
from tests.test_nc0_fake_reservation import ELIGIBLE

from homeassistant.core import HomeAssistant
from tests import native_mock_prepared_async as detached
from tests.native_mock_gateway_async import (
    run_detached_mock_restore_admission,
    settle_detached_mock_restore,
)
from tests.native_mock_prepared_async import DetachedActObservation, DetachedPrepared


@pytest.mark.parametrize("cut", ["exact", "newer-different", "route", "policy", "generation", "reopen", "newer-during-mark-ack"])
async def test_act_origin_uses_only_the_existing_separately_authorized_restore(
    hass: HomeAssistant, tmp_path: Path, cut: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, ACT_EMPTY)
    clock = [NOW]
    endpoint = IndependentMockEndpoint(ACT_BINDING, "act-origin-typed-restore", lambda: clock[0])
    source = EndpointJournalSource(endpoint)
    act: list[DetachedActSelection | None] = [DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 0)]
    observation: list[DetachedActObservation | None] = [None]
    restore: list[DetachedRestoreSelection | None] = [None]

    def _fixture(store, snapshot):
        return DetachedPrepared(
            store, snapshot, hass.async_add_executor_job, lambda: ELIGIBLE, source=source,
            select_act=lambda: act[0], select_act_observation=lambda: observation[0], select_restore=lambda: restore[0],
        )

    fixture = _fixture(lease, ACT_EMPTY)

    def at(seconds):
        scope = _act_scope(seconds)
        clock[0] = scope.now
        return scope

    def observe(event, envelope, value, seconds):
        at(seconds)
        endpoint_event = endpoint.select_admission(envelope)
        assert endpoint_event is not None
        observed = endpoint.observe(endpoint_event, value)
        assert observed is not None
        exact = source.select_readback(event, observed.sequence)
        assert exact is not None
        return exact

    request = RestoreRequest(ACT, "restore-of-act", "distinct-restore-nonce", ACT.original)
    original = MockEnvelope(ACT, ACT_BINDING, 2)
    try:
        assert (await fixture.reserve_detached_act(ACT_REQUEST))[0] is Result.PREPARED
        act[0] = DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 1)
        allowance = await fixture.mark_detached_act_for_final(ACT_REQUEST, _act_scope(NOW.seconds))
        assert allowance is not None
        act[0] = DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, 2)
        assert await fixture.verify_act_final(allowance)
        _, witness = fixture.consume_act_for_admission(allowance, ACT_REQUEST, lambda _: endpoint.invoke(original))
        assert witness is not None
        admission = source.select_admission(ACT, ACT_BINDING, 2)
        assert admission is not None
        result, admitted = await fixture.record_detached_act_admission(witness, admission)
        assert result is Result.ADMITTED and admitted is not None and endpoint.invocations == 1

        # Act authorization has expired. Later evidence is observational only.
        act[0] = None
        reading = observe(admission, original, ACT.wanted, 21)
        observation[0] = DetachedActObservation(
            ACT, ACT.owner, _act_scope(21), 3, replace(ACT_BACKEND, observed=clock[0]), 3, reading,
        )
        result, confirmed = await fixture.confirm_detached_act(admitted, reading)
        assert result is Result.CONFIRMED and confirmed is not None
        assert confirmed.confirmed_at is not None and confirmed.confirmed_sequence is not None

        # A confirmed fact alone cannot create a restore. Then select a
        # separate permit and independently earmarked current reserve.
        assert await fixture.prepare_detached_restore(confirmed, request) == (Result.DENIED, None)
        held = observe(admission, original, ACT.wanted, 22)
        scope = _act_scope(22)
        permit = SelectedRestore(request, scope, 4, 33, "independent-act-origin-restore")
        earmark = SelectedRestoreReserve(
            request, permit.permit_id, ACT_BINDING, admission.admission_id,
            confirmed.confirmed_sequence, confirmed.confirmed_at, 1, 1, clock[0], 5, 3, 2, True,
        )
        restore[0] = DetachedRestoreSelection(
            permit, held, ACT.owner, replace(ACT_BACKEND, observed=clock[0]), 5, 1, 1, earmark,
        )

        def latest_restore():
            selected = restore[0]
            state = fixture.snapshot()
            assert selected is not None and state is not None and selected.reserve is not None
            if state.revision in (5, 6) and selected.current_revision != state.revision:
                seconds = 18 + state.revision
                value = ACT.original if cut == "newer-different" and state.revision == 6 else ACT.wanted
                newest = observe(admission, original, value, seconds)
                current_scope = _act_scope(seconds)
                renewed = replace(selected.reserve, observed=clock[0], budget_revision=state.revision)
                backend = replace(selected.backend, observed=clock[0])
                owner = selected.current_owner
                policy = selected.policy_revision
                if state.revision == 6:
                    if cut == "route":
                        bound = replace(ACT_BINDING, endpoint=replace(ACT_BINDING.endpoint, channel="different-channel"))
                        current_scope = replace(current_scope, binding=bound)
                        backend = replace(backend, binding=bound)
                    elif cut == "generation":
                        owner = replace(ACT.owner, fence=replace(ACT.owner.fence, generation=40))
                    elif cut == "policy":
                        policy += 1
                        renewed = replace(renewed, policy_revision=policy)
                restore[0] = replace(
                    selected, scope=current_scope, held=newest, reserve=renewed, backend=backend,
                    current_owner=owner, policy_revision=policy, budget_revision=state.revision,
                    current_revision=state.revision,
                )
            assert restore[0] is not None
            return restore[0]

        def current_restore():
            selected = latest_restore()
            assert selected.current_scope is not None
            return MockRestoreContext(
                selected.permit, selected.current_scope, selected.held, selected.backend, selected.backend_max_age_s,
            )

        if cut == "reopen":
            await fixture.close()
            reopened, state = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
            fixture = _fixture(reopened, state)
            assert await fixture.prepare_detached_restore(confirmed, request) == (Result.UNKNOWN, None)
        else:
            monkey = fixture._select_restore
            fixture._select_restore = latest_restore
            try:
                if cut == "newer-during-mark-ack":
                    loop = asyncio.get_running_loop()
                    persisted = asyncio.Event()
                    release_worker = Event()
                    save = detached._save_transition

                    def delayed_ack(storage, driver, plan):
                        receipt = save(storage, driver, plan)
                        if plan.row.restore is not None and plan.row.restore.phase is RestorePhase.RISK:
                            loop.call_soon_threadsafe(persisted.set)
                            assert release_worker.wait(5)
                        return receipt

                    monkeypatch.setattr(detached, "_save_transition", delayed_ack)
                    attempt = asyncio.create_task(
                        run_detached_mock_restore_admission(confirmed, request, fixture, current_restore, source),
                    )
                    try:
                        await asyncio.wait_for(persisted.wait(), 5)
                        selected = restore[0]
                        assert selected is not None and selected.held is not None
                        newer = observe(admission, original, ACT.original, 23)
                        assert newer.sequence > selected.held.sequence and newer.observed == selected.held.observed
                        # Only the newest selected held reading changes.
                        restore[0] = replace(selected, held=newer)
                    finally:
                        release_worker.set()
                        restored = await attempt
                else:
                    restored = await run_detached_mock_restore_admission(confirmed, request, fixture, current_restore, source)
                if cut == "exact":
                    assert restored.status is GatewayStatus.MOCK_ADMISSION_RECORDED and restored.admitted is not None
                    retained = restored.admitted.restore
                    assert retained is not None and retained.event is not None and retained.mark_revision == 6
                    assert retained.event.action.wanted == ACT.original and retained.event.action.act_key is None
                    assert retained.event.action.nonce == request.nonce and retained.event.admission_id != admission.admission_id
                    followup = observe(
                        retained.event, MockEnvelope(retained.action, ACT_BINDING, retained.mark_revision), ACT.original, 25,
                    )
                    selected = latest_restore()
                    scope = _act_scope(25)
                    assert selected.reserve is not None
                    renewed = replace(selected.reserve, observed=clock[0], budget_revision=7)
                    restore[0] = replace(selected, scope=scope, held=followup, reserve=renewed,
                                         backend=replace(selected.backend, observed=clock[0]),
                                         budget_revision=7, current_revision=7)
                    assert (await settle_detached_mock_restore(restored, followup.sequence, fixture, source))[0] is Result.RELEASED
                else:
                    expected = (
                        GatewayStatus.MARKER_UNKNOWN if cut == "newer-during-mark-ack"
                        else GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
                    )
                    assert restored.status is expected and restored.admitted is None
            finally:
                fixture._select_restore = monkey
        after = fixture.snapshot()
        assert (after is None) is (cut == "newer-during-mark-ack")
    finally:
        await fixture.close()
    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        if after is not None:
            assert recovered == after
        assert recovered.act_claims == {ACT_KEY}
        (row,) = recovered.rows
        assert row.phase is Phase.CONFIRMED and row.confirmed_at == confirmed.confirmed_at
        if cut == "exact":
            assert row.restore is not None and row.restore.phase is RestorePhase.RELEASED
            assert not recovered.in_flight and recovered.claims == {request.nonce} and endpoint.invocations == 2
        else:
            assert recovered.in_flight == {ACT.owner.resource} and endpoint.invocations == 1
            if cut == "reopen":
                assert row.restore is None and not recovered.claims
            else:
                assert row.restore is not None and row.restore.phase is RestorePhase.RISK and row.restore.event is None
                assert recovered.claims == {request.nonce}
    finally:
        await hass.async_add_executor_job(reopened.close)
