"""Synthetic DHW lifecycle over a real offline HA executor and scoped file lease."""

import asyncio
import json
from dataclasses import replace
from datetime import datetime
from functools import partial
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine.native_backend_contract import Writers
from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    CommitDisposition,
)
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, callback
from tests import native_mock_prepared_async as detached
from tests.native_mock_detached_restore import DetachedRestoreSelection, SelectedRestoreReserve
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_entry_session import MockEntryPolicy, MockEntrySession
from tests.native_mock_gateway import GatewayStatus, MockEnvelope, MockRestoreContext
from tests.native_mock_gateway_async import (
    run_detached_mock_apply_once,
    run_detached_mock_restore_admission,
    select_mock_apply_once,
    settle_detached_mock_restore,
)
from tests.native_mock_journal import (
    FakeReservationStore,
    FixtureAuthority,
    Phase,
    RestoreRequest,
    Result,
    SelectedMockScope,
    SelectedRestore,
)
from tests.native_mock_journal_file import (
    AuditReason,
    FixtureUnavailable,
    SnapshotFile,
    _json,
    _unpack_record,
)
from tests.native_mock_prepared_async import DetachedObservation, DetachedPrepared
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
from tests.test_1087_native_mock_gateway_integration import BACKEND, BINDING, EMPTY, LIMITS, NOW
from tests.test_1087_nc0_apply_once_gateway import _make
from tests.test_1087_nc0_selected_gateway import _route

REASONS = (
    None, AuditReason.PREPARED, AuditReason.POSSIBLE_SEND, AuditReason.AWAITING_READBACK,
    AuditReason.HELD, AuditReason.RESTORE_PREPARED, AuditReason.POSSIBLE_RESTORE,
    AuditReason.AWAITING_ORIGINAL, AuditReason.RELEASE_RECORDED,
)


CLOCK_CHANGES = {
    "spring-forward": ("2026-03-29 00:59:59+00:00", "2026-03-29 01:00:00+00:00"),
    "fall-back": ("2026-10-25 00:59:59+00:00", "2026-10-25 01:00:00+00:00"),
    "wall-rewind": ("2026-11-02 12:00:00+00:00", "2026-10-01 10:00:00+00:00"),
}
LIFECYCLE = ("reload", "unload", "disable", "remove", "stop-event", "pause")


