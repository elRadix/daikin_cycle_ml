"""An exact offline HA user call can invalidate an inert handoff via a test-only relay."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from threading import Event as ThreadEvent
from typing import TypeVar

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine.native_backend_contract import Writers
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context, Event, HomeAssistant, callback
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, _mock_scope
from tests.native_mock_gateway_async import run_detached_mock_act, run_detached_mock_gateway
from tests.native_mock_journal import FixtureEligibility, Phase
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
from tests.test_1087_native_mock_gateway_act import ACT_BINDING, ACT_CONTEXT, ACT_EMPTY, ACT_REQUEST
from tests.test_1087_native_mock_gateway_integration import BINDING, CONTEXT, EMPTY, REQUEST

_T = TypeVar("_T")


@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("mode", ["ask", "act"])
@pytest.mark.parametrize("owned", [True, False], ids=["same-value-owner-change", "sibling-control"])
async def test_offline_exact_manual_event_does_not_allow_stale_mock_handoff(
    hass: HomeAssistant, hass_admin_user, tmp_path: Path, mode: str, owned: bool,
) -> None:
    entry = await _install(hass, "nc0_offline_takeover")
    catalogue = frozenset(hass.services.async_services()[DOMAIN])
    act = mode == "act"
    current, request, base, binding = (ACT_CONTEXT, ACT_REQUEST, ACT_EMPTY, ACT_BINDING) if act else (
        CONTEXT, REQUEST, EMPTY, BINDING,
    )
    action = request.action
    scope = _mock_scope(current)
    actual = current
    target = "number.nc0_selected_target"
    sibling = "number.nc0_other_target"
    addressed = target if owned else sibling
    original_value = action.original.magnitude
    for entity in (target, sibling):
        hass.states.async_set(entity, str(original_value))
    mock_calls = async_mock_service(hass, "number", "set_value")
    manual = Context(user_id=hass_admin_user.id)
    seen: list[tuple[str, int | float]] = []
    equipment_calls: list[tuple[str, str]] = []
    relay_seen = asyncio.Event()

    @callback
    def relay(event: Event) -> None:
        nonlocal actual
        domain, service = event.data["domain"], event.data["service"]
        if domain in {"number", "climate", "water_heater", "switch", "select", "mqtt", "daikin_onecta"}:
            equipment_calls.append((domain, service))
        if (domain, service, event.context.id, event.context.user_id) != (
            "number", "set_value", manual.id, hass_admin_user.id,
        ):
            return
        payload = event.data["service_data"]
        seen.append((payload["entity_id"], payload["value"]))
        if payload["entity_id"] == target:
            # This explicit test-side relay is not a deployed ownership observer.
            actual = replace(actual, backend=replace(actual.backend, writers=Writers.EXTERNAL_OWNER))
        relay_seen.set()

    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, relay)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = ThreadEvent()
    submissions = 0
    endpoint = IndependentMockEndpoint(binding, "offline-owner-fence", lambda: current.now)
    source = EndpointJournalSource(endpoint)

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        attempt = submissions

        def run() -> _T:
            if attempt == 3:
                loop.call_soon_threadsafe(started.set)
                assert release.wait(5)
            return work()

        return await hass.async_add_executor_job(run)

    def gate() -> FixtureEligibility:
        snapshot = driver.snapshot()
        assert snapshot is not None
        return FixtureEligibility(action, action.owner, snapshot.revision, int(current.now.seconds), current.expires_at)

    def selected_act() -> DetachedActSelection:
        snapshot = driver.snapshot()
        assert snapshot is not None
        return DetachedActSelection(request, actual, snapshot.revision)

    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, base)
    driver = DetachedPrepared(lease, base, executor, gate, lambda: scope, source=source, select_act=selected_act)
    work = (run_detached_mock_act(request, driver, lambda: actual, source) if act else
            run_detached_mock_gateway(request, driver, scope, lambda: actual, source, collect_admission=True))
    task = asyncio.create_task(work)
    try:
        await asyncio.wait_for(started.wait(), 5)
        assert driver.busy and endpoint.invocations == 0
        inside = driver.snapshot()
        assert inside is not None and inside.revision == 2
        assert inside.rows[0].phase is Phase.DISPATCH_RISK
        await hass.services.async_call("number", "set_value", {"entity_id": addressed, "value": original_value},
                                       blocking=True, context=manual)
        await asyncio.wait_for(relay_seen.wait(), 5)
        assert seen == [(addressed, original_value)]
        state = hass.states.get(addressed)
        assert state is not None and state.state == str(original_value)
        assert actual.backend.writers is (Writers.EXTERNAL_OWNER if owned else Writers.MOCK_EXCLUSIVE)
        assert driver.busy and not task.done() and endpoint.invocations == 0
        release.set()
        outcome = await asyncio.wait_for(task, 5)
        expected = GatewayStatus.MOCK_ADMISSION_RECORDED
        if owned:
            expected = GatewayStatus.MARKER_UNKNOWN if act else GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
        assert outcome is expected
        assert endpoint.invocations == int(not owned)
        assert [dict(call.data) for call in mock_calls] == [{"entity_id": addressed, "value": original_value}]
        assert equipment_calls == [("number", "set_value")]
    finally:
        release.set()
        if not task.done():
            await task
        async with asyncio.timeout(5):
            while driver.busy:
                await asyncio.sleep(0)
        await driver.close()
        unsub()

    reader, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        (row,) = recovered.rows
        assert row.phase is (Phase.DISPATCH_RISK if owned else Phase.ADMITTED)
        assert (row.admission is None) is owned
        assert recovered.in_flight == {action.owner.resource}
        if act:
            assert recovered.act_claims == {action.act_key} and not recovered.claims
        else:
            assert recovered.claims == {action.nonce} and not recovered.act_claims
    finally:
        await hass.async_add_executor_job(reader.close)
    assert frozenset(hass.services.async_services()[DOMAIN]) == catalogue
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
