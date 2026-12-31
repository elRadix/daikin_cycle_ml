"""#1975: guarded history and WAL maintenance regressions."""
import asyncio
import sqlite3
import time
from datetime import datetime, UTC

import pytest

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.storage import dhw_samples
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_1975_history_binding import V2, _coord
from tests.test_v2_ha_lifecycle_e2e import _set_v2_entities

NOW = 1_800_000_000.0

async def test_backfill_abandons_source_change_during_recorder_read(hass, tmp_path, monkeypatch):
    _set_v2_entities(hass)
    hass.states.async_set(V2, "48", {"unit_of_measurement": "°C"})
    hass.states.async_set("sensor.althermasensors", "Online", {ATTR_DHW_TANK_TEMP: 65})
    c = _coord(hass, {"source_type": "auto"})
    c._source_resolution = {"chosen": "monolithic"}
    assert du.history_entity(hass, c) == ("sensor.althermasensors", True)
    db = CycleDB(str(tmp_path / "history.db"), journal_mode="wal")
    await db.async_initialize()
    c.db = db
    try:
        await dhw_samples.migrate_v36(db._require())
        u = du.DhwUsage(hass, c)
        async def change(*_):
            c._source_resolution = {"chosen": "individual"}
            assert du.history_entity(hass, c) == (V2, False)
            return [(NOW - 120, 65), (NOW - 60, 65)]
        monkeypatch.setattr(du, "_recorder_points", change)
        result = await u.async_backfill(NOW)
        stored = await dhw_samples.fetch(db._require(), 0)
        assert not stored and result.get("reason") == "source_changed", (result, stored)
    finally:
        await db.async_close()


