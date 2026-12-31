"""Protect real temporary SQLite handles and paths across entry lifecycle."""
from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import pytest
from homeassistant.exceptions import ConfigEntryNotReady
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components import daikin_cycle_ml as component
from custom_components.daikin_cycle_ml.const import DB_FILENAME_TEMPLATE, DOMAIN
from custom_components.daikin_cycle_ml.storage.db import CycleDB


def _entry(hass, entry_id):
    entry = MockConfigEntry(domain=DOMAIN, entry_id=entry_id, title=entry_id)
    entry.add_to_hass(hass)
    return entry


def _path(tmp_path: Path, entry_id: str) -> Path:
    return tmp_path / ".storage" / DB_FILENAME_TEMPLATE.format(entry_id=entry_id)


@pytest.mark.parametrize("cancel", [False, True])
async def test_db_initialization_failure_closes_open_handle(
    hass, tmp_path, monkeypatch, cancel: bool,
) -> None:
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    db = CycleDB(tmp_path / ".storage" / "init.db", journal_mode="wal")
    coordinator = MagicMock(db=None)
    opened = asyncio.Event()
    parked = asyncio.Event()

    async def initialize():
        assert db.is_open
        opened.set()
        if cancel:
            await parked.wait()
        else:
            raise RuntimeError("initialization failed")

    monkeypatch.setattr(component, "CycleDB", lambda *a, **k: db)
    monkeypatch.setattr(db, "async_initialize", initialize)
    try:
        if cancel:
            task = asyncio.create_task(component._async_setup_database(hass, coordinator))
            await opened.wait()
            task.cancel("cancelled after SQLite open")
            with pytest.raises(asyncio.CancelledError, match="cancelled after SQLite open"):
                await task
        else:
            await component._async_setup_database(hass, coordinator)
        assert not db.is_open
        assert coordinator.db is None
    finally:
        await db.async_close()


@pytest.mark.parametrize("failure", ["not_ready", "cancel", "close_error"])
async def test_setup_retry_releases_only_this_entries_database(
    hass, tmp_path, monkeypatch, caplog, failure: str,
) -> None:
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    entry = _entry(hass, "retry")
    healthy = _entry(hass, "healthy")
    _path(tmp_path, "healthy").parent.mkdir(exist_ok=True)
    healthy_db = CycleDB(_path(tmp_path, "healthy"), journal_mode="wal")
    await healthy_db.async_initialize()
    healthy.runtime_data = MagicMock(db=healthy_db)
    databases: list[CycleDB] = []
    coordinators: list[MagicMock] = []
    refresh_started = asyncio.Event()
    park = asyncio.Event()
    not_ready = ConfigEntryNotReady("setup retry fixture")

    async def open_temp(_hass, coordinator, _entry):
        db = CycleDB(_path(tmp_path, _entry.entry_id), journal_mode="wal")
        await db.async_initialize()
        coordinator.db = db
        databases.append(db)
        if failure == "close_error" and len(databases) == 1:
            close = db.async_close

            async def close_then_fail():
                await close()
                raise RuntimeError("close fixture")

            monkeypatch.setattr(db, "async_close", close_then_fail)

    def build(*_):
        coordinator = MagicMock(db=None, room_rules=None, room_targets=None)
        attempt = len(coordinators)

        async def first_refresh():
            if attempt == 2:
                return
            if failure == "cancel":
                refresh_started.set()
                await park.wait()
            else:
                raise not_ready

        for hook in (
            "async_reload_user_datasheets", "async_setup_alert_persistence",
            "async_setup_maintenance", "async_setup_baseline_persistence",
            "async_setup_kmeans", "async_setup_kmeans_backfill", "async_setup_status_updates",
            "async_setup_stooklijn", "_async_flush_accumulators", "_async_persist_last_alert_sent",
            "_async_stop_bounded_refreshes",
        ):
            setattr(coordinator, hook, AsyncMock())
        coordinator.async_config_entry_first_refresh = first_refresh
        coordinators.append(coordinator)
        return coordinator

    monkeypatch.setattr(component, "DaikinCycleMLCoordinator", build)
    monkeypatch.setattr(component, "_async_setup_database", open_temp)
    for hook in (
        "_async_backfill_quality", "_async_rescore_quality", "_async_hydrate_store", "async_setup_control",
    ):
        monkeypatch.setattr(component, hook, AsyncMock())
    monkeypatch.setattr(component, "tracker_of", lambda _coord: None)
    monkeypatch.setattr(hass.config_entries, "async_forward_entry_setups", AsyncMock())
    monkeypatch.setattr(hass.config_entries, "async_unload_platforms", AsyncMock(return_value=True))

    try:
        for _ in range(2):
            if failure == "cancel":
                task = asyncio.create_task(component.async_setup_entry(hass, entry))
                await refresh_started.wait()
                refresh_started.clear()
                task.cancel("cancelled during first refresh")
                with pytest.raises(asyncio.CancelledError, match="cancelled during first refresh"):
                    await task
            else:
                with pytest.raises(ConfigEntryNotReady) as err:
                    await component.async_setup_entry(hass, entry)
                assert err.value is not_ready
            assert not hasattr(entry, "runtime_data")
            assert coordinators[-1].db is None
            assert not databases[-1].is_open
            assert healthy.runtime_data.db is healthy_db and healthy_db.is_open
        assert await component.async_setup_entry(hass, entry)
        assert entry.runtime_data is coordinators[-1]
        assert databases[-1].is_open
        assert await component.async_unload_entry(hass, entry)
        assert not databases[-1].is_open
        assert healthy_db.is_open
        if failure == "close_error":
            assert "Failed closing Cycle DB" in caplog.text
    finally:
        for db in databases:
            if db.is_open:
                await CycleDB.async_close(db)
        await healthy_db.async_close()


