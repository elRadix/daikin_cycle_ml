"""One real lease, three disjoint synthetic authorization paths, no HA calls."""

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    WriterFact,
    WriterFactKind,
)
from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    ConfiguredMode,
    GuardKind,
    GuardState,
)
from custom_components.daikin_cycle_ml.engine.native_control_contracts import Role
from custom_components.daikin_cycle_ml.engine.native_control_entry_scope import (
    EntryScope,
    EntryScopeObservation,
    GlobalPause,
    GlobalPauseObservation,
)
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import HomeAssistant, callback
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, MockActBudget, _mock_scope
from tests.native_mock_gateway_async import select_mock_apply_once
from tests.native_mock_journal import FixtureEligibility, Phase
from tests.native_mock_journal_file import AuditReason, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.native_mock_selected_gateway import SelectedMockRoute, run_selected_mock_gateway
from tests.test_1087_native_mock_gateway_act import ACT_CONTEXT, ACT_REQUEST, BUDGET, _act_fixtures
from tests.test_1087_native_mock_gateway_integration import CONTEXT, EMPTY, NOW, REQUEST
from tests.test_1087_nc0_apply_once_gateway import _make
from tests.test_1087_nc0_writer_coverage import CATALOGUE, CLEAR


def _route(current, common, budget):
    binding = common.backend.binding
    entry = EntryScope(binding, common.facts.policy_revision, common.facts.configured_mode)
    return SelectedMockRoute(
        binding, current, budget, replace(CATALOGUE, binding=binding),
        tuple(replace(item, binding=binding) for item in CLEAR), 1, 5,
        EntryScopeObservation(entry, NOW), GlobalPauseObservation(GlobalPause.RUNNING, 1, NOW),
    )


def _veto(route, common, cut):
    if cut == "missing":
        return replace(route, entry=None)
    if cut in ("off", "advise"):
        scope = replace(route.entry.scope, configured_mode=ConfiguredMode(cut))
        current = replace(common, facts=replace(common.facts, configured_mode=scope.configured_mode))
        if route.current is not common:
            current = replace(route.current, common=current)
        return replace(route, entry=replace(route.entry, scope=scope), current=current)
    if cut == "pause":
        return replace(route, pause=replace(route.pause, state=GlobalPause.PAUSED))
    if cut == "stale":
        return replace(route, pause_revision=2)
    if cut == "unavailable":
        raise TimeoutError("simulated offline selector")
    if cut == "reserve":
        return replace(route, budget=replace(route.budget, available=route.budget.operation_cost))
    if cut == "sibling":
        return replace(route, binding=replace(route.binding, source_revision=99))
    if cut in ("legacy", "manual"):
        index, kind = ((0, WriterFactKind.LEGACY_ACTIVE) if cut == "legacy"
                       else (1, WriterFactKind.EXTERNAL_TAKEOVER))
        facts = (WriterFact(kind, route.binding.resource),)
        captures, watches = list(route.captures), list(route.catalogue.watches)
        captures[index] = replace(captures[index], facts=facts)
        watches[index] = replace(watches[index], latest_facts=facts)
        return replace(route, captures=tuple(captures), catalogue=replace(route.catalogue, watches=tuple(watches)))
    assert isinstance(cut, GuardKind)
    guards = tuple(replace(item, state=GuardState.BLOCK) if item.kind is cut else item for item in common.facts.guards)
    blocked = replace(common, facts=replace(common.facts, guards=guards))
    return replace(route, current=blocked if route.current is common else replace(route.current, common=blocked))


