"""Offline HA lifecycle callbacks fence a blocked inert gateway without registering a route."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from threading import Event as ThreadEvent
from typing import TypeVar

import pytest
from homeassistant.const import EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, callback

from custom_components.daikin_cycle_ml.const import DOMAIN
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus
from tests.native_mock_gateway_async import run_detached_mock_gateway
from tests.native_mock_journal import FakeReservationStore, FixtureEligibility, Phase
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
from tests.test_1087_native_mock_gateway_integration import ACTION, BINDING, CONTEXT, EMPTY, NOW, REQUEST
from tests.test_1087_native_mock_journal import MARK_SCOPE

_T = TypeVar("_T")


@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("cut", ["entry-unload", "core-stop-event"])
async def test_offline_lifecycle_callback_fences_before_detached_handoff(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    a = await _install(hass, "nc0_handoff_a")
    b = await _install(hass, "nc0_handoff_b")
    b_before = b.runtime_data
    catalogue = frozenset(hass.services.async_services()[DOMAIN])
    equipment_calls = []

    @callback
    def collect(event: Event) -> None:
        if event.data["domain"] in {"climate", "water_heater", "switch", "number", "input_number", "mqtt", "daikin_onecta"}:
            equipment_calls.append(event.data["service"])

    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, collect)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = ThreadEvent()
    submissions = 0
    source = EndpointJournalSource(IndependentMockEndpoint(BINDING, "offline-ha-ask", lambda: NOW))
    scope = replace(MARK_SCOPE, binding=BINDING, now=NOW, limits=CONTEXT.backend.limits)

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

    def select():
        snapshot = driver.snapshot()
        assert snapshot is not None
        return FixtureEligibility(ACTION, ACTION.owner, snapshot.revision, int(NOW.seconds), CONTEXT.expires_at)

    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, EMPTY)
    driver = DetachedPrepared(lease, EMPTY, executor, select, lambda: scope)
    fenced = asyncio.Event()

    @callback
    def fence_old_generation() -> None:
        driver.fence()
        fenced.set()

    @callback
    def on_stop(_event: Event) -> None:
        fence_old_generation()

    stop_unsub = None
    if cut == "entry-unload":
        a.async_on_unload(fence_old_generation)
    else:
        stop_unsub = hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, on_stop)

    task = asyncio.create_task(run_detached_mock_gateway(REQUEST, driver, scope, lambda: CONTEXT, source))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        assert driver.busy and source.endpoint.invocations == 0
        with pytest.raises(FixtureUnavailable, match="already has a writer"):
            await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
        if cut == "entry-unload":
            assert await asyncio.wait_for(hass.config_entries.async_unload(a.entry_id), timeout=5)
        else:
            # Exercise HA's actual event bus delivery, not full core shutdown.
            hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await asyncio.wait_for(fenced.wait(), timeout=5)
        assert driver.busy and not task.done()
        assert b.runtime_data is b_before
        with pytest.raises(FixtureUnavailable, match="already has a writer"):
            await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
        release.set()
        assert await task is GatewayStatus.MARKER_UNKNOWN
        assert source.endpoint.invocations == 0
    finally:
        release.set()
        async with asyncio.timeout(5):
            while driver.busy:
                await asyncio.sleep(0)
        if not task.done():
            await task
        await driver.close()
        if stop_unsub is not None and not fenced.is_set():
            stop_unsub()
        unsub()

    reopened, persisted = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert persisted.claims == {ACTION.nonce} and persisted.in_flight == {ACTION.owner.resource}
        reader = FakeReservationStore(persisted, persistence=reopened)
        saved = await hass.async_add_executor_job(reader.read_exact, ACTION)
        assert saved is not None and saved.phase is Phase.DISPATCH_RISK and saved.admission is None
        assert not reader._handoff_permits
    finally:
        await hass.async_add_executor_job(reopened.close)
    assert b.runtime_data is b_before
    assert frozenset(hass.services.async_services()[DOMAIN]) == catalogue
    assert equipment_calls == []
    if cut == "core-stop-event":
        assert await hass.config_entries.async_unload(a.entry_id)
    assert await hass.config_entries.async_unload(b.entry_id)
    await hass.async_block_till_done()