@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize(("fault", "step"), [
    *((kind, 0) for kind in CLOCK_CHANGES),
    *((kind, revision) for kind in LIFECYCLE for revision in range(1, 9)),
    *((kind, revision) for kind in ("refused", "lost-ack", "fenced") for revision in range(1, 9)),
    ("exact", 0), ("unknown-transport", 0), ("superseded", 0), ("takeover", 0),
    ("reserve-lost", 0), ("wrong-cause", 0), ("wrong-original", 0), ("owner-changed", 0),
])
async def test_apply_once_recovery_matrix(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str, step: int,
    request: pytest.FixtureRequest,
) -> None:
    # The fixture owns the binding. Production never registers these callbacks.
    # Exercise the core stop event separately from config-entry unload.
    # HA does not normally unload an entry again after firing core shutdown.
    entry = None
    if fault in LIFECYCLE and fault != "stop-event":
        Path(hass.config.path(".storage")).mkdir(exist_ok=True)
        entry = await _install(hass, "nc0_lifecycle")
    wall = request.getfixturevalue("freezer") if fault in CLOCK_CHANGES else None
    if wall is not None:
        wall.move_to(CLOCK_CHANGES[fault][0])
    session = MockEntrySession()
    owner_id = entry.entry_id if entry is not None else "fixture"
    raw, wrapper = _make(18)
    selected, context = _make(18)
    expected = select_mock_apply_once(selected, context, 0)
    assert expected is not None
    action = raw.action
    clock = context.common.now
    lease, enrollment = await hass.async_add_executor_job(SnapshotFile.enroll_apply_once_pristine, tmp_path, EMPTY)
    endpoint = IndependentMockEndpoint(BINDING, "once-recovery", lambda: clock,
                                       lose_transport_ack=fault == "unknown-transport")
    source = EndpointJournalSource(endpoint)
    observation = restore = None
    loop = asyncio.get_running_loop()
    save = detached._save_transition
    attempts = []
    interrupted = []
    route = replace(_route(wrapper, wrapper.common, wrapper.reserve), max_age_s=10)
    services = []

    @callback
    def capture(event):
        services.append(event.data)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, capture)

    def persist(storage, driver, plan):
        revision = plan.after.revision
        attempts.append(revision)
        if revision == step and fault == "refused":
            return detached.ByteReplaceResult(CommitDisposition.BEFORE_COMMIT_FAILURE, True)
        result = save(storage, driver, plan)
        if revision == step:
            assert result.disposition is CommitDisposition.ACKED
            if fault == "lost-ack":
                return detached.ByteReplaceResult(CommitDisposition.UNKNOWN, False)
            # Queue the stop on the owning loop before the executor returns.
            if fault == "fenced":
                loop.call_soon_threadsafe(journal.fence)
        return result

    monkeypatch.setattr(detached, "_save_transition", persist)

    def select_once():
        state = journal.snapshot()
        return None if state is None or context is None else select_mock_apply_once(selected, context, state.revision)

    def observe(event, value, tick):
        nonlocal clock
        clock = replace(NOW, seconds=tick)
        admission = endpoint.select_admission(MockEnvelope(event.action, BINDING, event.marker_revision))
        assert admission is not None
        sample = endpoint.observe(admission, value)
        assert sample is not None
        reading = source.select_latest_readback(event)
        assert reading is not None and reading.sequence == sample.sequence
        return reading

    def current_restore():
        nonlocal restore
        state = journal.snapshot()
        if state is None or restore is None:
            return None
        revision = state.revision
        if revision in (5, 6) and restore.current_revision != revision:
            held = observe(state.rows[0].admission, action.wanted, 17 + revision)
            budget = replace(restore.reserve, observed=clock, budget_revision=revision)
            backend = replace(BACKEND, observed=clock)
            if revision == 6 and fault == "takeover":
                backend = replace(backend, writers=Writers.EXTERNAL_OWNER)
            if revision == 6 and fault == "reserve-lost":
                budget = replace(budget, protected_ticks=1)
            restore = replace(restore, scope=replace(restore.current_scope, now=clock), held=held,
                              backend=backend, reserve=budget, budget_revision=revision, current_revision=revision)
        return restore

    def restore_context():
        live = current_restore()
        assert live is not None
        return MockRestoreContext(live.permit, live.current_scope, live.held, live.backend, live.backend_max_age_s)

    @callback
    def stop(_event=None):
        session.retire(owner_id)

    async def execute(work):
        result = await hass.async_add_executor_job(work)
        # Withhold the worker ACK while HA retires the current owner. The bytes
        # are already durable. No new or old caller may spend the live grant.
        if fault not in LIFECYCLE or interrupted or not attempts or attempts[-1] != step:
            return result
        interrupted.append(step)
        before = await hass.async_add_executor_job(lease.path.read_bytes)
        assert _unpack_record(before)[1].revision == step
        assert journal.busy
        manager = hass.config_entries
        if fault == "disable":
            assert await manager.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
            assert entry.state is ConfigEntryState.NOT_LOADED
        elif fault == "remove":
            assert await manager.async_remove(entry.entry_id) == {"require_restart": False}
            assert manager.async_get_entry(entry.entry_id) is None
        elif fault == "reload":
            prior = entry.runtime_data
            assert await manager.async_reload(entry.entry_id)
            assert entry.runtime_data is not prior
        elif fault == "unload":
            assert await manager.async_unload(entry.entry_id)
        elif fault == "stop-event":
            hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
            await asyncio.sleep(0)
        else:
            assert fault == "pause"
            session.pause()
            assert session.status(owner_id)["paused"]
        assert journal.snapshot() is None
        assert await session.run(owner_id, BINDING, raw, lambda: route) is GatewayStatus.DENIED
        assert await hass.async_add_executor_job(lease.path.read_bytes) == before
        return result

    journal = DetachedPrepared(
        lease, EMPTY, execute, lambda: pytest.fail("borrowed Ask authority"),
        source=source, select_apply_once=select_once, select_apply_once_observation=lambda: observation,
        select_restore=current_restore,
    )
    facts = wrapper.common.facts
    policy = MockEntryPolicy(owner_id, BINDING, facts.policy_revision, facts.configured_mode)
    assert session.attach(owner_id, policy, journal, source)
    if entry is not None:
        entry.async_on_unload(stop)
    unsub_stop = hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, stop)
    inspect = partial(SnapshotFile.inspect_audit, tmp_path, enrollment, action, BINDING, 1_800_000_000,
                      apply_once=expected.eligibility.selection)

    async def exercise():
        nonlocal observation, restore, context
        status = await session.run(owner_id, BINDING, raw, lambda: route)
        if 1 <= step <= 3:
            assert status is not GatewayStatus.MOCK_ADMISSION_RECORDED
            return
        assert status is GatewayStatus.MOCK_ADMISSION_RECORDED
        if wall is not None:
            zone = ZoneInfo("Europe/Brussels")
            before_jump = datetime.now(zone)
            wall.move_to(CLOCK_CHANGES[fault][1])
            after_jump = datetime.now(zone)
            if fault == "wall-rewind":
                assert after_jump.timestamp() < before_jump.timestamp()
            else:
                assert after_jump.utcoffset() != before_jump.utcoffset()
            assert clock == wrapper.common.now and endpoint.invocations == 1
        assert await session.run(owner_id, BINDING, raw, lambda: route) is GatewayStatus.EXISTING
        admitted, = journal.snapshot().rows
        assert admitted.phase is Phase.ADMITTED and admitted.confirmed_at is None
        assert admitted.apply_once_selection == expected.eligibility.selection
        event = admitted.admission
        assert event == source.select_admission(action, BINDING, 2)
        context = None  # The expired command grant cannot be reused for observation or restore.
        reading = observe(event, action.wanted, 20)
        observation = DetachedObservation(action, action.owner, SelectedMockScope(BINDING, LIMITS, clock), 3,
                                          replace(BACKEND, observed=clock), 5, reading)
        if fault == "owner-changed":
            observation = replace(observation, current_owner=replace(action.owner, principal_scope="sibling"))
        if fault == "superseded":
            observe(event, action.original, 20)  # Keep a stale selector at the same tick.
        if fault == "wrong-cause":
            reading = replace(reading, admission_id="other")
            observation = replace(observation, latest_reading=reading)
        assert await journal.confirm_detached(admitted, reading) == (Result.UNKNOWN, None)
        assert await journal.confirm_detached_act(admitted, reading) == (Result.UNKNOWN, None)
        result, confirmed = await journal.confirm_detached_apply_once(admitted, reading)
        assert await journal.confirm_detached_apply_once(admitted, reading) == (Result.UNKNOWN, None)
        if step == 4 or fault in {"owner-changed", "superseded", "wrong-cause"}:
            assert (result, confirmed) == (Result.UNKNOWN, None)
            return
        assert result is Result.CONFIRMED and confirmed.confirmed_sequence == reading.sequence
        request = RestoreRequest(action, "undo-once", "separate-nonce", action.original)
        assert await journal.prepare_detached_restore(confirmed, request) == (Result.DENIED, None)
        held = observe(event, action.wanted, 21)
        permit = SelectedRestore(request, SelectedMockScope(BINDING, LIMITS, clock), 4, 33, "undo-permit")
        reserve = SelectedRestoreReserve(request, permit.permit_id, BINDING, event.admission_id,
                                         confirmed.confirmed_sequence, confirmed.confirmed_at, 1, 4, clock, 5, 3, 2, True)
        restore = DetachedRestoreSelection(permit, held, action.owner, replace(BACKEND, observed=clock), 5, 1, 4, reserve)
        outcome = await run_detached_mock_restore_admission(confirmed, request, journal, restore_context, source)
        if 5 <= step <= 7 or fault in {"takeover", "reserve-lost"}:
            assert outcome.admitted is None and outcome.status is not GatewayStatus.MOCK_ADMISSION_RECORDED
            return
        assert outcome.status is GatewayStatus.MOCK_ADMISSION_RECORDED
        saved = outcome.admitted.restore
        assert saved.action.wanted == action.original and saved.action.apply_once_key is None
        value = action.wanted if fault == "wrong-original" else action.original
        later = observe(saved.event, value, 24)
        restore = replace(restore, scope=replace(restore.scope, now=clock), held=later,
                          backend=replace(BACKEND, observed=clock), current_revision=7, budget_revision=7,
                          reserve=replace(restore.reserve, observed=clock, budget_revision=7))
        result, released = await settle_detached_mock_restore(outcome, later.sequence, journal, source)
        assert await settle_detached_mock_restore(outcome, later.sequence, journal, source) == (Result.UNKNOWN, None)
        if step == 8 or fault == "wrong-original":
            assert (result, released) == (Result.UNKNOWN, None)
        else:
            assert result is Result.RELEASED and released.restore.released_reading == later

    try:
        assert await hass.async_add_executor_job(inspect) is None  # Busy lease.
        await exercise()
        if fault in LIFECYCLE:
            assert interrupted == [step]
            assert session.status(owner_id)["unknown"] == 1
            assert journal.snapshot() is None
        if fault in {"lost-ack", "fenced"}:
            assert journal.snapshot() is None
        journal.fence()
        assert await run_detached_mock_apply_once(raw, journal, lambda: wrapper, source) is GatewayStatus.PREPARE_UNKNOWN
        assert not journal.busy
    finally:
        unsub_stop()
        await journal.close()
        if entry is not None and entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        unsubscribe()

    last = step or {"superseded": 3, "wrong-cause": 3, "owner-changed": 3, "takeover": 6,
                    "reserve-lost": 6, "wrong-original": 7}.get(fault, 8)
    assert attempts == list(range(1, last + 1))
    assert endpoint.invocations == int(last >= 3) + int(last >= 7)
    assert not services
    revision = last - int(fault == "refused")
    before = lease.path.read_bytes()
    lineage, state = _unpack_record(before)
    assert lineage == enrollment.lineage and state.revision == revision
    audit = await hass.async_add_executor_job(inspect)
    if revision == 0:
        assert audit is None and state == EMPTY
    else:
        assert audit is not None and audit.row == state.rows[0] and audit.revision == revision
        assert audit.reason is REASONS[revision] and audit.schema_version == 1
        assert audit.audit_utc_s == 1_800_000_000 and raw.request.manual_request_id not in repr(audit)
        assert state.apply_once_claims == {action.apply_once_key} and not state.act_claims
        assert state.claims == ({"separate-nonce"} if revision >= 5 else set())
        assert state.in_flight == (set() if revision == 8 else {action.owner.resource})
        other = replace(expected.eligibility.selection, request=replace(raw.request, manual_request_id="substituted"))
        assert inspect(apply_once=other) is None
        assert inspect(apply_once=None) is None
        if revision >= 5:
            saved = audit.row.restore
            permit = saved.authorization
            mirror = FakeReservationStore(state, authority=FixtureAuthority(
                scopes=(permit.scope,), restore_permits=(permit,),
            ), source=source)
            assert mirror.prepare_typed_restore(saved.request, permit, None) == (Result.DENIED, None)
            assert mirror.mark_restore_risk(action, revision, permit.scope, None) == (Result.DENIED, None)
            assert mirror.settle_restore(action, revision, permit.scope, None) == (Result.DENIED, None)
            assert mirror.snapshot == state
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)
    assert lease.path.read_bytes() == before
    if revision:
        # A self-consistent checksum cannot make a row from the future valid.
        body = json.loads(before)
        del body["sha256"]
        body["snapshot"]["revision"] -= 1
        with pytest.raises(FixtureUnavailable):
            _unpack_record(_json({**body, "sha256": sha256(_json(body)).hexdigest()}))
    if revision == 8:
        for field in ("early-prepare", "late-prepare", "time-reversal", "reused-mark"):
            body = json.loads(before)
            del body["sha256"]
            row = body["snapshot"]["rows"][0]
            saved = row["restore"]
            if field == "early-prepare":
                saved["authorization"]["expected_revision"] = 3
            elif field == "late-prepare":
                saved["authorization"]["expected_revision"] = 6
            elif field == "time-reversal":
                saved["checked_at"] = row["confirmed_at"]
            else:
                saved["mark_revision"] = saved["event"]["marker_revision"] = row["marker_revision"]
            with pytest.raises(FixtureUnavailable):
                _unpack_record(_json({**body, "sha256": sha256(_json(body)).hexdigest()}))
