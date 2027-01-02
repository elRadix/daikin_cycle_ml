"""#2050: the actual scheduled tank callback must finish before unload closes its DB."""
import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from custom_components.daikin_cycle_ml import async_setup_entry, async_unload_entry, async_remove_entry
from tests.test_v2_ha_lifecycle_e2e import _make_entry, _patch_platforms, _set_mono_state


@pytest.mark.parametrize("delay", [False, True])
async def test_interval_owner_stops_before_database_closes(hass, monkeypatch, freezer, delay):
    _set_mono_state(hass)
    _patch_platforms(hass)
    entry = _make_entry(hass, "test_tank_interval_unload")
    assert await async_setup_entry(hass, entry)
    c = entry.runtime_data
    usage = c.dhw_tank
    db = c.db
    entered, release, finished, closing = (asyncio.Event() for _ in range(4))
    tasks = []
    overlap = []
    unloaded = False
    original = usage.repair.async_run
    real_close = db.async_close

    async def delayed_repair(now):
        task = asyncio.current_task()
        assert task is not None
        tasks.append(task)
        entered.set()
        try:
            if delay:
                await release.wait()
            return await original(now)
        finally:
            finished.set()

    async def close(*args, **kwargs):
        overlap.append(bool(tasks and not tasks[0].done()))
        closing.set()
        return await real_close(*args, **kwargs)

    monkeypatch.setattr(usage.repair, "async_run", delayed_repair)
    monkeypatch.setattr(db, "async_close", close)
    try:
        # Actual HA time interval registration, not a manually called coroutine.
        dt = dt_util.utcnow() + timedelta(seconds=61)
        freezer.move_to(dt)
        async_fire_time_changed(hass, dt)
        await asyncio.wait_for(entered.wait(), 10)
        assert tasks and tasks[0].get_coro().__qualname__.endswith("DhwUsage._on_interval")
        if not delay:
            await asyncio.wait_for(asyncio.shield(tasks[0]), 10)
        unload = asyncio.create_task(async_unload_entry(hass, entry))
        try:
            # Give unload a bounded chance to reach DB close or finish
            # cancellation of the already-dispatched callback.
            try:
                await asyncio.wait_for(closing.wait(), 2)
            except TimeoutError:
                pass
        finally:
            release.set()
        assert await asyncio.wait_for(unload, 10)
        unloaded = True
        await entry._async_process_on_unload(hass)
        await asyncio.wait_for(finished.wait(), 10)
        await asyncio.gather(*tasks, return_exceptions=True)
        assert overlap == [False], ("database closed while scheduled tank callback was still running", overlap)
    finally:
        release.set()
        if not unloaded:
            assert await async_unload_entry(hass, entry)
            await entry._async_process_on_unload(hass)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await async_remove_entry(hass, entry)


@pytest.mark.parametrize("already_cancelling", [False, True])
async def test_interval_cancel_cleanup_survives_unload_retry(hass, monkeypatch, freezer, already_cancelling):
    """Retried unload must join the same child cleanup, never cancel it twice."""
    _set_mono_state(hass)
    _patch_platforms(hass)
    entry = _make_entry(hass, "test_tank_interval_retry")
    assert await async_setup_entry(hass, entry)
    c = entry.runtime_data
    usage = c.dhw_tank
    db = c.db
    entered, cancelled, release, closing = (asyncio.Event() for _ in range(4))
    tasks = []
    overlap = []
    cancellations = []
    unloaded = False
    real_close = db.async_close

    async def delayed_repair(now):
        task = asyncio.current_task()
        assert task is not None
        tasks.append(task)
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancellations.append(task.cancelling())
            cancelled.set()
            await release.wait()
            raise

    async def close(*args, **kwargs):
        overlap.append(bool(tasks and not tasks[0].done()))
        closing.set()
        return await real_close(*args, **kwargs)

    monkeypatch.setattr(usage.repair, "async_run", delayed_repair)
    monkeypatch.setattr(db, "async_close", close)
    try:
        dt = dt_util.utcnow() + timedelta(seconds=61)
        freezer.move_to(dt)
        async_fire_time_changed(hass, dt)
        await asyncio.wait_for(entered.wait(), 10)
        if already_cancelling:
            tasks[0].cancel()
            await asyncio.wait_for(cancelled.wait(), 10)
        unload = asyncio.create_task(async_unload_entry(hass, entry))
        await asyncio.wait_for(cancelled.wait(), 10)
        # Both paths reach the same retained drain before the first caller exits.
        for _ in range(100):
            if usage._interval_stopping:
                break
            await asyncio.sleep(0)
        assert usage._interval_stopping and not closing.is_set()
        unload.cancel()
        with pytest.raises(asyncio.CancelledError):
            await unload
        assert not tasks[0].done() and not closing.is_set()
        retry = asyncio.create_task(async_unload_entry(hass, entry))
        release.set()
        assert await asyncio.wait_for(retry, 10)
        unloaded = True
        await entry._async_process_on_unload(hass)
        await asyncio.gather(*tasks, return_exceptions=True)
        assert cancellations == [1] and overlap == [False]
    finally:
        release.set()
        if not unloaded:
            assert await async_unload_entry(hass, entry)
            await entry._async_process_on_unload(hass)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await async_remove_entry(hass, entry)