@pytest.mark.parametrize("during_removal", [False, True])
async def test_orphan_sweep_never_selects_configured_entry_still_opening(
    hass, tmp_path, monkeypatch, during_removal: bool,
) -> None:
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    _entry(hass, "opening")
    _entry(hass, "unloaded")
    _entry(hass, "another")
    opening = _path(tmp_path, "opening")
    unloaded = _path(tmp_path, "unloaded")
    orphan = _path(tmp_path, "orphan")
    live = _path(tmp_path, "sidecar")
    opening.parent.mkdir(exist_ok=True)
    unloaded.touch()
    orphan.touch()
    live.touch()
    live.with_name(live.name + "-wal").write_bytes(b"synthetic WAL data")
    picked = []
    real_unlink = Path.unlink

    def record_unlink(path: Path, missing_ok: bool = False) -> None:
        if path.exists():
            picked.append(path.name)
        real_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", record_unlink)

    # First pragma in CycleDB.async_open(), before enabling WAL.
    async with aiosqlite.connect(opening) as db:
        async with db.execute("PRAGMA foreign_keys=ON"):
            pass
        assert opening.stat().st_size == 0
        assert not opening.with_name(opening.name + "-wal").exists()
        assert not opening.with_name(opening.name + "-shm").exists()
        if during_removal:
            await component.async_remove_entry(hass, MockConfigEntry(domain=DOMAIN, entry_id="removed"))
        else:
            await component._async_cleanup_orphan_dbs(hass)
        assert picked == [orphan.name]
        assert not orphan.exists()
        assert opening.exists() and unloaded.exists()
        assert live.exists() and live.with_name(live.name + "-wal").exists()


