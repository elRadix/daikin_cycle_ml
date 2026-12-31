"""Entry-local refresh ownership must stop before closing its database."""

import asyncio

import pytest

from custom_components.daikin_cycle_ml import coordinator as coordmod
from tests.test_588_card_setup import _setup, real_reload  # noqa: F401
from tests.test_1086_live_provider import blueprint


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_real_unload_retires_owned_rollup_before_close(hass, monkeypatch):
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    prior = getattr(coordinator, "_refresh_tasks", {}).get("rollups_7d")
    if prior is not None and not prior.done():
        done, _ = await asyncio.wait({prior}, timeout=10)
        assert prior in done

    entered, blocked, cleaned = asyncio.Event(), asyncio.Event(), asyncio.Event()
    unrelated = asyncio.create_task(blocked.wait())
    async def delayed_hmax(*args, **kwargs):
        entered.set()
        try:
            await blocked.wait()
        finally:
            # Async cleanup must finish before the database closes.
            await asyncio.sleep(0)
            assert coordinator.db.is_open
            cleaned.set()

    monkeypatch.setattr(coordinator, "_refresh_hmax_learned", delayed_hmax)
    monkeypatch.setattr(coordmod, "REFRESH_TICK_BUDGET_S", 0.001)
    task = None
    try:
        await coordinator._bounded_refresh("rollups_7d", coordinator._refresh_7d_rollups())
        task = coordinator._refresh_tasks["rollups_7d"]
        await asyncio.wait_for(entered.wait(), timeout=10)
        assert not task.done()
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert task.done() and cleaned.is_set()
        assert coordinator._refresh_tasks == {}
        assert not unrelated.done()

        async def late_refresh():
            pytest.fail("unloaded entry restarted its refresh")
        coro = late_refresh()
        await coordinator._bounded_refresh("late", coro)
        assert coro.cr_frame is None  # closed, not leaked or run
    finally:
        blocked.set()
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await unrelated
        if entry.state.value == "loaded":
            await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_unload_drains_active_waiter_without_hiding_ordinary_cancel(hass, monkeypatch):
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    entered, blocked = asyncio.Event(), asyncio.Event()

    async def refresh():
        entered.set()
        await blocked.wait()

    monkeypatch.setattr(coordmod, "REFRESH_TICK_BUDGET_S", 10.)
    waiter = asyncio.create_task(coordinator._bounded_refresh("owned", refresh()))
    try:
        await asyncio.wait_for(entered.wait(), timeout=10)
        assert not waiter.done()
        assert await hass.config_entries.async_unload(entry.entry_id)
        await asyncio.wait_for(waiter, timeout=1)
        assert not waiter.cancelled()
        assert coordinator._refresh_tasks == {}
    finally:
        blocked.set()
        await asyncio.gather(waiter, return_exceptions=True)
        if entry.state.value == "loaded":
            await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_cancelled_stop_waiter_does_not_recancel_owned_cleanup(hass, monkeypatch):
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    entered, cleanup_entered, release, completed = (asyncio.Event() for _ in range(4))

    async def refresh():
        entered.set()
        try:
            await asyncio.Future()
        finally:
            cleanup_entered.set()
            await release.wait()
            assert coordinator.db.is_open
            completed.set()

    monkeypatch.setattr(coordmod, "REFRESH_TICK_BUDGET_S", .001)
    await coordinator._bounded_refresh("owned", refresh())
    task = coordinator._refresh_tasks["owned"]
    await asyncio.wait_for(entered.wait(), 10)
    first = asyncio.create_task(coordinator._async_stop_bounded_refreshes())
    try:
        await asyncio.wait_for(cleanup_entered.wait(), 10)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        second = asyncio.create_task(coordinator._async_stop_bounded_refreshes())
        await asyncio.sleep(0)
        assert not task.done() and not second.done()
        release.set()
        await asyncio.wait_for(second, 10)
        assert completed.is_set() and task.cancelled()
        assert coordinator._refresh_tasks == {}
    finally:
        release.set()
        await asyncio.gather(first, return_exceptions=True)
        if entry.state.value == "loaded":
            assert await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_real_setup_rollback_drains_refresh_before_database_close(hass, monkeypatch):
    import json
    import custom_components.daikin_cycle_ml as component
    from homeassistant.exceptions import ConfigEntryNotReady
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from tests.test_588_card_setup import FIX, SRC, DOMAIN

    entered, cleaned = asyncio.Event(), asyncio.Event()
    seen = []
    park = asyncio.Event()

    async def fail_after_refresh(_hass, coordinator, _entry):
        db = coordinator.db
        async def refresh():
            entered.set()
            try:
                await park.wait()
            finally:
                await asyncio.sleep(0)
                assert db.is_open
                cleaned.set()
        await coordinator._bounded_refresh("rollback_owned", refresh())
        task = coordinator._refresh_tasks["rollback_owned"]
        await asyncio.wait_for(entered.wait(), 10)
        seen.append((coordinator, db, task))
        raise ConfigEntryNotReady("deliberate setup rollback fixture")

    monkeypatch.setattr(component, "_async_finish_entry_setup", fail_after_refresh)
    monkeypatch.setattr(coordmod, "REFRESH_TICK_BUDGET_S", .001)
    hass.states.async_set(SRC, "Online", json.loads(FIX.read_text())["source"]["attributes"])
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": SRC, "model": "erga08evh7"},
                            options={"compressor_rps_threshold": 3})
    entry.add_to_hass(hass)
    try:
        assert not await hass.config_entries.async_setup(entry.entry_id)
        assert len(seen) == 1
        coordinator, db, task = seen[0]
        assert cleaned.is_set() and task.done()
        assert coordinator._refresh_tasks == {} and coordinator.db is None
        assert not db.is_open and not hasattr(entry, "runtime_data")
    finally:
        park.set()
        for _, _, task in seen:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_refused_platform_unload_leaves_refresh_admission_and_database_live(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import async_unload_entry
    from unittest.mock import AsyncMock

    entry = await _setup(hass)
    coordinator = entry.runtime_data
    entered, park, second = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def refresh():
        entered.set()
        await park.wait()

    async def new_refresh():
        second.set()

    monkeypatch.setattr(coordmod, "REFRESH_TICK_BUDGET_S", .001)
    await coordinator._bounded_refresh("owned", refresh())
    task = coordinator._refresh_tasks["owned"]
    try:
        await asyncio.wait_for(entered.wait(), 10)
        with monkeypatch.context() as patch:
            patch.setattr(hass.config_entries, "async_unload_platforms", AsyncMock(return_value=False))
            assert not await async_unload_entry(hass, entry)
        assert coordinator.db.is_open and not task.done()
        assert not getattr(coordinator, "_refresh_stopping", False)
        await coordinator._bounded_refresh("still_allowed", new_refresh())
        await asyncio.wait_for(second.wait(), 10)
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert task.cancelled() and not coordinator.db.is_open
    finally:
        park.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if entry.state.value == "loaded":
            assert await hass.config_entries.async_unload(entry.entry_id)