async def test_hourly_cop_prune_with_stale_shared_cursor(tmp_path):
    db = CycleDB(str(tmp_path / "cop.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        recent = int(time.time() // 3600)
        rows = [(1, "heating", 1, 3.0, time.time()), (recent, "heating", 1, 4.0, time.time())]
        sql = "INSERT INTO cop_hourly (ts_hour, mode, n_samples, cop_mean, updated_ts) VALUES (?,?,?,?,?)"
        await conn.executemany(sql, rows)
        await conn.commit()
        async with conn.execute("SELECT ts_hour FROM cop_hourly ORDER BY ts_hour") as reader:
            assert (await reader.fetchone())[0] == 1
            with sqlite3.connect(db.path) as writer:
                writer.execute(sql, (recent+1, "heating", 1, 5.0, time.time()))
            assert await db.async_prune_cop_hourly(retention_days=365) == 1
        async with conn.execute("SELECT ts_hour FROM cop_hourly ORDER BY ts_hour") as cur:
            assert [r[0] for r in await cur.fetchall()] == [recent, recent+1]
        assert not conn.in_transaction
    finally:
        await db.async_close()


async def test_cop_schema_repairs_missing_index_even_when_columns_exist(tmp_path):
    db = CycleDB(str(tmp_path / "cop.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        for private in (False, True):
            await conn.execute("DROP INDEX idx_cop_samples_outdoor")
            await conn.commit()
            if private:
                assert await db._async_prune_cop_samples(0) == 0
            else:
                await db.async_ensure_cop_samples_table()
            async with conn.execute("SELECT name FROM sqlite_master WHERE name='idx_cop_samples_outdoor'") as cur:
                assert (await cur.fetchone())[0] == "idx_cop_samples_outdoor"
    finally:
        await db.async_close()


async def test_maintenance_with_stale_shared_cursor_at_entry(tmp_path):
    db = CycleDB(str(tmp_path / "maintenance.db"), journal_mode="wal", report_tz=UTC)
    await db.async_initialize()
    try:
        conn = db._require()
        await conn.executemany("INSERT INTO cop_samples(ts,cop) VALUES (?,?)", [(1, 3), (2, 4), (time.time(), 5)])
        await conn.commit()
        old = time.time() - 150 * 86400
        # A regular old cycle expires; a pending learner and its features survive.
        first = await db.async_insert_cycle({"start_ts": old, "end_ts": old+600, "duration_s": 600, "mode": "heating"})
        pending = await db.async_insert_cycle({"start_ts": old+900, "end_ts": old+1500, "duration_s": 600, "mode": "heating"})
        assert first is not None and pending is not None
        await db.async_insert_features(first, [1.0])
        await db.async_insert_features(pending, [2.0])
        await conn.execute("INSERT INTO pending_cycle_learning VALUES (?,?)", (pending, "{}"))
        await conn.execute("INSERT INTO alerts(ts,alert_type,severity,message) VALUES (?,?,?,?)", (old, "test", "warning", "test"))
        await conn.commit()
        async with conn.execute("SELECT ts FROM cop_samples ORDER BY ts") as reader:
            assert (await reader.fetchone())[0] == 1
            with sqlite3.connect(db.path) as writer:
                writer.execute("INSERT INTO cop_samples(ts,cop) VALUES (?,6)", (time.time(),))
                # Legacy orphan without the normal foreign-key checks.
                writer.execute("INSERT INTO features VALUES (?,?)", (pending+10000, "[]"))
            report = await db.async_run_maintenance(vacuum=False)
            assert report["cop_deleted"] == 2
            assert report["cycles_deleted"] == 1 and report["features_deleted"] == 2 and report["alerts_deleted"] == 1
        async with conn.execute("SELECT COUNT(*) FROM cop_samples") as cur:
            assert (await cur.fetchone())[0] == 2
        async with conn.execute("SELECT cycle_id FROM features") as cur:
            assert [r[0] for r in await cur.fetchall()] == [pending]
        assert await db.async_get_cycle_by_start_ts(old) is None
        assert await db.async_get_cycle_by_start_ts(old+900) is not None
        day = datetime.fromtimestamp(old, UTC).date().isoformat()
        assert await db.async_get_model_state(f"retention.finalized_day.{day}") is True
        assert await db.async_integrity_check()
        assert not conn.in_transaction
    finally:
        await db.async_close()



async def test_maintenance_defers_active_transaction_without_marking_success(hass, tmp_path):
    db = CycleDB(str(tmp_path / "deferred.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        c = _coord(hass, {"source_type": "monolithic"})
        c.db = db
        await conn.execute("INSERT INTO model_state VALUES ('unrelated','1',1)")
        assert conn.in_transaction
        result = await c.async_run_maintenance(force=True, vacuum=False)
        assert not result["ok"] and "maintenance deferred" in result["error"]
        assert conn.in_transaction
        with sqlite3.connect(db.path) as other:
            assert other.execute("SELECT COUNT(*) FROM model_state WHERE key IN ('unrelated','last_maintenance_ts')").fetchone()[0] == 0
        await conn.rollback()
        result = await c.async_run_maintenance(force=True, vacuum=True)
        assert result["ok"] and await db.async_get_model_state("last_maintenance_ts") is not None
        assert db.last_vacuum["ran"] is True
    finally:
        await db.async_close()


@pytest.mark.parametrize("failure", [asyncio.CancelledError, RuntimeError])
async def test_maintenance_rolls_back_rollup_and_prune_on_failed_cycle_phase(tmp_path, monkeypatch, failure):
    db = CycleDB(str(tmp_path / "cancel.db"), journal_mode="wal", report_tz=UTC)
    await db.async_initialize()
    try:
        start = time.time() - 150 * 86400
        cid = await db.async_insert_cycle({"start_ts": start, "end_ts": start+600, "duration_s": 600, "mode": "heating"})
        assert cid is not None
        await db.async_insert_features(cid, [1.0])
        original = db.async_rollup_day
        async def fail(*args, **kwargs):
            assert await original(*args, **kwargs) > 0
            raise failure("interrupted rollup")
        with monkeypatch.context() as m:
            m.setattr(db, "async_rollup_day", fail)
            with pytest.raises(failure):
                await db.async_run_maintenance(vacuum=False)
        assert await db.async_get_cycle_by_start_ts(start) is not None
        day = datetime.fromtimestamp(start, UTC).date().isoformat()
        assert await db.async_get_model_state(f"retention.finalized_day.{day}") is None
        assert not await db.async_daily_summary(days=1000)
        async with db._require().execute("SELECT cycle_id FROM features") as cur:
            assert [row[0] for row in await cur.fetchall()] == [cid]
        assert not db._require().in_transaction
        assert (await db.async_run_maintenance(vacuum=False))["cycles_deleted"] == 1
    finally:
        await db.async_close()


async def test_maintenance_bounded_writer_lock_retries_cleanly(tmp_path):
    db = CycleDB(str(tmp_path / "writer_busy.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        old = time.time() - 150 * 86400
        await conn.execute("INSERT INTO alerts(ts,alert_type,severity,message) VALUES (?,?,?,?)", (old, "test", "warning", "test"))
        await conn.commit()
        with sqlite3.connect(db.path) as other:
            other.execute("BEGIN IMMEDIATE")
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                await db.async_run_maintenance(vacuum=False)
        assert not conn.in_transaction
        assert await db.async_count("alerts") == 1
        assert (await db.async_run_maintenance(vacuum=False))["alerts_deleted"] == 1
    finally:
        await db.async_close()


@pytest.mark.parametrize("phase", ["samples", "hourly", "state"])
@pytest.mark.parametrize("journal_mode", ["wal", "delete"])
async def test_maintenance_preserves_explicit_failure_after_cycle_phase(tmp_path, monkeypatch, phase, journal_mode):
    db = CycleDB(str(tmp_path / "phase.db"), journal_mode=journal_mode)
    await db.async_initialize()
    try:
        names = {"samples": "_async_prune_cop_samples", "hourly": "async_prune_cop_hourly", "state": "async_prune_model_state"}
        async def fail(*args, **kwargs):
            raise sqlite3.OperationalError("locked during independent phase")
        with monkeypatch.context() as m:
            m.setattr(db, names[phase], fail)
            if journal_mode == "wal":
                with pytest.raises(sqlite3.OperationalError, match="locked during independent phase"):
                    await db.async_run_maintenance(vacuum=False)
            else:
                # Preserve best-effort maintenance of legacy non-WAL databases.
                assert (await db.async_run_maintenance(vacuum=False))["cycles_deleted"] == 0
        assert not db._require().in_transaction
        # A retry processes remaining work without silently claiming it was done.
        assert (await db.async_run_maintenance(vacuum=False))["cycles_deleted"] == 0
    finally:
        await db.async_close()


async def test_maintenance_pending_flush_does_not_commit_new_shared_transaction(tmp_path, monkeypatch):
    db = CycleDB(str(tmp_path / "queued.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        db._queue_pending_cop_sample({"ts": time.time(), "cop": 3.0})
        started = asyncio.Event()
        flush = db.async_flush_pending_cop_samples
        async def signal_flush(*args, **kwargs):
            started.set()
            return await flush(*args, **kwargs)
        monkeypatch.setattr(db, "async_flush_pending_cop_samples", signal_flush)
        async with db._cop_write_lock:
            task = asyncio.create_task(db.async_run_maintenance(vacuum=False))
            await asyncio.wait_for(started.wait(), timeout=1)
            await conn.execute("INSERT INTO model_state VALUES ('unrelated','1',1)")
            assert conn.in_transaction
        with pytest.raises(sqlite3.OperationalError, match="maintenance deferred"):
            await task
        assert conn.in_transaction and len(db._pending_cop_samples) == 1
        with sqlite3.connect(db.path) as reader:
            assert reader.execute("SELECT COUNT(*) FROM model_state WHERE key='unrelated'").fetchone()[0] == 0
            assert reader.execute("SELECT COUNT(*) FROM cop_samples").fetchone()[0] == 0
        await conn.rollback()
        await db.async_run_maintenance(vacuum=False)
        assert not db._pending_cop_samples
        with sqlite3.connect(db.path) as reader:
            assert reader.execute("SELECT COUNT(*) FROM model_state WHERE key='unrelated'").fetchone()[0] == 0
            assert reader.execute("SELECT COUNT(*) FROM cop_samples").fetchone()[0] == 1
    finally:
        await db.async_close()


async def test_maintenance_pending_flush_preserves_fifo_when_private_writer_busy(tmp_path):
    db = CycleDB(str(tmp_path / "queue_busy.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        now = time.time()
        first, second = {"ts": now, "cop": 3.0}, {"ts": now + 30, "cop": 4.0}
        for sample in (first, second):
            db._queue_pending_cop_sample(sample)
        with sqlite3.connect(db.path) as other:
            other.execute("BEGIN IMMEDIATE")
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                await db.async_run_maintenance(vacuum=False)
            assert list(db._pending_cop_samples) == [first, second]
            assert other.execute("SELECT COUNT(*) FROM cop_samples").fetchone()[0] == 0
        await db.async_run_maintenance(vacuum=False)
        assert not db._pending_cop_samples
        with sqlite3.connect(db.path) as reader:
            assert reader.execute("SELECT ts,cop FROM cop_samples ORDER BY id").fetchall() == [(now, 3.0), (now + 30, 4.0)]
    finally:
        await db.async_close()


async def test_scheduled_cop_rollup_uses_fresh_wal_snapshot_with_primary_reader(tmp_path):
    db = CycleDB(str(tmp_path / "rollup-stale.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        now = time.time()
        await conn.executemany("INSERT INTO cop_samples(ts,cop,mode) VALUES (?,?,?)",
                               [(now-120, 3., "heating"), (now-60, 5., "heating")])
        await conn.commit()
        async with conn.execute("SELECT ts FROM cop_samples ORDER BY ts") as reader:
            assert await reader.fetchone() is not None
            with sqlite3.connect(db.path) as writer:
                writer.execute("INSERT INTO cop_samples(ts,cop,mode) VALUES (?,?,?)", (now-30, 7., "heating"))
            assert await db.async_rollup_cop_hourly(window_hours=6) >= 1
        async with conn.execute("SELECT SUM(n_samples) FROM cop_hourly") as cur:
            assert (await cur.fetchone())[0] == 3
        assert not conn.in_transaction
        assert await db.async_integrity_check()
    finally:
        await db.async_close()


@pytest.mark.parametrize("queued", [False, True])
async def test_scheduled_cop_rollup_never_commits_primary_transaction(tmp_path, queued):
    from custom_components.daikin_cycle_ml.storage import write_admission
    db = CycleDB(str(tmp_path / "rollup-owner.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        async def open_transaction():
            await conn.execute("INSERT INTO model_state VALUES (?,?,?)", ("uncommitted", "{}", time.time()))
        if queued:
            async with write_admission.for_path(db.path):
                task = asyncio.create_task(db.async_rollup_cop_hourly())
                await asyncio.sleep(0)
                assert not task.done()
                await open_transaction()
            assert await task == 0
        else:
            await open_transaction()
            assert await db.async_rollup_cop_hourly() == 0
        assert conn.in_transaction
        with sqlite3.connect(db.path) as reader:
            assert reader.execute("SELECT COUNT(*) FROM model_state WHERE key='uncommitted'").fetchone()[0] == 0
        await conn.rollback()
        assert await db.async_get_model_state("uncommitted") is None
        assert await db.async_rollup_cop_hourly() == 0
    finally:
        await db.async_close()


async def test_isolated_pending_flush_rechecks_primary_after_write_admission(tmp_path, monkeypatch):
    import aiosqlite
    from custom_components.daikin_cycle_ml.storage import write_admission

    db = CycleDB(str(tmp_path / "pending-admission.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        assert not conn.in_transaction
        opens = []
        original_connect = aiosqlite.connect

        def track_connect(*args, **kwargs):
            opens.append(args)
            return original_connect(*args, **kwargs)

        monkeypatch.setattr(aiosqlite, "connect", track_connect)
        db._queue_pending_cop_sample({"ts": time.time(), "cop": 3.0})
        async with write_admission.for_path(db.path):
            task = asyncio.create_task(db.async_flush_pending_cop_samples(_isolated=True))
            await asyncio.sleep(0)
            assert db._cop_write_lock.locked() and not task.done()
            await conn.execute("INSERT INTO model_state VALUES ('uncommitted','1',1)")
        assert await task == 1
        assert opens == []
        assert conn.in_transaction
        with sqlite3.connect(db.path) as reader:
            assert reader.execute("SELECT COUNT(*) FROM model_state WHERE key='uncommitted'").fetchone()[0] == 0
            assert reader.execute("SELECT COUNT(*) FROM cop_samples").fetchone()[0] == 0
        await conn.rollback()
        assert await db.async_flush_pending_cop_samples(_isolated=True) == 0
        assert len(opens) == 1
        with sqlite3.connect(db.path) as reader:
            assert reader.execute("SELECT COUNT(*) FROM cop_samples").fetchone()[0] == 1
            assert reader.execute("SELECT COUNT(*) FROM model_state WHERE key='uncommitted'").fetchone()[0] == 0
    finally:
        await db.async_close()