@pytest.mark.parametrize("lane", ["ask", "act", "once"])
@pytest.mark.parametrize("cut", [
    "exact", "off", "advise", "missing", "foreign-source", "pause", "stale", "unavailable", "reserve",
    "legacy", "manual", "sibling", "fence", "concurrent", *GuardKind,
])
async def test_selected_gateway_rechecks_all_modes_under_one_lease(
    hass: HomeAssistant, tmp_path: Path, lane: str, cut: str | GuardKind,
) -> None:
    if lane == "once":
        request, current = _make(10)
        common, budget = current.common, current.reserve
    elif lane == "act":
        request, current, budget = ACT_REQUEST, ACT_CONTEXT, BUDGET
        common = current
    else:
        request, current = REQUEST, CONTEXT
        common, budget = current, MockActBudget(REQUEST.action, 1, NOW, 3, 5, 3, 2)
    route = _route(current, common, budget)
    action = request.action
    initial = replace(EMPTY, current_owners=(action.owner,))
    enroll = SnapshotFile.enroll_apply_once_pristine if lane == "once" else SnapshotFile.enroll_scoped_pristine
    lease, enrollment = await hass.async_add_executor_job(enroll, tmp_path, initial)
    endpoint = IndependentMockEndpoint(route.binding, "selected", lambda: NOW)
    source = EndpointJournalSource(endpoint)
    service_events = []

    @callback
    def capture(event):
        service_events.append(event.data)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, capture)
    entered, resume = asyncio.Event(), asyncio.Event()

    async def execute(work):
        if cut == "concurrent" and not entered.is_set():
            entered.set()
            await resume.wait()
        return await hass.async_add_executor_job(work)

    def gate():
        return FixtureEligibility(action, action.owner, journal.snapshot().revision, 10, common.expires_at)

    journal = DetachedPrepared(
        lease, initial, execute, gate, lambda: _mock_scope(common), source=source,
        select_act=lambda: DetachedActSelection(request, common, journal.snapshot().revision) if lane == "act" else None,
        select_apply_once=lambda: select_mock_apply_once(request, current, journal.snapshot().revision)
        if lane == "once" else None,
    )
    early = cut in {"off", "advise", "missing", "foreign-source"}
    allowed = cut in {"exact", "concurrent"}

    def select():
        if allowed or cut == "foreign-source":
            return route
        if early or journal.snapshot().revision == 2:
            if cut == "fence":
                journal.fence()
                return route
            return _veto(route, common, cut)
        return route

    supplied = EndpointJournalSource(endpoint) if cut == "foreign-source" else source

    async def run():
        return await run_selected_mock_gateway(request, journal, select, supplied)

    try:
        assert await run_selected_mock_gateway({"service": "injected"}, journal, select, source) is GatewayStatus.DENIED
        if cut == "concurrent":
            winner = asyncio.create_task(run())
            try:
                await asyncio.wait_for(entered.wait(), 5)
                results = await asyncio.gather(*(run() for _ in range(16)))
                assert results == [GatewayStatus.DENIED] * 16 and endpoint.invocations == 0
            finally:
                resume.set()
                status = await winner
        else:
            status = await run()
        if allowed:
            assert status is GatewayStatus.MOCK_ADMISSION_RECORDED
            assert await run() is GatewayStatus.EXISTING
        elif early:
            assert status is GatewayStatus.DENIED and journal.snapshot() == initial
        else:
            assert status is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
        if not early and cut != "fence":
            state = journal.snapshot()
            assert state.in_flight == {action.owner.resource}
            assert state.rows[0].phase is (Phase.ADMITTED if allowed else Phase.DISPATCH_RISK)
            assert bool(state.claims) == (lane == "ask")
            assert bool(state.act_claims) == (lane == "act")
            assert bool(state.apply_once_claims) == (lane == "once")
    finally:
        await journal.close()
        await hass.async_block_till_done()
        unsubscribe()
    assert endpoint.invocations == int(allowed) and not service_events
    once = select_mock_apply_once(request, current, 0).eligibility.selection if lane == "once" else None
    audit = SnapshotFile.inspect_audit(tmp_path, enrollment, action, route.binding, 123, apply_once=once)
    if early:
        assert audit is None
    else:
        assert audit.reason is (AuditReason.AWAITING_READBACK if allowed else AuditReason.POSSIBLE_SEND)
        assert audit.row.action == action
        wrong = replace(route.binding, source_revision=100)
        assert SnapshotFile.inspect_audit(tmp_path, enrollment, action, wrong, 123, apply_once=once) is None


@pytest.mark.parametrize("role", [role for role in Role if role is not Role.LWT_ABSOLUTE])
async def test_selected_act_cannot_substitute_another_role(hass: HomeAssistant, tmp_path: Path, role: Role) -> None:
    """Even internally consistent scalar-shaped evidence cannot add a translation."""
    common, request = _act_fixtures(role)
    route = _route(common, common, common.act_evidence.budget)
    endpoint = IndependentMockEndpoint(route.binding, "unsupported", lambda: NOW)
    source = EndpointJournalSource(endpoint)
    initial = replace(EMPTY, current_owners=(request.action.owner,))
    lease, _ = await hass.async_add_executor_job(SnapshotFile.enroll_scoped_pristine, tmp_path, initial)
    journal = DetachedPrepared(
        lease, initial, hass.async_add_executor_job, lambda: pytest.fail("Ask fallback"),
        source=source, select_act=lambda: pytest.fail("unsupported role reached journal"),
    )
    try:
        assert await run_selected_mock_gateway(request, journal, lambda: route, source) is GatewayStatus.DENIED
        assert journal.snapshot() == initial and endpoint.invocations == 0
    finally:
        await journal.close()
