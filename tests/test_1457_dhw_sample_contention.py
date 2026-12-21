"""Use independent SQLite writers to exercise the one-minute DHW sampler."""
from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml import dhw_usage
from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.engine import dhw_tank
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds

NOW = 1_766_000_045.0
EXPECTED = (float(int(NOW) // dhw_tank.STEP_S * dhw_tank.STEP_S), 49.5, dhw_tank.OBSERVED)


def _sampler(conn, monkeypatch):
    coordinator = SimpleNamespace(
        db=SimpleNamespace(_require=lambda: conn),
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
        usage = _sampler(writer, monkeypatch)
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
        monkeypatch.setattr(ds, "asyncio", SimpleNamespace(sleep=pause), raising=False)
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
    async with aiosqlite.connect(tmp_path / "missing_table.db") as conn:
        pause = AsyncMock()
        monkeypatch.setattr(ds, "asyncio", SimpleNamespace(sleep=pause), raising=False)
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            await _sampler(conn, monkeypatch).async_sample(NOW)
        pause.assert_not_awaited()


async def test_exhausted_sample_does_not_skip_scheduler_tick(tmp_path, monkeypatch, caplog):
    db = tmp_path / "tank.db"
    async with aiosqlite.connect(db, timeout=0) as writer, aiosqlite.connect(db, timeout=0) as holder:
        await ds.migrate_v36(writer)
        await holder.execute("BEGIN IMMEDIATE")
        usage = _sampler(writer, monkeypatch)
        tick, backfill, pause = AsyncMock(), AsyncMock(return_value=False), AsyncMock()
        monkeypatch.setattr(usage.one_off, "async_tick", tick)
        monkeypatch.setattr(usage, "_maybe_backfill", backfill)
        monkeypatch.setattr(usage, "move_due_soon", lambda _now: False)
        monkeypatch.setattr(dhw_usage, "time", SimpleNamespace(time=lambda: NOW))
        monkeypatch.setattr(ds, "asyncio", SimpleNamespace(sleep=pause), raising=False)
        usage.schedule_ts = usage.profile_ts = NOW
        await usage._on_interval()
        assert "tank sample not stored: database is locked" in caplog.text
        assert pause.await_count == 2
        tick.assert_awaited_once_with(NOW, allow_start=False)
        backfill.assert_not_awaited()
        assert usage.cache == []
        await holder.rollback()


async def test_interval_scheduler_database_failure_is_logged(tmp_path, monkeypatch, caplog):
    async with aiosqlite.connect(tmp_path / "tank.db") as conn:
        await ds.migrate_v36(conn)
        usage = _sampler(conn, monkeypatch)
        monkeypatch.setattr(usage, "async_sample", AsyncMock(return_value=True))
        monkeypatch.setattr(
            usage.one_off, "async_tick", AsyncMock(side_effect=sqlite3.OperationalError("disk I/O error"))
        )
        await usage._on_interval()
        assert "hot-water scheduled processing could not finish: disk I/O error" in caplog.text
        assert "tank sample not stored" not in caplog.text
