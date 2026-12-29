"""A genuine busy refusal must not strand HA's frozen-clock test loop."""
from __future__ import annotations

import asyncio
import sqlite3
import threading

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import report_query as rq
from custom_components.daikin_cycle_ml.storage import reports as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_enterprise_report_readonly import _get, _install


@pytest.mark.parametrize("route", ["build", "read"])
async def test_busy_report_retry_completes_under_frozen_ha_clock(hass, tmp_path, freezer, monkeypatch, route):
    freezer.move_to("2026-12-10 09:01:15+00:00")
    db = CycleDB(str(tmp_path / "frozen.db"))
    await db.async_open()
    await db.async_initialize()
    c = await _install(hass, db)
    conn = db._require()
    try:
        await store.upsert_period(conn, "day", "2020-01-01", "all", "2020-01-01", "2020-01-01", {"el_kwh": 1.}, True)
        await conn.commit()
        await conn.execute("PRAGMA busy_timeout=1")
        busy = []
        obj, name = (rb, "build_reports") if route == "build" else (rq, "get_report")
        original = getattr(obj, name)
        async with aiosqlite.connect(db.path, timeout=1.) as writer:
            await writer.execute("BEGIN EXCLUSIVE")

            async def wrapped(*args, **kwargs):
                try:
                    return await original(*args, **kwargs)
                except sqlite3.OperationalError as err:
                    busy.append(err.sqlite_errorcode & 0xFF)
                    await writer.rollback()
                    raise

            monkeypatch.setattr(obj, name, wrapped)
            complete = threading.Event()
            watchdog = asyncio.create_task(asyncio.to_thread(complete.wait, 6))
            operation = c.async_build_reports() if route == "build" else _get(hass, period_type="day", period="2020-01-01")
            task = asyncio.create_task(operation)
            try:
                done, _ = await asyncio.wait((task, watchdog), return_when=asyncio.FIRST_COMPLETED)
                assert busy == [sqlite3.SQLITE_BUSY]
                assert task in done, "report retry was stranded on the frozen event loop clock"
                outcome = await task
                if route == "build":
                    assert outcome is not None
                    c.async_refresh_report_summary.assert_awaited_once()
                else:
                    assert outcome["data"]["el_kwh"] == 1.
            finally:
                complete.set()
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                await watchdog
    finally:
        await db.async_close()