async def test_cancelling_sweep_does_not_race_the_next_database_open(
    hass, tmp_path, monkeypatch,
) -> None:
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    _entry(hass, "sweeping")
    scan_entered = asyncio.Event()
    release_scan = asyncio.Event()
    candidate_created = asyncio.Event()
    open_called = asyncio.Event()
    executor = hass.async_add_executor_job
    real_open = CycleDB.async_open

    async def pause_scan(fn, *args):
        if fn.__name__ == "_scan":
            scan_entered.set()
            await release_scan.wait()
        return await executor(fn, *args)

    def build_db(*args, **kwargs):
        candidate = CycleDB(*args, **kwargs)
        candidate_created.set()
        return candidate

    async def observe_open(db):
        open_called.set()
        await real_open(db)

    monkeypatch.setattr(hass, "async_add_executor_job", pause_scan)
    monkeypatch.setattr(component, "CycleDB", build_db)
    monkeypatch.setattr(CycleDB, "async_open", observe_open)
    sweep = asyncio.create_task(component._async_cleanup_orphan_dbs(hass))
    setup = None
    coordinator = MagicMock(db=None)
    try:
        await asyncio.wait_for(scan_entered.wait(), timeout=3)
        sweep.cancel()
        with pytest.raises(asyncio.CancelledError):
            await sweep
        # A new entry is registered after the running scan's owner snapshot.
        entry = _entry(hass, "new")
        setup = asyncio.create_task(component._async_setup_database(hass, coordinator, entry))
        await asyncio.wait_for(candidate_created.wait(), timeout=3)
        assert not open_called.is_set()
    finally:
        release_scan.set()
        if setup is not None:
            await asyncio.wait_for(setup, timeout=5)
        if coordinator.db is not None:
            assert coordinator.db.is_open
            await coordinator.db.async_close()
    assert open_called.is_set()


async def test_first_refresh_failure_without_database_keeps_original_error(
    hass, tmp_path, monkeypatch,
) -> None:
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    entry = _entry(hass, "no-db")
    error = ConfigEntryNotReady("cannot refresh without source")
    coordinator = MagicMock(
        db=None,
        async_reload_user_datasheets=AsyncMock(),
        async_setup_alert_persistence=AsyncMock(),
        async_config_entry_first_refresh=AsyncMock(side_effect=error),
        _async_stop_bounded_refreshes=AsyncMock(),
    )
    monkeypatch.setattr(component, "DaikinCycleMLCoordinator", lambda *_: coordinator)
    monkeypatch.setattr(component, "_async_setup_database", AsyncMock())
    monkeypatch.setattr(component, "_async_rescore_quality", AsyncMock())
    with pytest.raises(ConfigEntryNotReady) as err:
        await component.async_setup_entry(hass, entry)
    assert err.value is error
    assert coordinator.db is None
    assert not hasattr(entry, "runtime_data")


@pytest.mark.parametrize("tracker_save_failed", [False, True])
async def test_platform_forwarding_failure_releases_only_failed_installation(
    hass, monkeypatch, caplog, tracker_save_failed: bool,
) -> None:
    from homeassistant.config_entries import ConfigEntryState
    from tests.test_574_blueprint_support import _setup

    healthy = await _setup(hass)
    healthy_db = healthy.runtime_data.db
    source = "sensor.failing_installation"
    assert (state := hass.states.get(healthy.data["source_sensor"])) is not None
    hass.states.async_set(source, state.state, state.attributes)
    victim = MockConfigEntry(
        domain=DOMAIN, title="failed install",
        data={**healthy.data, "source_sensor": source},
        options={**healthy.options, "status_update_enabled": True},
    )
    victim.add_to_hass(hass)
    forward = hass.config_entries.async_forward_entry_setups
    attempts = []

    async def fail_once(entry, platforms):
        if entry is victim and not attempts:
            coordinator = entry.runtime_data
            assert coordinator.db.is_open
            assert coordinator._maintenance_unsub is not None
            assert coordinator._status_update_unsub is not None
            attempts.append((coordinator, coordinator.db))
            if tracker_save_failed:
                tracker = component.tracker_of(coordinator)
                assert tracker is not None
                monkeypatch.setattr(
                    tracker._store, "async_save", AsyncMock(side_effect=OSError("test disk error"))
                )
            raise RuntimeError("synthetic platform forward failure")
        await forward(entry, platforms)

    monkeypatch.setattr(hass.config_entries, "async_forward_entry_setups", fail_once)
    try:
        assert not await hass.config_entries.async_setup(victim.entry_id)
        assert victim.state is ConfigEntryState.SETUP_ERROR
        old, old_db = attempts[0]
        assert not old_db.is_open
        assert old.db is None and not hasattr(victim, "runtime_data")
        assert old._maintenance_unsub is None
        assert old._baseline_save_unsub is None
        assert old._status_update_unsub is None
        tracker = component.tracker_of(old)
        assert tracker is not None and not tracker._unsubs
        assert healthy.runtime_data.db is healthy_db and healthy_db.is_open

        assert "synthetic platform forward failure" in caplog.text
        if tracker_save_failed:
            assert "Failed to remove control tracker after setup failure" in caplog.text

        assert await type(hass.config_entries).async_reload(hass.config_entries, victim.entry_id)
        assert victim.runtime_data is not old and victim.runtime_data.db.is_open
        assert healthy_db.is_open
    finally:
        # Keep the failing baseline regression itself free of leaked handles.
        if attempts:
            old, old_db = attempts[0]
            if old_db.is_open:
                await component.async_unload_entry(hass, victim)
                await old_db.async_close()
        await hass.config_entries.async_remove(victim.entry_id)
        await hass.config_entries.async_remove(healthy.entry_id)


