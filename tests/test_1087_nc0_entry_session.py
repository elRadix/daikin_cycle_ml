"""Offline cross-entry acceptance checks for NC0. No adapter is registered."""

import asyncio
import json
from dataclasses import replace
from itertools import combinations, product
from time import process_time_ns

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    ConfiguredMode,
    GuardState,
)
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_entry_session import MockEntryPolicy, MockEntrySession
from tests.native_mock_gateway import GatewayStatus, MockActBudget, _mock_scope
from tests.native_mock_journal import FixtureEligibility
from tests.native_mock_journal_file import SIZE_LIMIT, AuditReason, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_gateway_act import ACT_CONTEXT, ACT_REQUEST, BUDGET
from tests.test_1087_native_mock_gateway_integration import CONTEXT, EMPTY, NOW, REQUEST
from tests.test_1087_nc0_apply_once_gateway import _make
from tests.test_1087_nc0_selected_gateway import _route

ASK_BUDGET = MockActBudget(REQUEST.action, 1, NOW, 3, 5, 3, 2)
DENIED = GatewayStatus.DENIED


@pytest.mark.parametrize("lane", ["ask", "act", "once"])
async def test_guard_pairs_and_malformed_requests_never_reserve(hass, tmp_path, lane):
    if lane == "once":
        request, current = _make(10)
        common, budget = current.common, current.reserve
    elif lane == "act":
        request, current, budget = ACT_REQUEST, ACT_CONTEXT, BUDGET
        common = current
    else:
        request, current, budget = REQUEST, CONTEXT, ASK_BUDGET
        common = current
    route = _route(current, common, budget)
    binding = route.binding
    initial = replace(EMPTY, current_owners=(request.action.owner,))
    enroll = SnapshotFile.enroll_apply_once_pristine if lane == "once" else SnapshotFile.enroll_scoped_pristine
    lease, _ = await hass.async_add_executor_job(enroll, tmp_path, initial)
    source = EndpointJournalSource(IndependentMockEndpoint(binding, lane, lambda: NOW))
    journal = DetachedPrepared(lease, initial, hass.async_add_executor_job, lambda: pytest.fail("reserve"), source=source)
    session = MockEntrySession()
    policy = MockEntryPolicy(lane, binding, common.facts.policy_revision, common.facts.configured_mode)
    calls = []

    @callback
    def track(event):
        calls.append(event.data)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, track)
    try:
        before = await hass.async_add_executor_job(lease.path.read_bytes)
        assert await session.run(lane, binding, request, lambda: route) is DENIED
        for bad in (None, MockEntryPolicy(lane, binding, policy.revision),
                    replace(policy, schema_version=True), replace(policy, schema_version=2),
                    replace(policy, revision=False), replace(policy, entry_id="other"),
                    replace(policy, binding=replace(binding, source_revision=99)),
                    replace(policy, mode=ConfiguredMode.ADVISE)):
            assert not session.attach(lane, bad, journal, source)
        assert session.attach(lane, policy, journal, source)
        assert not session.attach("alias", replace(policy, entry_id="alias"), journal, source)
        assert await session.run("alias", binding, request, lambda: route) is DENIED
        # A separate, otherwise eligible file and stream cannot acquire the same
        # resource under another registry identity.
        alias = replace(binding, endpoint=replace(binding.endpoint, registry_id="other-registry-id"))
        directory = tmp_path / "other"
        directory.mkdir()
        other_lease, _ = await hass.async_add_executor_job(enroll, directory, initial)
        other_source = EndpointJournalSource(IndependentMockEndpoint(alias, "alias", lambda: NOW))
        other = DetachedPrepared(other_lease, initial, hass.async_add_executor_job,
                                 lambda: pytest.fail("alias reserve"), source=other_source)
        try:
            alternate = replace(policy, entry_id="alias", binding=alias)
            assert not session.attach("alias", alternate, other, other_source)
            assert await session.run("alias", alias, request, lambda: route) is DENIED
            assert other.snapshot() == initial and other_source.endpoint.invocations == 0
        finally:
            await other.close()
        for payload in (None, {"domain": "number", "service": "set_value"}, request.action,
                        replace(request, action=replace(request.action, wanted=request.action.original))):
            assert await session.run(lane, binding, payload, lambda: route) is DENIED
        guards = common.facts.guards
        assert len(guards) == 7
        faults = (
            lambda g: replace(g, state=GuardState.BLOCK),
            lambda g: replace(g, state=GuardState.UNKNOWN),
            lambda g: replace(g, max_age_s=1),
        )
        for i, j in combinations(range(len(guards)), 2):
            for left, right in product(faults, repeat=2):
                changed = list(guards)
                changed[i], changed[j] = left(guards[i]), right(guards[j])
                value = replace(common, facts=replace(common.facts, guards=tuple(changed)))
                selected = value if current is common else replace(current, common=value)
                denied = replace(route, current=selected)
                assert await session.run(lane, binding, request, lambda r=denied: r) is DENIED
        assert journal.snapshot() == initial and not journal.busy
        session.retire(lane)
        assert not session.attach("alias", replace(policy, entry_id="alias"), journal, source)
        assert journal.snapshot() is None and not journal.busy
        assert await hass.async_add_executor_job(lease.path.read_bytes) == before
    finally:
        await journal.close()
        await hass.async_block_till_done()
        unsubscribe()
    assert not calls and source.endpoint.invocations == 0


