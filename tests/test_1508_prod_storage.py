"""Production SQLite contention with isolated synthetic databases (#1457, #1508)."""
from __future__ import annotations

import asyncio
import sqlite3
from unittest.mock import AsyncMock

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml import dhw_usage
from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_1457_dhw_sample_contention import EXPECTED, NOW, _sampler


async def test_backlog_keeps_original_minute_without_replaying_control(tmp_path, monkeypatch):
    db = tmp_path / "tank.db"
    async with aiosqlite.connect(db) as reader, aiosqlite.connect(db) as holder:
        await reader.execute("PRAGMA journal_mode=WAL")
        await ds.migrate_v36(reader)
        usage = _sampler(reader, monkeypatch, db)
        monkeypatch.setattr(ds, "sleep", AsyncMock())
        monkeypatch.setattr(ds, "SAMPLE_BUSY_TIMEOUT_S", 0)
        await holder.execute("BEGIN IMMEDIATE")
        for minute, value in enumerate((49.5, 47.5)):
            usage.coordinator.data.attrs[ATTR_DHW_TANK_TEMP] = value
            with pytest.raises(ds.SampleBusy):
                await usage.async_sample(NOW + 60 * minute)
        assert not usage.cache and await ds.fetch(reader, 0) == []
        usage._record_temperature_validation.assert_not_awaited()
        await holder.rollback()
        # A newer persisted value must win over the queued copy.
        newer = (EXPECTED[0] + 60, 48.5, 4)
        await ds.insert(holder, [newer])
        usage.coordinator.data.attrs[ATTR_DHW_TANK_TEMP] = 45.0
        assert await usage.async_sample(NOW + 120)
        rows = await ds.fetch(reader, 0)
        assert rows == usage.cache == [EXPECTED, newer, (EXPECTED[0] + 120, 45.0, 0)]
        assert not usage._pending_samples
        usage._record_temperature_validation.assert_awaited_once()
        usage.coordinator.data.attrs[ATTR_DHW_TANK_TEMP] = 44.0
        assert await usage.async_sample(NOW + 180)
        assert usage.cache == await ds.fetch(reader, 0)
        assert len(usage.cache) == 4


async def test_bounded_queue_replaces_same_minute_and_expires_oldest(tmp_path, monkeypatch, caplog):
    db = tmp_path / "tank.db"
    async with aiosqlite.connect(db) as reader:
        await ds.migrate_v36(reader)
        usage = _sampler(reader, monkeypatch, db)
        monkeypatch.setattr(dhw_usage, "MAX_PENDING_MINUTES", 1)
        with monkeypatch.context() as m:
            m.setattr(ds, "insert_live", AsyncMock(side_effect=ds.SampleBusy("busy")))
            for delta in [0, 60, 61]:
                with pytest.raises(ds.SampleBusy):
                    await usage.async_sample(NOW + delta)
        assert "oldest minute discarded" in caplog.text
        assert list(usage._pending_samples) == [EXPECTED[0] + 60]
        with monkeypatch.context() as m:
            tick = AsyncMock()
            m.setattr(usage.one_off, "async_tick", tick)
            m.setattr(usage, "async_sample", AsyncMock(return_value=False))
            await usage._on_interval()
            assert tick.await_args.kwargs == {"allow_start": False}
        usage.coordinator.data.attrs[ATTR_DHW_TANK_TEMP] = 41.0
        assert await usage.async_sample(NOW + 62)
        assert usage.cache == await ds.fetch(reader, 0) == [(EXPECTED[0] + 60, 41.0, 4)]
        assert not usage._pending_samples


async def test_locked_commit_is_never_enqueued_or_repeated(tmp_path, monkeypatch):
    db = tmp_path / "tank.db"
    async with aiosqlite.connect(db) as reader:
        await ds.migrate_v36(reader)
        usage = _sampler(reader, monkeypatch, db)
        commit = AsyncMock(side_effect=sqlite3.OperationalError("database is locked"))
        monkeypatch.setattr(aiosqlite.Connection, "commit", commit)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            await usage.async_sample(NOW)
        commit.assert_awaited_once()
        assert not usage.cache and not usage._pending_samples
        assert not await ds.fetch(reader, 0)


@pytest.mark.parametrize("kind", ["runtime_acc", "energy_acc"])
async def test_wal_counter_ignores_stale_read_snapshot_and_orders_saves(tmp_path, kind):
    db = CycleDB(tmp_path / "heat.db", journal_mode="wal")
    await db.async_open()
    key = f"{kind}.2026-12-22"
    try:
        conn = db._require()
        await conn.execute("CREATE TABLE model_state (key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
        await db.async_set_model_state(key, 1)
        await conn.execute("BEGIN")
        assert await db.async_get_model_state(key) == 1
        async with aiosqlite.connect(db.path) as peer:
            await peer.execute("INSERT INTO model_state VALUES ('other', '1', 0)")
            await peer.commit()
            await peer.execute("BEGIN IMMEDIATE")
            first = asyncio.create_task(db.async_set_model_state(key, 2))
            await asyncio.sleep(0)
            last = asyncio.create_task(db.async_set_model_state(key, 3))
            try:
                assert await asyncio.wait_for(db.async_get_model_state(key), 2) == 1
                assert not first.done() and not last.done()
            finally:
                await peer.rollback()
                await asyncio.gather(first, last)
        assert conn.in_transaction
        await conn.rollback()
        assert await db.async_get_model_state(key) == 3
    finally:
        await db.async_close()


async def test_wal_memory_counter_keeps_its_connection():
    db = CycleDB(":memory:", journal_mode="wal")
    await db.async_open()
    try:
        await db._require().execute("CREATE TABLE model_state (key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
        await db.async_set_model_state("runtime_acc.test", 9)
        assert await db.async_get_model_state("runtime_acc.test") == 9
    finally:
        await db.async_close()