@pytest.mark.parametrize("unload_refused", [False, True])
async def test_failure_after_forwarding_unloads_entities_before_reload(
    hass, monkeypatch, caplog, unload_refused,
):
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.helpers.entity_component import DATA_INSTANCES
    from tests.test_574_blueprint_support import _cycle_state, _setup

    healthy = await _setup(hass)
    healthy_id = _cycle_state(hass, healthy)
    sensor_platform = hass.data[DATA_INSTANCES]["sensor"]
    healthy_sensor = sensor_platform.get_entity(healthy_id)
    assert healthy_sensor is not None
    source = "sensor.failing_after_forward"
    assert (state := hass.states.get(healthy.data["source_sensor"])) is not None
    hass.states.async_set(source, state.state, state.attributes)
    victim = MockConfigEntry(
        domain=DOMAIN, title="failed install",
        data={**healthy.data, "source_sensor": source}, options=dict(healthy.options),
    )
    victim.add_to_hass(hass)
    watch = component.async_watch_trim
    attempts = []

    def fail_once(hass, entry):
        if entry is victim and not attempts:
            eid = _cycle_state(hass, entry)
            entity = sensor_platform.get_entity(eid)
            assert entity is not None and entity.coordinator is entry.runtime_data
            assert hass.states.get(eid).state not in ("unknown", "unavailable")
            attempts.append((eid, entity, entry.runtime_data))
            raise RuntimeError("synthetic post-forward watcher failure")
        watch(hass, entry)

    unload = hass.config_entries.async_unload_platforms

    async def report_failed_unload(entry, platforms):
        result = await unload(entry, platforms)
        return False if entry is victim else result

    monkeypatch.setattr(component, "async_watch_trim", fail_once)
    if unload_refused:
        with monkeypatch.context() as patch:
            patch.setattr(hass.config_entries, "async_unload_platforms", report_failed_unload)
            assert not await hass.config_entries.async_setup(victim.entry_id)
        assert "Failed to unload forwarded platforms after setup failure" in caplog.text
    else:
        assert not await hass.config_entries.async_setup(victim.entry_id)
    try:
        assert victim.state is ConfigEntryState.SETUP_ERROR
        assert attempts
        assert "synthetic post-forward watcher failure" in caplog.text
        eid, _, old = attempts[0]
        assert sensor_platform.get_entity(eid) is None
        assert hass.states.get(eid) is None or hass.states.get(eid).state == "unavailable"
        assert old.db is None and not hasattr(victim, "runtime_data")
        assert sensor_platform.get_entity(healthy_id) is healthy_sensor
        assert healthy_sensor.coordinator.db.is_open

        assert await type(hass.config_entries).async_reload(hass.config_entries, victim.entry_id)
        attached = sensor_platform.get_entity(eid)
        assert attached is not None and attached.coordinator is victim.runtime_data
        assert attached.coordinator is not old and attached.coordinator.db.is_open
        assert sensor_platform.get_entity(healthy_id) is healthy_sensor
    finally:
        if attempts:
            eid, entity, _ = attempts[0]
            if sensor_platform.get_entity(eid) is entity:
                await hass.config_entries.async_unload_platforms(victim, component.PLATFORMS)
        await hass.config_entries.async_remove(victim.entry_id)
        await hass.config_entries.async_remove(healthy.entry_id)