@pytest.mark.parametrize("pause", [True, False], ids=["global-pause", "scoped-retirement"])
async def test_two_entries_bounded_contention_and_scoped_fencing(hass, tmp_path, pause):
    session = MockEntrySession()
    active = high = count = beats = 0
    unlock, entered = asyncio.Event(), asyncio.Event()
    calls = []

    @callback
    def track(event):
        calls.append(event.data)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, track)

    async def submit(job):
        nonlocal active, high, count
        count += 1
        active += 1
        high = max(active, high)
        if active == 2:
            entered.set()
        try:
            await unlock.wait()
            return await hass.async_add_executor_job(job)
        finally:
            active -= 1

    async def setup(label, request, context, budget):
        path = tmp_path / label
        path.mkdir()
        route = _route(context, context, budget)
        action = request.action
        initial = replace(EMPTY, current_owners=(action.owner,))
        lease, enrollment = await hass.async_add_executor_job(SnapshotFile.enroll_scoped_pristine, path, initial)
        source = EndpointJournalSource(IndependentMockEndpoint(route.binding, label, lambda: NOW))

        def gate():
            return FixtureEligibility(action, action.owner, journal.snapshot().revision, 10, context.expires_at)

        journal = DetachedPrepared(
            lease, initial, submit, gate, lambda: _mock_scope(context), source=source,
            select_act=lambda: DetachedActSelection(request, context, journal.snapshot().revision),
        )
        policy = MockEntryPolicy(label, route.binding, context.facts.policy_revision, context.facts.configured_mode)
        assert session.attach(label, policy, journal, source)

        async def run():
            return await session.run(label, route.binding, request, lambda: route)

        def inspect():
            return SnapshotFile.inspect_audit(path, enrollment, action, route.binding, 1_800_000_000)

        return run, journal, lease, source, inspect

    entries = [await setup("ask", REQUEST, CONTEXT, ASK_BUDGET), await setup("act", ACT_REQUEST, ACT_CONTEXT, BUDGET)]
    tasks = [asyncio.create_task(run()) for run, *_ in entries]
    try:
        await asyncio.wait_for(entered.wait(), 5)
        baseline = asyncio.all_tasks()
        start = process_time_ns()
        for i in range(256):
            assert await entries[i % 2][0]() is DENIED
            if i % 16 == 0:
                turn = asyncio.Event()
                asyncio.get_running_loop().call_soon(turn.set)
                await asyncio.wait_for(turn.wait(), 2)
                beats += 1
        cpu = process_time_ns() - start
        assert beats == 16 and active == count == high == 2
        assert not (asyncio.all_tasks() - baseline)
        if pause:
            session.pause()
        else:
            session.retire("ask")
        assert session.status("ask") == {"schema_version": 1, "paused": pause, "unknown": 1, "pending": 0}
        assert session.status("act")["unknown"] == int(pause)
        unlock.set()
        results = await asyncio.wait_for(asyncio.gather(*tasks), 5)
        assert results[0] is not GatewayStatus.MOCK_ADMISSION_RECORDED
        assert (results[1] is GatewayStatus.MOCK_ADMISSION_RECORDED) is (not pause)
        assert session.status("act")["pending"] == int(not pause)
        assert session.status("alien")["pending"] == 0
        assert set(json.loads(json.dumps(session.status("act")))) == {"schema_version", "paused", "unknown", "pending"}
        assert await entries[0][0]() is DENIED
        if pause:
            assert await entries[1][0]() is DENIED
    finally:
        unlock.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        for _, journal, *_ in entries:
            await journal.close()
        await hass.async_block_till_done()
        unsubscribe()
    assert not calls and active == 0
    sizes = []
    for i, (_, _, lease, source, inspect) in enumerate(entries):
        sent = i == 1 and not pause
        assert source.endpoint.invocations == int(sent)
        before = await hass.async_add_executor_job(lease.path.read_bytes)
        sizes.append(len(before))
        assert 0 < len(before) <= SIZE_LIMIT
        audit = await hass.async_add_executor_job(inspect)
        if sent:
            assert audit.reason is AuditReason.AWAITING_READBACK
        else:
            assert audit is None
        assert await hass.async_add_executor_job(lease.path.read_bytes) == before
    print(f"pause={pause} refusal_cpu_ns={cpu} beats={beats} peak={high} bytes={sizes}")
