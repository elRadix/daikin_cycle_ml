"""Offline selective DCM entry lifecycle; relay ownership belongs to the test."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, TypeVar

import pytest
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import flush_store

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import ReadDisposition, ReadResult
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus
from tests.native_mock_gateway_async import run_detached_mock_gateway
from tests.native_mock_journal import FixtureEligibility, Phase, Result, Snapshot
from tests.native_mock_journal_file import SIZE_LIMIT, FixtureUnavailable, SnapshotFile, _unpack_record
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1012_card_settings_persistence import _install
from tests.test_588_card_setup import real_reload  # noqa: F401
from tests.test_1087_native_mock_gateway_integration import ACTION, BINDING, CONTEXT, EMPTY, NOW, REQUEST
from tests.test_1087_native_mock_journal import MARK_SCOPE

_T = TypeVar("_T")


@pytest.mark.usefixtures("real_reload")  # type: ignore[untyped-decorator]
@pytest.mark.parametrize("cut", ["disable-before-verify", "remove-after-verified-bytes"])  # type: ignore[untyped-decorator]
async def test_real_dcm_entry_lifecycle_fences_only_its_inert_lease(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    Path(hass.config.path(".storage")).mkdir(exist_ok=True)
    a = await _install(hass, "nc0_selective_a")
    b = await _install(hass, "nc0_selective_b")
    a_old, b_old = a.runtime_data, b.runtime_data
    catalogue = frozenset(hass.services.async_services()[DOMAIN])
    loop = asyncio.get_running_loop()
    main_thread = threading.get_ident()
    entered, fenced = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    effects: list[str] = []
    calls: list[object] = []
    submissions = 0
    source = EndpointJournalSource(IndependentMockEndpoint(BINDING, "selective-entry-inert", lambda: NOW))
    scope = replace(MARK_SCOPE, binding=BINDING, now=NOW, limits=CONTEXT.backend.limits)

    @callback
    def collect(event: Event[Mapping[str, Any]]) -> None:
        if event.data["domain"] in {"climate", "water_heater", "number", "input_number", "switch", "mqtt", "daikin_onecta"}:
            calls.append(event.data["service"])

    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, collect)

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        attempt = submissions

        def run() -> _T:
            if attempt != 3:
                return work()
            assert threading.get_ident() != main_thread
            if cut == "remove-after-verified-bytes":
                observed = work()
                assert observed is True
                effects.append("read-before-fence")
                loop.call_soon_threadsafe(entered.set)
                assert release.wait(30)
                return observed
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(30)
            withheld = work()
            assert withheld is None
            effects.append("read-never-started")
            return withheld

        return await hass.async_add_executor_job(run)

    def select_a() -> FixtureEligibility:
        state = driver.snapshot()
        assert state is not None
        return FixtureEligibility(ACTION, ACTION.owner, state.revision, int(NOW.seconds), CONTEXT.expires_at)

    a_dir, b_dir = tmp_path / a.entry_id, tmp_path / b.entry_id
    a_dir.mkdir()
    b_dir.mkdir()
    a_lease, a_enrollment = await hass.async_add_executor_job(SnapshotFile.enroll_scoped_pristine, a_dir, EMPTY)
    driver = DetachedPrepared(a_lease, EMPTY, executor, select_a, lambda: scope, source=source)
    b_resource = replace(ACTION.owner.resource, installation_id=b.entry_id)
    b_owner = replace(ACTION.owner, resource=b_resource)
    b_action = replace(ACTION, action_id="selective-b-hold", nonce="selective-b-claim", owner=b_owner)
    b_base = Snapshot(current_owners=(b_owner,))
    b_gate = FixtureEligibility(b_action, b_owner, 0, int(NOW.seconds), CONTEXT.expires_at)
    b_lease, _ = await hass.async_add_executor_job(SnapshotFile.enroll_scoped_pristine, b_dir, b_base)
    sibling = DetachedPrepared(b_lease, b_base, hass.async_add_executor_job, lambda: b_gate)

    @callback
    def relay_only_this_entry() -> None:
        # Real ConfigEntries calls this callback; the test binds its own lease.
        # This is not a DCM-installed hook or an automatic resource resolver.
        driver.fence()
        fenced.set()

    a.async_on_unload(relay_only_this_entry)

    async def attempt_a() -> GatewayStatus:
        return await run_detached_mock_gateway(REQUEST, driver, scope, lambda: CONTEXT, source, collect_admission=True)

    task = asyncio.create_task(attempt_a())
    try:
        try:
            await asyncio.wait_for(entered.wait(), 15)
            a_marked = await hass.async_add_executor_job(a_lease.path.read_bytes)
            b_initial = await hass.async_add_executor_job(b_lease.path.read_bytes)
            assert driver.busy and source.endpoint.invocations == 0
            assert sibling.snapshot() is b_base and not sibling.busy
            if cut == "disable-before-verify":
                assert await hass.config_entries.async_set_disabled_by(a.entry_id, ConfigEntryDisabler.USER)
                assert a.disabled_by is ConfigEntryDisabler.USER and a.state is ConfigEntryState.NOT_LOADED
                assert await hass.config_entries.async_set_disabled_by(a.entry_id, None)
                assert str(a.state) == str(ConfigEntryState.LOADED) and a.runtime_data is not a_old
            else:
                assert await hass.config_entries.async_remove(a.entry_id) == {"require_restart": False}
                assert hass.config_entries.async_get_entry(a.entry_id) is None
            assert fenced.is_set() and driver.snapshot() is None and driver.busy
            assert not task.done() and submissions == 3 and source.endpoint.invocations == 0
            assert await hass.async_add_executor_job(
                SnapshotFile.inspect_scoped, a_dir, a_enrollment, ACTION.owner.resource, ACTION.action_id,
            ) == ReadResult(ReadDisposition.UNKNOWN)
            with pytest.raises(FixtureUnavailable, match="still draining"):
                await driver.close()
            assert b.state is ConfigEntryState.LOADED and b.runtime_data is b_old
            assert sibling.snapshot() is b_base and await hass.async_add_executor_job(b_lease.path.read_bytes) == b_initial
            # Prove the sibling can still advance its independent journal.
            status, b_row = await sibling.reserve(b_action)
            assert status is Result.PREPARED and b_row is not None
            b_after = sibling.snapshot()
            assert b_after is not None and b_after.rows == (b_row,) and b_after.claims == {b_action.nonce}
            b_persisted = await hass.async_add_executor_job(b_lease.path.read_bytes)
            assert b_persisted != b_initial and len(b_persisted) <= SIZE_LIMIT
        finally:
            release.set()
            try:
                assert await asyncio.wait_for(task, 15) is GatewayStatus.MARKER_UNKNOWN
            finally:
                await driver.close()

        assert effects == ["read-never-started" if cut == "disable-before-verify" else "read-before-fence"]
        assert source.endpoint.invocations == 0 and submissions == 4 and not driver.busy
        assert await attempt_a() is GatewayStatus.PREPARE_UNKNOWN and source.endpoint.invocations == 0
        observed = await hass.async_add_executor_job(
            SnapshotFile.inspect_scoped, a_dir, a_enrollment, ACTION.owner.resource, ACTION.action_id,
        )
        assert observed.disposition is ReadDisposition.PRESENT and observed.snapshot is not None
        assert observed.snapshot.revision == 2 and observed.snapshot.marker is not None
        cold = await hass.async_add_executor_job(a_lease.path.read_bytes)
        assert cold == a_marked and len(cold) <= SIZE_LIMIT
        _, retained = _unpack_record(cold)
        row, = retained.rows
        assert row.phase is Phase.DISPATCH_RISK and row.admission is None
        assert retained.claims == {ACTION.nonce} and retained.in_flight == {ACTION.owner.resource}
        with pytest.raises(FixtureUnavailable, match="known fixture"):
            await hass.async_add_executor_job(SnapshotFile.reopen_expected, a_dir)
        assert b.state is ConfigEntryState.LOADED and b.runtime_data is b_old and sibling.snapshot() is b_after
        assert await hass.async_add_executor_job(b_lease.path.read_bytes) == b_persisted
        assert not calls and frozenset(hass.services.async_services()[DOMAIN]) == catalogue
    finally:
        unsub()
        await sibling.close()
        if a.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(a.entry_id)
        assert await hass.config_entries.async_unload(b.entry_id)
        await hass.async_block_till_done()
        # Disable/remove schedules standard HA config/device/entity writes.
        # Complete only those isolated registry saves, not any NC0 journal write.
        for store in (hass.config_entries._store, dr.async_get(hass)._store, er.async_get(hass)._store):
            await flush_store(store)
        await hass.async_block_till_done()
