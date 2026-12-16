"""Actual offline HA lifecycle around an explicitly invoked inert Ask gateway."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from threading import Event as ThreadEvent
from typing import TypeVar

import pytest
from homeassistant.const import EVENT_CALL_SERVICE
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
@pytest.mark.parametrize("cut", ["live", "lost-mark", "cancel-verify", "reload-verify"])
async def test_offline_ha_ask_handoff_uses_one_live_same_lease_allowance(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    a = await _install(hass, "nc0_handoff_a")
    b = await _install(hass, "nc0_handoff_b")
    a_before, b_before = a.runtime_data, b.runtime_data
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
            if attempt == 3 and cut in ("cancel-verify", "reload-verify"):
                loop.call_soon_threadsafe(started.set)
                assert release.wait(5)
            result = work()
            if attempt == 2 and cut == "lost-mark":
                raise ValueError("lost direct marker receipt")
            return result

        return await hass.async_add_executor_job(run)

    def select():
        snapshot = driver.snapshot()
        assert snapshot is not None
        return FixtureEligibility(ACTION, ACTION.owner, snapshot.revision, int(NOW.seconds), CONTEXT.expires_at)

    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, EMPTY)
    driver = DetachedPrepared(lease, EMPTY, executor, select, lambda: scope)
    task = asyncio.create_task(run_detached_mock_gateway(REQUEST, driver, scope, lambda: CONTEXT, source))
    try:
        if cut in ("cancel-verify", "reload-verify"):
            await asyncio.wait_for(started.wait(), timeout=5)
            assert driver.busy and source.endpoint.invocations == 0
            with pytest.raises(FixtureUnavailable, match="already has a writer"):
                await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
            if cut == "cancel-verify":
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                assert await hass.config_entries.async_reload(a.entry_id)
                assert a.runtime_data is not a_before
                # A fixture observer relays lifecycle, not an installed NC0 hook.
                driver.fence()
            assert driver.busy
            with pytest.raises(FixtureUnavailable, match="draining"):
                await driver.close()
            release.set()
        if cut != "cancel-verify":
            outcome = await task
            if cut == "live":
                assert outcome is GatewayStatus.AWAITING_MOCK_READBACK
            else:
                assert outcome in (GatewayStatus.MARKER_UNKNOWN, GatewayStatus.HANDOFF_OUTCOME_UNKNOWN)
        assert source.endpoint.invocations == (1 if cut == "live" else 0)
    finally:
        release.set()
        async with asyncio.timeout(5):
            while driver.busy:
                await asyncio.sleep(0)
        if not task.done():
            await task
        await driver.close()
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
    assert await hass.config_entries.async_unload(a.entry_id)
    assert await hass.config_entries.async_unload(b.entry_id)
    await hass.async_block_till_done()
