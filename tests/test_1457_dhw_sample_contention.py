"""Use independent SQLite writers to exercise the one-minute DHW sampler."""
from __future__ import annotations

import asyncio
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml import dhw_usage
from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.engine import dhw_tank
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from custom_components.daikin_cycle_ml.storage.db import CycleDB

NOW = 1_766_000_045.0
EXPECTED = (float(int(NOW) // dhw_tank.STEP_S * dhw_tank.STEP_S), 49.5, dhw_tank.OBSERVED)


def _sampler(conn, monkeypatch, path):
    coordinator = SimpleNamespace(
        db=SimpleNamespace(_require=lambda: conn, path=str(path)),
        data=SimpleNamespace(attrs={ATTR_DHW_TANK_TEMP: 49.5}, state="idle"),
    )
    usage = dhw_usage.DhwUsage(None, coordinator)
    usage.last_prune = NOW
    monkeypatch.setattr(usage, "_tank_observation", lambda: (49.5, NOW - 10, "sensor.tank"))
    monkeypatch.setattr(usage, "_record_temperature_validation", AsyncMock())
    monkeypatch.setattr(usage, "refresh", lambda _now: None)
    return usage


@pytest.mark.parametrize("outcome", ["released", "exhausted", "cancelled"])
async def test_live_sampling_with_real_writer_contention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str,
) -> None:
    db = tmp_path / "tank.db"
    async with aiosqlite.connect(db, timeout=0) as writer, aiosqlite.connect(db, timeout=0) as holder:
        await ds.migrate_v36(writer)
        await holder.execute("BEGIN IMMEDIATE")
        usage = _sampler(writer, monkeypatch, db)
        attempts: list[float] = []
        entered = asyncio.Event()
        async def pause(delay: float) -> None:
            attempts.append(delay)
            # Later state cannot become the saved sample after a retry.
            usage.coordinator.data.attrs[ATTR_DHW_TANK_TEMP] = 43.0
            if outcome == "released":
                await holder.rollback()
            if outcome == "cancelled":
                entered.set()
                await asyncio.Future()
        monkeypatch.setattr(ds, "sleep", pause)
        if outcome == "released":
            assert await usage.async_sample(NOW)
            assert usage.cache == [EXPECTED]
            assert await ds.fetch(writer, 0) == [EXPECTED]
            assert attempts == [ds.SAMPLE_RETRY_DELAYS_S[0]]
        elif outcome == "exhausted":
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                await usage.async_sample(NOW)
            assert attempts == list(ds.SAMPLE_RETRY_DELAYS_S)
        else:
            task = asyncio.create_task(usage.async_sample(NOW))
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        if outcome != "released":
            await holder.rollback()
            assert await ds.fetch(writer, 0) == []
            assert usage.cache == []


async def test_noncontention_failure_is_not_retried(tmp_path, monkeypatch):
    db = tmp_path / "missing_table.db"
    async with aiosqlite.connect(db) as conn:
        pause = AsyncMock()
        monkeypatch.setattr(ds, "sleep", pause)
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            await _sampler(conn, monkeypatch, db).async_sample(NOW)
        pause.assert_not_awaited()


async def test_exhausted_sample_does_not_skip_scheduler_tick(tmp_path, monkeypatch, caplog):
    db = tmp_path / "tank.db"
    async with aiosqlite.connect(db, timeout=0) as writer, aiosqlite.connect(db, timeout=0) as holder:
        await ds.migrate_v36(writer)
        await holder.execute("BEGIN IMMEDIATE")
        usage = _sampler(writer, monkeypatch, db)
        tick, backfill, pause = AsyncMock(), AsyncMock(return_value=False), AsyncMock()
        monkeypatch.setattr(usage.one_off, "async_tick", tick)
        monkeypatch.setattr(usage, "_maybe_backfill", backfill)
        monkeypatch.setattr(usage, "move_due_soon", lambda _now: False)
        monkeypatch.setattr(dhw_usage, "time", SimpleNamespace(time=lambda: NOW))
        monkeypatch.setattr(ds, "sleep", pause)
        usage.schedule_ts = usage.profile_ts = NOW
        await usage._on_interval()
        assert "1 minute(s) queued for retry: database is locked" in caplog.text
        assert "tank sample not stored" not in caplog.text
        assert pause.await_count == len(ds.SAMPLE_RETRY_DELAYS_S) == 7
        tick.assert_awaited_once_with(NOW, allow_start=False)
        backfill.assert_not_awaited()
        assert usage.cache == []
        await holder.rollback()


async def test_interval_scheduler_database_failure_is_logged(tmp_path, monkeypatch, caplog):
    db = tmp_path / "tank.db"
    async with aiosqlite.connect(db) as conn:
        await ds.migrate_v36(conn)
        usage = _sampler(conn, monkeypatch, db)
        monkeypatch.setattr(usage, "async_sample", AsyncMock(return_value=True))
        monkeypatch.setattr(
            usage.one_off, "async_tick", AsyncMock(side_effect=sqlite3.OperationalError("disk I/O error"))
        )
        await usage._on_interval()
        assert "hot-water scheduled processing could not finish: disk I/O error" in caplog.text
        assert "tank sample not stored" not in caplog.text


async def test_cancel_during_pending_sql_cannot_leak_into_shared_commit(tmp_path, monkeypatch):
    """Use production's 5 s shared WAL connection and cancel after SQLite starts INSERT."""
    db = tmp_path / "tank.db"
    shared = CycleDB(db, journal_mode="wal")
    await shared.async_open()
    writer = shared._require()
    started = asyncio.Event()
    loop = asyncio.get_running_loop()
    tick = AsyncMock()
    sampler_conn = None

    def trace(sql):
        if sql.startswith("INSERT OR REPLACE INTO dhw_tank_samples"):
            loop.call_soon_threadsafe(started.set)

    @asynccontextmanager
    async def open_traced(path, *, timeout):
        nonlocal sampler_conn
        assert timeout == ds.SAMPLE_BUSY_TIMEOUT_S
        # Extend only the test connection's wait so the test cannot race it.
        async with aiosqlite.connect(path, timeout=5) as conn:
            sampler_conn = conn
            await conn.set_trace_callback(trace)
            yield conn

    try:
        assert [tuple(row) for row in await writer.execute_fetchall("PRAGMA busy_timeout")] == [(5000,)]
        assert [tuple(row) for row in await writer.execute_fetchall("PRAGMA journal_mode")] == [("wal",)]
        await ds.migrate_v36(writer)
        await writer.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
        await writer.commit()
        async with aiosqlite.connect(db) as holder, aiosqlite.connect(db) as observer:
            await holder.execute("BEGIN IMMEDIATE")
            usage = _sampler(writer, monkeypatch, db)
            monkeypatch.setattr(usage.one_off, "async_tick", tick)
            monkeypatch.setattr(ds, "aiosqlite", SimpleNamespace(connect=open_traced))
            pending = asyncio.create_task(usage._on_interval())
            try:
                await asyncio.wait_for(started.wait(), 2)
                # Read completes even though a writer still holds the lock.
                assert await asyncio.wait_for(ds.fetch(writer, 0), 2) == []
                assert not pending.done()
            finally:
                pending.cancel()
                # Allow the still-queued driver operation to finish after cancel.
                await holder.rollback()
                with pytest.raises(asyncio.CancelledError):
                    await pending
            assert sampler_conn is not None
            with pytest.raises(ValueError, match="Connection closed|no active connection"):
                await sampler_conn.execute_fetchall("SELECT 1")
            assert not writer.in_transaction
            assert await ds.fetch(writer, 0) == []
            assert usage.cache == []
            tick.assert_not_awaited()
            await writer.execute("INSERT INTO unrelated VALUES (1)")
            await writer.commit()
            assert await ds.fetch(observer, 0) == []
            assert await observer.execute_fetchall("SELECT id FROM unrelated") == [(1,)]
    finally:
        await shared.async_close()


@pytest.mark.parametrize("cancel_count", [1, 2])
async def test_cancel_after_commit_submitted_keeps_sample_and_cache_in_sync(tmp_path, monkeypatch, cancel_count):
    db = tmp_path / "tank.db"
    async with aiosqlite.connect(db) as writer:
        await ds.migrate_v36(writer)
        committing = asyncio.Event()
        release = asyncio.Event()
        real_commit = aiosqlite.Connection.commit

        async def hold_commit(conn):
            assert conn is not writer
            committing.set()
            await release.wait()
            await real_commit(conn)

        monkeypatch.setattr(aiosqlite.Connection, "commit", hold_commit)
        usage = _sampler(writer, monkeypatch, db)
        pending = asyncio.create_task(usage.async_sample(NOW))
        try:
            await asyncio.wait_for(committing.wait(), 2)
            for _ in range(cancel_count):
                pending.cancel()
                await asyncio.sleep(0)
                assert not pending.done()
            assert usage.cache == []
            assert await ds.fetch(writer, 0) == []
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert usage.cache == [EXPECTED]
        assert await ds.fetch(writer, 0) == [EXPECTED]


async def test_commit_failure_rolls_back_without_publishing_a_sample(tmp_path, monkeypatch):
    db = tmp_path / "tank.db"
    async with aiosqlite.connect(db) as writer:
        await ds.migrate_v36(writer)
        commit = AsyncMock(side_effect=sqlite3.OperationalError("disk I/O error"))
        monkeypatch.setattr(aiosqlite.Connection, "commit", commit)
        usage = _sampler(writer, monkeypatch, db)
        with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
            await usage.async_sample(NOW)
        commit.assert_awaited_once()
        assert usage.cache == []
        assert not writer.in_transaction
        assert await ds.fetch(writer, 0) == []


async def test_sampling_skips_validation_when_coordinator_db_is_cleared(tmp_path, monkeypatch):
    """The isolated write can finish after coordinator setup has rolled back."""
    db = tmp_path / "tank.db"
    async with aiosqlite.connect(db) as writer:
        await ds.migrate_v36(writer)
        usage = _sampler(writer, monkeypatch, db)
        real_validation = dhw_usage.DhwUsage._record_temperature_validation.__get__(usage)
        monkeypatch.setattr(usage, "_record_temperature_validation", real_validation)
        real_insert = ds.insert_live

        async def insert_during_rollback(path, row, remember, pending):
            usage.coordinator.db = None
            await real_insert(path, row, remember, pending)

        monkeypatch.setattr(ds, "insert_live", insert_during_rollback)
        assert await usage.async_sample(NOW)
        assert usage.cache == [EXPECTED]
        assert await ds.fetch(writer, 0) == [EXPECTED]
        assert usage._validation_state is None


async def test_live_sample_survives_longer_wal_writer(tmp_path, monkeypatch):
    """A writer can outlast the first three attempts on a busy installation."""
    db = tmp_path / "tank.db"
    async with aiosqlite.connect(db) as reader, aiosqlite.connect(db) as holder:
        await reader.execute("PRAGMA journal_mode=WAL")
        await ds.migrate_v36(reader)
        usage = _sampler(reader, monkeypatch, db)
        await holder.execute("BEGIN IMMEDIATE")
        attempts = 0

        async def pause(delay):
            nonlocal attempts
            attempts += 1
            assert not usage.cache
            assert await ds.fetch(reader, 0) == []
            usage.coordinator.data.attrs[ATTR_DHW_TANK_TEMP] = 43.0
            # Release during backoff, without a wall-clock race in CI.
            if attempts == 6:
                await holder.rollback()

        monkeypatch.setattr(ds, "sleep", pause)
        assert await usage.async_sample(NOW)
        assert attempts == 6
        assert usage.cache == [EXPECTED]
        assert await ds.fetch(reader, 0) == [EXPECTED]
        waits = ds.SAMPLE_RETRY_DELAYS_S
        assert sum(waits) + (len(waits) + 1) * ds.SAMPLE_BUSY_TIMEOUT_S <= 5.0
