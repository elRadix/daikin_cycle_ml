"""#2050: another async boundary, actual setup-rollback."""
import asyncio
from datetime import timedelta

from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from custom_components.daikin_cycle_ml import async_setup_entry, _async_rollback_entry_setup, async_remove_entry
from tests.test_v2_ha_lifecycle_e2e import _make_entry, _patch_platforms, _set_mono_state


async def test_rollback_drains_only_owned_tank_interval(hass, monkeypatch, freezer):
    _set_mono_state(hass)
    _patch_platforms(hass)
    entry = _make_entry(hass, "test_tank_interval_rollback")
    assert await async_setup_entry(hass, entry)
    c = entry.runtime_data
    usage = c.dhw_tank
    db = c.db
    entered, release, closing, unrelated_release = (asyncio.Event() for _ in range(4))
    tasks = []
    overlap = []
    rolled = False
    original = usage.one_off.async_tick
    real_close = db.async_close

    async def delayed_one_off(now, *, allow_start=True):
        task = asyncio.current_task()
        assert task is not None
        tasks.append(task)
        entered.set()
        await release.wait()
        return await original(now, allow_start=allow_start)

    async def close(*args, **kwargs):
        overlap.append(bool(tasks and not tasks[0].done()))
        closing.set()
        return await real_close(*args, **kwargs)

    monkeypatch.setattr(usage.one_off, "async_tick", delayed_one_off)
    monkeypatch.setattr(db, "async_close", close)
    unrelated = asyncio.create_task(unrelated_release.wait())
    try:
        # The real registered timer executes before a late setup rollback.
        dt = dt_util.utcnow() + timedelta(seconds=61)
        freezer.move_to(dt)
        async_fire_time_changed(hass, dt)
        await asyncio.wait_for(entered.wait(), 10)
        assert tasks and tasks[0].get_coro().__qualname__.endswith("DhwUsage._on_interval")
        rollback = asyncio.create_task(_async_rollback_entry_setup(c))
        try:
            try:
                await asyncio.wait_for(closing.wait(), 2)
            except TimeoutError:
                pass
        finally:
            release.set()
        await asyncio.wait_for(rollback, 10)
        rolled = True
        assert c.db is None
        await entry._async_process_on_unload(hass)
        await asyncio.gather(*tasks, return_exceptions=True)
        assert not unrelated.done(), "rollback must not cancel another task"
        assert overlap == [False], ("rollback closed DB before owned scheduled callback drained", overlap)
    finally:
        release.set()
        unrelated_release.set()
        if not rolled:
            await _async_rollback_entry_setup(c)
            await entry._async_process_on_unload(hass)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await unrelated
        await async_remove_entry(hass, entry)