async def test_refused_platform_unload_keeps_tank_interval_active(hass, monkeypatch, freezer):
    """A refused unload has not surrendered the entry or its scheduled callback."""
    _set_mono_state(hass)
    _patch_platforms(hass)
    entry = _make_entry(hass, "test_tank_interval_refused")
    assert await async_setup_entry(hass, entry)
    c = entry.runtime_data
    usage = c.dhw_tank
    entered, release = asyncio.Event(), asyncio.Event()
    tasks = []
    unloaded = False
    original = usage.repair.async_run

    async def delayed_repair(now):
        task = asyncio.current_task()
        assert task is not None
        tasks.append(task)
        entered.set()
        await release.wait()
        return await original(now)

    monkeypatch.setattr(usage.repair, "async_run", delayed_repair)
    try:
        dt = dt_util.utcnow() + timedelta(seconds=61)
        freezer.move_to(dt)
        async_fire_time_changed(hass, dt)
        await asyncio.wait_for(entered.wait(), 10)
        hass.config_entries.async_unload_platforms = AsyncMock(return_value=False)
        assert not await async_unload_entry(hass, entry)
        assert not usage._interval_stopping and not tasks[0].done()
        assert c.db._require() is not None
        release.set()
        await asyncio.wait_for(asyncio.shield(tasks[0]), 10)
        _patch_platforms(hass)
        assert await async_unload_entry(hass, entry)
        unloaded = True
        await entry._async_process_on_unload(hass)
        # A queued or previously captured callback cannot restart the stopped usage.
        await usage._on_interval()
        assert len(tasks) == 1
    finally:
        release.set()
        _patch_platforms(hass)
        if not unloaded:
            assert await async_unload_entry(hass, entry)
            await entry._async_process_on_unload(hass)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await async_remove_entry(hass, entry)


async def test_interval_unload_waits_for_real_live_commit(hass, monkeypatch, freezer):
    """The owned callback's shielded SQLite commit and private writer must finish before shared DB close."""
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    import aiosqlite
    from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
    from custom_components.daikin_cycle_ml.storage import dhw_samples as ds, write_admission

    _set_mono_state(hass)
    state = hass.states.get("sensor.althermasensors")
    assert state is not None
    hass.states.async_set(state.entity_id, state.state, {**state.attributes, ATTR_DHW_TANK_TEMP: 49.0})
    _patch_platforms(hass)
    entry = _make_entry(hass, "test_tank_interval_commit")
    assert await async_setup_entry(hass, entry)
    c = entry.runtime_data
    usage = c.dhw_tank
    db = c.db
    entered, release, committed, writer_closed, closing = (asyncio.Event() for _ in range(5))
    real_close, real_connect = db.async_close, aiosqlite.connect
    close_evidence = []
    unloaded = False

    @asynccontextmanager
    async def open_traced(path, *, timeout):
        writer = None
        try:
            async with real_connect(path, timeout=timeout) as writer:
                real_commit = writer.commit

                async def delay_commit():
                    assert writer.in_transaction
                    entered.set()
                    await release.wait()
                    await real_commit()
                    committed.set()

                monkeypatch.setattr(writer, "commit", delay_commit)
                yield writer
        finally:
            # CancelledError unwinds the async context. Verify the actual
            # connection is closed, rather than relying on normal fallthrough.
            assert writer is not None
            with pytest.raises(ValueError, match="Connection closed|no active connection"):
                await writer.execute_fetchall("SELECT 1")
            writer_closed.set()

    async def close(*args, **kwargs):
        close_evidence.append((committed.is_set(), writer_closed.is_set(),
                               write_admission.for_path(db.path).locked()))
        closing.set()
        return await real_close(*args, **kwargs)

    monkeypatch.setattr(ds, "aiosqlite", SimpleNamespace(connect=open_traced))
    monkeypatch.setattr(db, "async_close", close)
    try:
        dt = dt_util.utcnow() + timedelta(seconds=61)
        freezer.move_to(dt)
        attrs = {**c.data.attrs, ATTR_DHW_TANK_TEMP: 49.0}
        hass.states.async_set("sensor.althermasensors", "heating", attrs)
        c.data.attrs = attrs
        c.data.last_success_ts = dt.timestamp()
        async_fire_time_changed(hass, dt)
        await asyncio.wait_for(entered.wait(), 10)
        task, = usage._interval_tasks
        unload = asyncio.create_task(async_unload_entry(hass, entry))
        try:
            for _ in range(100):
                if task.cancelling():
                    break
                await asyncio.sleep(0)
            assert task.cancelling() and not closing.is_set() and not committed.is_set()
        finally:
            release.set()
        assert await asyncio.wait_for(unload, 10)
        unloaded = True
        drain = usage._interval_drain
        await entry._async_process_on_unload(hass)
        usage.stop()
        usage.stop()
        assert usage._interval_drain is drain and not usage._interval_tasks and usage._interval_unsub is None
        assert close_evidence == [(True, True, False)]
        # Reopen the real same file, not a mock: the bounded commit persisted once.
        async with real_connect(db.path) as observer:
            assert [tuple(row) for row in await observer.execute_fetchall("PRAGMA quick_check")] == [("ok",)]
            minute = int(dt.timestamp()) // 60 * 60
            rows = await ds.fetch(observer, minute, until=minute)
            assert len(rows) == 1 and rows[0][1] == 49.0
    finally:
        release.set()
        if not unloaded:
            assert await async_unload_entry(hass, entry)
            await entry._async_process_on_unload(hass)
        await async_remove_entry(hass, entry)
