"""Regression for #2018 on a real file-backed CycleDB."""
import asyncio

import pytest

from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import reports as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, RuntimeError, asyncio.CancelledError])
async def test_season_commit_isolation(tmp_path, monkeypatch, failure):
    db = CycleDB(str(tmp_path / "reports.db"))
    await db.async_open()
    try:
        await db.async_initialize()
        conn = db._require()
        await store.upsert_days(conn, [("2026-10-01", "all", {"el_kwh": 1.0}, [], True)])
        await store.upsert_periods(conn, [
            ("season", "old", "all", "2025-01-01", "2025-12-31", {}, True)
        ])
        await conn.commit()
        original = store.upsert_periods
        calls = []

        async def overlap(writer, rows, **kwargs):
            if not kwargs.get("force"):
                return await original(writer, rows, **kwargs)
            calls.append("season")
            # Schedule a real model save after SAVEPOINT, before the first write.
            await asyncio.create_task(db.async_set_model_state("probe", 1))
            await original(writer, rows, **kwargs)
            if failure:
                raise failure()

        monkeypatch.setattr(store, "upsert_periods", overlap)
        if failure:
            with pytest.raises(failure):
                await rb.build_reports(db, today="2026-10-02")
        else:
            await rb.build_reports(db, today="2026-10-02")
        assert calls == ["season"]
        assert await db.async_get_model_state("probe") == 1
        async with conn.execute("SELECT period_key FROM period_reports WHERE period_type='season'") as cur:
            keys = [row[0] for row in await cur.fetchall()]
        if failure:
            assert keys == ["old"]
        else:
            assert keys and "old" not in keys
        assert not conn.in_transaction
    finally:
        await db.async_close()


@pytest.mark.asyncio
async def test_memory_season_refresh_uses_existing_database():
    """A second :memory: connection would see none of the saved days."""
    db = CycleDB(":memory:")
    await db.async_open()
    try:
        await db.async_initialize()
        conn = db._require()
        await store.upsert_days(conn, [("2026-10-01", "all", {"el_kwh": 1.0}, [], True)])
        await conn.commit()
        await rb.build_reports(db, today="2026-10-02", season_start_month=10)
        async with conn.execute(
            "SELECT period_key, mode FROM period_reports WHERE period_type='season'"
        ) as cur:
            assert [tuple(row) for row in await cur.fetchall()] == [("2026/27", "all")]
        assert not conn.in_transaction
    finally:
        await db.async_close()
