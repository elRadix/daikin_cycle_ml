"""Actual offline ConfigEntries disable/remove with test-only lifecycle hooks."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

import pytest
from homeassistant.config_entries import HANDLERS, ConfigEntries, ConfigEntry, ConfigEntryDisabler, ConfigEntryState, ConfigFlow
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockModule, mock_integration, mock_platform

from tests.native_mock_journal import Phase, Result, Snapshot
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_journal import MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

_T = TypeVar("_T")
_OFFLINE = "nc0_lifecycle_fixture"


@pytest.mark.parametrize("cut", ["disable", "remove", "remove-after-failed-unload"])  # type: ignore[untyped-decorator]
async def test_real_config_entry_manager_fences_exact_old_lease_before_handoff(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut: str,
) -> None:
    # Project tests normally mock reload. Restore only that real HA method.
    monkeypatch.setattr(hass.config_entries, "async_reload", ConfigEntries.async_reload.__get__(hass.config_entries))
    a = MockConfigEntry(domain=_OFFLINE, title="target")
    b = MockConfigEntry(domain=_OFFLINE, title="sibling")
    generations: dict[str, object] = {}
    stages: list[str] = []
    calls: list[str] = []
    watched = False

    async def setup(_hass: HomeAssistant, entry: ConfigEntry) -> bool:
        generations[entry.entry_id] = object()
        return True

    async def unload(manager_hass: HomeAssistant, entry: ConfigEntry) -> bool:
        if watched and entry is a:
            assert entry.state is ConfigEntryState.UNLOAD_IN_PROGRESS
            assert manager_hass.config_entries.async_get_entry(entry.entry_id) is entry
            assert entry.disabled_by is (ConfigEntryDisabler.USER if cut == "disable" else None)
            # Injected test ownership only. No product hook is installed.
            driver.fence()
            stages.append("unload-ingress")
            await asyncio.sleep(0)
            assert driver.snapshot() is None
            stages.append("unload-return")
            return cut != "remove-after-failed-unload"
        return True

    async def remove(manager_hass: HomeAssistant, entry: ConfigEntry) -> None:
        assert watched and entry is a and driver.snapshot() is None
        expected = ConfigEntryState.FAILED_UNLOAD if cut == "remove-after-failed-unload" else ConfigEntryState.NOT_LOADED
        assert entry.state is expected
        assert manager_hass.config_entries.async_get_entry(entry.entry_id) is None
        assert manager_hass.config_entries.async_get_entry(b.entry_id) is b
        stages.append("remove-after-delete")

    mock_integration(hass, MockModule(
        _OFFLINE, async_setup_entry=setup, async_unload_entry=unload, async_remove_entry=remove,
    ))
    mock_platform(hass, f"{_OFFLINE}.config_flow")
    monkeypatch.setitem(HANDLERS, _OFFLINE, ConfigFlow)
    a.add_to_hass(hass)
    b.add_to_hass(hass)
    assert await async_setup_component(hass, _OFFLINE, {})
    assert a.state is b.state is ConfigEntryState.LOADED
    a_generation, b_generation = generations[a.entry_id], generations[b.entry_id]
    a_dir, b_dir = tmp_path / "target", tmp_path / "sibling"
    a_dir.mkdir()
    b_dir.mkdir()
    b_resource = replace(ACTION.owner.resource, installation_id="isolated-sibling")
    b_owner = replace(ACTION.owner, resource=b_resource)
    b_action = replace(ACTION, action_id="independent-b", nonce="claim-b", owner=b_owner)
    b_initial = Snapshot(current_owners=(b_owner,))
    b_gate = replace(ELIGIBLE, selected_action=b_action, current_owner=b_owner)
    b_lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, b_dir, b_initial)
    sibling = DetachedPrepared(b_lease, b_initial, hass.async_add_executor_job, lambda: b_gate)
    loop = asyncio.get_running_loop()
    enter = asyncio.Event()
    release = threading.Event()
    submissions = 0
    gate = ELIGIBLE

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        attempt = submissions

        def run() -> _T:
            if attempt == 3:
                loop.call_soon_threadsafe(enter.set)
                assert release.wait(5)
            return work()

        return await hass.async_add_executor_job(run)

    a_lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, a_dir, BASE)
    driver = DetachedPrepared(a_lease, BASE, executor, lambda: gate, lambda: MARK_SCOPE)

    def fake_callback(_row: object) -> str:
        calls.append("unexpected")
        return "unexpected"

    async def attempt_handoff() -> bool:
        nonlocal gate
        assert (await driver.reserve(ACTION))[0] is Result.PREPARED
        gate = MARK
        allowance = await driver.mark_for_final(ACTION, MARK_SCOPE)
        assert allowance is not None
        gate = replace(MARK, expected_revision=2)
        if await driver.verify_final(allowance):
            driver.consume_final(allowance, ACTION, fake_callback)
            return True
        return False

    task = asyncio.create_task(attempt_handoff())
    try:
        try:
            assert (await sibling.reserve(b_action))[0] is Result.PREPARED
            b_before = sibling.snapshot()
            b_bytes = await hass.async_add_executor_job(b_lease.path.read_bytes)
            await asyncio.wait_for(enter.wait(), 5)
            a_bytes = await hass.async_add_executor_job(a_lease.path.read_bytes)
            watched = True
            if cut == "disable":
                assert await hass.config_entries.async_set_disabled_by(a.entry_id, ConfigEntryDisabler.USER)
                assert a.disabled_by is ConfigEntryDisabler.USER and str(a.state) == str(ConfigEntryState.NOT_LOADED)
                assert stages == ["unload-ingress", "unload-return"]
                assert generations[a.entry_id] is a_generation
                assert await hass.config_entries.async_set_disabled_by(a.entry_id, None)
                assert a.state is ConfigEntryState.LOADED and generations[a.entry_id] is not a_generation
                assert stages == ["unload-ingress", "unload-return"]
            else:
                assert await hass.config_entries.async_remove(a.entry_id) == {
                    "require_restart": cut == "remove-after-failed-unload",
                }
                assert hass.config_entries.async_get_entry(a.entry_id) is None
                assert stages == ["unload-ingress", "unload-return", "remove-after-delete"]
            assert not task.done() and driver.busy and driver.snapshot() is None
            assert await hass.async_add_executor_job(a_lease.path.read_bytes) == a_bytes
            with pytest.raises(FixtureUnavailable, match="already has a writer"):
                await hass.async_add_executor_job(SnapshotFile.reopen_expected, a_dir)
            assert b.state is ConfigEntryState.LOADED and generations[b.entry_id] is b_generation
            assert sibling.snapshot() is b_before and not sibling.busy
            assert await hass.async_add_executor_job(b_lease.path.read_bytes) == b_bytes
            assert not calls and submissions == 3
        finally:
            watched = False
            release.set()
            try:
                assert not await asyncio.wait_for(task, 5)
            finally:
                await driver.close()
    finally:
        await sibling.close()

    assert not calls and submissions == 4
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, a_dir)
    try:
        assert recovered.revision == 2 and recovered.claims == {ACTION.nonce}
        assert recovered.in_flight == {ACTION.owner.resource}
        row, = recovered.rows
        assert row.phase is Phase.DISPATCH_RISK and row.admission is None
        new_driver = DetachedPrepared(lease, recovered, hass.async_add_executor_job, lambda: gate, lambda: MARK_SCOPE)
    except BaseException:
        await hass.async_add_executor_job(lease.close)
        raise
    try:
        assert await new_driver.mark_for_final(ACTION, MARK_SCOPE) is None
    finally:
        await new_driver.close()
    sibling_lease, sibling_disk = await hass.async_add_executor_job(SnapshotFile.reopen_expected, b_dir)
    try:
        assert sibling_disk == b_before
    finally:
        await hass.async_add_executor_job(sibling_lease.close)
