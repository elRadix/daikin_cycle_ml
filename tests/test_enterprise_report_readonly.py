"""Historical report reads never write, and a real SQLite refusal can recover."""
from __future__ import annotations

import asyncio
import datetime as dt
import sqlite3
import time
from unittest.mock import AsyncMock

import aiosqlite
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import coordinator as co
from custom_components.daikin_cycle_ml import services_reports as sr
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.savings_tracker import BASELINE_KEY
from custom_components.daikin_cycle_ml.storage import control_savings_store as ledger
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import report_query as rq
from custom_components.daikin_cycle_ml.storage import reports as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_1887_same_savings import _row


async def _install(hass, db):
    c = co.DaikinCycleMLCoordinator.__new__(co.DaikinCycleMLCoordinator)
    c.hass, c.db, c.options = hass, db, {}
    c.async_refresh_report_summary = AsyncMock()
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    entry.runtime_data = c
    sr.async_register_report_services(hass)
    return c


async def _get(hass, **values):
    return await hass.services.async_call(DOMAIN, sr.SERVICE_GET_REPORT, values, blocking=True, return_response=True)


async def _seed(db, day, el):
    await db.async_set_model_state(f"energy_acc.{day}", {
        "day": day, "heating_el_kwh": el, "heating_th_kwh": 4 * el,
    })


async def test_historical_service_uses_committed_readonly_snapshot_without_implicit_migration(hass, tmp_path):
    db = CycleDB(str(tmp_path / "readonly.db"), journal_mode="wal")
    await db.async_open()
    await db.async_initialize()
    conn = db._require()
    c = await _install(hass, db)
    c.async_refresh_reports_today = AsyncMock()
    try:
        day = "2026-09-10"
        saving = {"days": 1, "saved_kwh": 4.0}
        data = {"runtime_s": 3600, "el_kwh": 4., "th_kwh": 16., "savings": saving}
        await store.upsert_days(conn, [(day, "all", {**data, "savings": {"saved_kwh": 4., "freeze_day": day, "el_expected_kwh": 8., "el_kwh": 4.}}, [], True)])
        await store.upsert_period(conn, "month", "2026-09", "all", "2026-09-01", "2026-09-30", data, True)
        await conn.commit()
        assert not await ledger.exists(conn)
        # A separate writer-owned uncommitted transaction on the shared
        # coordinator connection must not be committed by reading old reports.
        await conn.execute("INSERT INTO model_state VALUES (?,?,?)", ("unrelated_pending", "1", 1))
        assert conn.in_transaction
        first = await _get(hass, period_type="month", period="2026-09")
        assert conn.in_transaction and not await ledger.exists(conn)
        assert first["data"]["savings"]["functions_reason"] == "missing_ledger"
        assert "functions" not in first["data"]["savings"]
        assert first["last_success_ts"] is None
        async with aiosqlite.connect(db.path) as observer:
            async with observer.execute("SELECT 1 FROM model_state WHERE key='unrelated_pending'") as cur:
                assert await cur.fetchone() is None
        await conn.rollback()
        c.async_refresh_reports_today.assert_not_awaited()
        # Every named historical calendar route and a historical custom range.
        for period_type, period in (("day", day), ("week", "2026-W37"), ("year", "2025"), ("season", "2025/26")):
            await _get(hass, period_type=period_type, period=period)
        await _get(hass, period_type="range", start="2026-09-01", end="2026-09-30")
        c.async_refresh_reports_today.assert_not_awaited()
        # The writer explicitly creates the table, not a read.
        await ledger.migrate_v37(conn)
        unbased = await _get(hass, period_type="month", period="2026-09")
        assert unbased["data"]["savings"]["functions_reason"] == "missing_baseline"
        await db.async_set_model_state(BASELINE_KEY, {"freeze_day": "2026-10-01"})
        reset = await _get(hass, period_type="month", period="2026-09")
        assert reset["data"]["savings"]["functions_reason"] == "missing_daily_proof"
        await db.async_set_model_state(BASELINE_KEY, {"freeze_day": day})
        no_records = await _get(hass, period_type="month", period="2026-09")
        assert no_records["data"]["savings"]["functions_reason"] == "no_function_records"
        await ledger.upsert(conn, [_row(day, "room", -2.)])
        final = await _get(hass, period_type="month", period="2026-09")
        assert final["data"]["savings"]["functions"]["kwh"] == -2.
        assert "functions_reason" not in final["data"]["savings"]
        c.async_refresh_reports_today.assert_not_awaited()
        await _get(hass)
        c.async_refresh_reports_today.assert_awaited_once()
    finally:
        await db.async_close()


async def test_real_period_batch_busy_after_finalized_day_write_is_recovered(hass, tmp_path, monkeypatch):
    db = CycleDB(str(tmp_path / "recover.db"), journal_mode="wal")
    await db.async_open()
    await db.async_initialize()
    conn = db._require()
    c = await _install(hass, db)
    today = "2026-12-10"
    monkeypatch.setattr(c, "_report_day", lambda _: today)
    try:
        await _seed(db, "2026-12-08", 1.)
        await _seed(db, "2026-12-09", 1.)
        await c.async_build_reports()
        previous = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        assert previous["last_final_day"] == "2026-12-08"
        assert (await rq.get_report(conn, period_type="day", key="2026-12-09"))["data"]["el_kwh"] == 1.
        today = "2026-12-11"
        await _seed(db, "2026-12-09", 2.)
        await conn.execute("PRAGMA busy_timeout=1")
        original = store.upsert_periods
        busy = []
        async with aiosqlite.connect(db.path, timeout=0.1) as writer:
            async def fail_one_period_batch(target, rows, **kwargs):
                if not busy:
                    assert "2026-12-09" in await store.finalised_days(target, "2026-12-09", "2026-12-09")
                    await writer.execute("BEGIN IMMEDIATE")
                    try:
                        await original(target, rows, **kwargs)
                    except sqlite3.OperationalError as err:
                        busy.append(err.sqlite_errorcode & 0xFF)
                        # Period write was actually refused; no fake exception.
                        assert (await db.async_get_model_state(rb.REPORTS_STATE_KEY)).get("last_success_ts") == previous.get("last_success_ts")
                        raise
                    finally:
                        await writer.rollback()
                return await original(target, rows, **kwargs)
            monkeypatch.setattr(store, "upsert_periods", fail_one_period_batch)
            c._reports_built_at = time.monotonic() - co.REPORTS_TODAY_S
            await c.async_refresh_reports_today()
        assert busy == [sqlite3.SQLITE_BUSY]
        state = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        assert state["last_final_day"] == "2026-12-09" and state["last_success_ts"] >= previous["last_success_ts"]
        report = await rq.get_report(conn, period_type="day", key="2026-12-09")
        assert report["data"]["el_kwh"] == 2. and report["finalised"]
        rows = await store.fetch_periods(conn, "day", ["2026-12-09"], "all")
        assert len(rows) == 1
    finally:
        await db.async_close()


async def test_persistent_real_lock_never_marks_build_success_and_retries_after_short_backoff(hass, tmp_path, monkeypatch):
    db = CycleDB(str(tmp_path / "locked.db"), journal_mode="wal")
    await db.async_open()
    await db.async_initialize()
    c = await _install(hass, db)
    today = dt.date.today().isoformat()
    monkeypatch.setattr(c, "_report_day", lambda _: today)
    conn = db._require()
    try:
        await _seed(db, today, 1.)
        await c.async_build_reports()
        initial = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        await _seed(db, today, 2.)
        c._reports_built_at = old_at = time.monotonic() - co.REPORTS_TODAY_S
        await conn.execute("PRAGMA busy_timeout=1")
        async with aiosqlite.connect(db.path) as blocker:
            await blocker.execute("BEGIN IMMEDIATE")
            await c.async_refresh_reports_today()
            assert c._reports_built_at == old_at
            assert (await db.async_get_model_state(rb.REPORTS_STATE_KEY))["last_success_ts"] == initial["last_success_ts"]
            await blocker.rollback()
        # No 15-minute throttle on the failed attempt. One subsequent view
        # after the short backoff rebuilds, concurrent requests coalesce.
        c._reports_failed_at = time.monotonic() - 6.
        await asyncio.gather(c.async_refresh_reports_today(), c.async_refresh_reports_today())
        assert c._reports_built_at > old_at
        actual = await rq.get_report(conn, period_type="day", key=today)
        assert actual["data"]["el_kwh"] == 2.
        assert c.async_refresh_report_summary.await_count == 2  # initial + recovered success
    finally:
        await db.async_close()


async def test_empty_build_does_not_invent_report_publication_timestamp(hass, tmp_path):
    db = CycleDB(str(tmp_path / "empty.db"))
    await db.async_open()
    await db.async_initialize()
    c = await _install(hass, db)
    try:
        assert (await c.async_build_reports())["days"] == 0
        assert (await _get(hass))["last_success_ts"] is None
        assert c._reports_built_at > 0  # empty successful check has normal throttle
        await db.async_set_model_state(rb.REPORTS_STATE_KEY, ["invalid"])
        assert (await _get(hass, period_type="month", period="2020-01"))["last_success_ts"] is None
        await db._require().execute("UPDATE model_state SET value_json=? WHERE key=?", ("not-json", rb.REPORTS_STATE_KEY))
        await db._require().commit()
        assert (await _get(hass, period_type="month", period="2020-01"))["last_success_ts"] is None
    finally:
        await db.async_close()


async def test_in_memory_report_query_is_readonly(hass):
    db = CycleDB(":memory:")
    await db.async_open()
    await db.async_initialize()
    c = await _install(hass, db)
    c.async_refresh_reports_today = AsyncMock()
    try:
        conn = db._require()
        await store.upsert_period(conn, "day", "2020-01-01", "all", "2020-01-01", "2020-01-01",
                                  {"el_kwh": 1., "savings": {"days": 1, "saved_kwh": 2.}}, True)
        await conn.commit()
        assert (await _get(hass, period_type="day", period="2020-01-01"))["data"]["savings"]["functions_reason"] == "missing_ledger"
        assert not await ledger.exists(conn)
        empty = {"found": True, "mode": "all", "data": {"savings": {"days": 0, "functions": {"kwh": 0}}}}
        await sr._add_functions(conn, empty, c, "EUR")
        assert "functions" not in empty["data"]["savings"]
        c.async_refresh_reports_today.assert_not_awaited()
    finally:
        await db.async_close()


async def test_historical_read_uses_one_snapshot_across_baseline_reset(hass, tmp_path, monkeypatch):
    db = CycleDB(str(tmp_path / "snapshot.db"), journal_mode="wal")
    await db.async_open()
    await db.async_initialize()
    c = await _install(hass, db)
    conn = db._require()
    day = "2026-09-10"
    try:
        await ledger.migrate_v37(conn)
        await db.async_set_model_state(BASELINE_KEY, {"freeze_day": day})
        data = {"el_kwh": 4., "savings": {"days": 1, "saved_kwh": 4.}}
        await store.upsert_period(conn, "month", "2026-09", "all", "2026-09-01", "2026-09-30", data, True)
        await store.upsert_days(conn, [(day, "all", {"savings": {"freeze_day": day, "saved_kwh": 4.}}, [], True)])
        await ledger.upsert(conn, [_row(day, "room", 2.)])
        original = sr._fill_solar
        async def changed(reader, report, coord, tz):
            await original(reader, report, coord, tz)
            # A reset commits concurrently between the report header and the
            # function proof. Only the next snapshot should see that reset.
            await db.async_set_model_state(BASELINE_KEY, {"freeze_day": "2026-10-01"})
        monkeypatch.setattr(sr, "_fill_solar", changed)
        first = await _get(hass, period_type="month", period="2026-09")
        assert first["data"]["savings"]["functions"]["kwh"] == 2.
        second = await _get(hass, period_type="month", period="2026-09")
        assert second["data"]["savings"]["functions_reason"] == "missing_daily_proof"
    finally:
        await db.async_close()


async def test_cancelled_and_non_lock_build_never_advances_success(hass, tmp_path, monkeypatch):
    db = CycleDB(str(tmp_path / "cancel.db"))
    await db.async_open()
    await db.async_initialize()
    c = await _install(hass, db)
    try:
        c._reports_built_at = old_at = time.monotonic() - co.REPORTS_TODAY_S
        failing = AsyncMock(side_effect=RuntimeError("not a lock"))
        monkeypatch.setattr(rb, "build_reports", failing)
        assert await c.async_build_reports() is None
        failing.assert_awaited_once()
        assert c._reports_built_at == old_at
        c.async_refresh_report_summary.assert_not_awaited()
        cancelled = AsyncMock(side_effect=asyncio.CancelledError)
        monkeypatch.setattr(rb, "build_reports", cancelled)
        with pytest.raises(asyncio.CancelledError):
            await c.async_build_reports()
        cancelled.assert_awaited_once()
        assert c._reports_built_at == old_at
        async def late_success(*args, **kwargs):
            c.db = None
            return {"days": 1}
        monkeypatch.setattr(rb, "build_reports", late_success)
        assert await c.async_build_reports() is None
        assert c._reports_built_at == old_at
        c.async_refresh_report_summary.assert_not_awaited()
    finally:
        await db.async_close()


async def test_interrupted_full_rebuild_resumes_before_next_incremental_build(hass, tmp_path, monkeypatch):
    db = CycleDB(str(tmp_path / "rebuild.db"), journal_mode="wal")
    await db.async_open()
    await db.async_initialize()
    c = await _install(hass, db)
    conn = db._require()
    monkeypatch.setattr(c, "_report_day", lambda _: "2026-12-10")
    try:
        await _seed(db, "2026-12-01", 1.)
        await _seed(db, "2026-12-05", 2.)
        await c.async_build_reports()
        previous = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        # A persistent external writer refuses both period batch attempts.
        await conn.execute("PRAGMA busy_timeout=1")
        original = store.upsert_periods
        failures = []
        async with aiosqlite.connect(db.path, timeout=0.1) as writer:
            async def fail_every_period_batch(target, rows, **kwargs):
                await writer.execute("BEGIN IMMEDIATE")
                try:
                    await original(target, rows, **kwargs)
                except sqlite3.OperationalError as err:
                    failures.append(err.sqlite_errorcode & 0xFF)
                    raise
                finally:
                    await writer.rollback()
            monkeypatch.setattr(store, "upsert_periods", fail_every_period_batch)
            assert await c.async_build_reports(full=True) is None
        assert failures == [sqlite3.SQLITE_BUSY, sqlite3.SQLITE_BUSY]
        state = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        assert state["rebuild_pending"] is True and state["last_success_ts"] == previous["last_success_ts"]
        monkeypatch.setattr(store, "upsert_periods", original)
        # Simulate the following ordinary build (a fresh runtime also reads
        # the same durable intent). Old finalized days must not be skipped.
        await db.async_set_model_state(co.REPORTS_BACKFILL_MARKER, {"completed": True})
        assert await c._maybe_backfill_reports() is False
        state = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        assert "rebuild_pending" not in state
        assert (await rq.get_report(conn, period_type="day", key="2026-12-01"))["data"]["el_kwh"] == 1.
        assert (await rq.get_report(conn, period_type="day", key="2026-12-05"))["data"]["el_kwh"] == 2.
    finally:
        await db.async_close()


def test_card_explains_unavailable_split_in_all_six_languages():
    import json
    import subprocess

    from tests import test_652_planner_card as card

    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');global.window=global;
for(const f of JSON.parse(fs.readFileSync(0,'utf8'))) vm.runInThisContext(fs.readFileSync(f,'utf8'));
const P=window.DaikinReportsCardParts;
for (const lang of ['en','nl','fr','it','de','pl']) {
  const T=P.i18n[lang],f=(v)=>String(v);
  for(const reason of ['missing_ledger','missing_baseline','missing_daily_proof','no_function_records']) {
    const period={days:1,saved_kwh:4,confidence:'low',functions_reason:reason};
    const h=P.render.savings({T,lang,currency:'EUR',days:[],ptype:'month',sv:{period,base:null,since:null,days:[]}},f);
    assert(h.includes('data-sv="split-unavailable"') && !h.includes('data-sv="split"'));
    assert(!h.includes(reason) && T.sv.split.unavailable[reason]);
  }
  assert(T.last_built.includes('{time}'));
}
"""
    names = [f"dcm-reports-{n}.js" for n in ("i18n", "model", "charts", "render")]
    result = subprocess.run(["node", "-e", script], input=json.dumps([str(card.FRONT / n) for n in names]),
                            text=True, capture_output=True, check=False, timeout=30)
    assert result.returncode == 0, result.stderr


async def test_real_read_contention_retry_and_unload_after_busy(hass, tmp_path, monkeypatch):
    db = CycleDB(str(tmp_path / "readlock.db"))  # rollback journal: EXCLUSIVE blocks readers
    await db.async_open()
    await db.async_initialize()
    c = await _install(hass, db)
    conn = db._require()
    try:
        await store.upsert_period(conn, "day", "2020-01-01", "all", "2020-01-01", "2020-01-01", {"el_kwh": 1.}, True)
        await conn.commit()
        original = rq.get_report
        busy = []
        async with aiosqlite.connect(db.path, timeout=1.) as writer:
            await writer.execute("BEGIN EXCLUSIVE")
            async def wrapped(*args, **kwargs):
                try:
                    return await original(*args, **kwargs)
                except sqlite3.OperationalError as err:
                    busy.append(err.sqlite_errorcode & 0xFF)
                    await writer.rollback()  # release after the genuine refusal
                    raise
            monkeypatch.setattr(rq, "get_report", wrapped)
            result = await _get(hass, period_type="day", period="2020-01-01")
            assert result["data"]["el_kwh"] == 1. and busy == [sqlite3.SQLITE_BUSY]
        # Non-busy database errors are neither hidden nor retried.
        missing = AsyncMock(side_effect=sqlite3.OperationalError("not a lock"))
        monkeypatch.setattr(rq, "get_report", missing)
        with pytest.raises(sqlite3.OperationalError, match="not a lock"):
            await _get(hass, period_type="day", period="2020-01-01")
        missing.assert_awaited_once()
        # Unload exactly as retry backoff yields; the old database cannot be
        # used again even after the underlying external writer releases it.
        await conn.execute("PRAGMA busy_timeout=1")
        original_sleep = asyncio.sleep
        monkeypatch.setattr(c, "_report_day", lambda _: "2026-12-10")
        async with aiosqlite.connect(db.path) as writer:
            await writer.execute("BEGIN EXCLUSIVE")
            async def unload_on_backoff(delay):
                if delay == 0.1:
                    await writer.rollback()
                    c.db = None
                await original_sleep(0)
            with monkeypatch.context() as patch:
                patch.setattr(co, "_report_retry_sleep", unload_on_backoff)
                assert await c.async_build_reports() is None
            c.async_refresh_report_summary.assert_not_awaited()
            assert not hasattr(c, "_reports_built_at")
    finally:
        await db.async_close()


@pytest.mark.parametrize(("start", "end", "effective_start", "effective_end", "refresh"), [
    ("2020-01-01", "2030-01-01", "2026-12-31", "2030-01-01", False),
    ("2030-01-01", "2020-01-01", "2026-12-31", "2030-01-01", False),
    ("2020-01-01", "2029-12-30", "2026-12-29", "2029-12-30", True),
    ("2029-12-30", "2020-01-01", "2026-12-29", "2029-12-30", True),
    ("2026-12-29", "2026-12-28", "2026-12-28", "2026-12-29", True),
    ("2026-12-01", "2026-12-28", "2026-12-01", "2026-12-28", False),
    ("2026-12-29", "2026-12-29", "2026-12-29", "2026-12-29", True),
    ("2026-12-30", "2026-12-31", "2026-12-30", "2026-12-31", False),
])
async def test_range_refresh_uses_effective_query_bounds(hass, tmp_path, freezer, start, end,
                                                  effective_start, effective_end, refresh):
    freezer.move_to("2026-12-29 12:00:00+00:00")
    db = CycleDB(str(tmp_path / "effective-range.db"), journal_mode="wal")
    await db.async_open()
    await db.async_initialize()
    c = await _install(hass, db)
    c.async_refresh_reports_today = AsyncMock()
    conn = db._require()
    try:
        await store.upsert_days(conn, [
            (day, "all", {"el_kwh": 1., "th_kwh": 4.}, [], True)
            for day in ("2026-12-28", "2026-12-29", "2026-12-31")])
        report = await _get(hass, period_type="range", start=start, end=end, compare="none")
        assert report["found"] and report["key"] == f"{effective_start}..{effective_end}"
        assert (report["first_day"], report["last_day"]) == (effective_start, effective_end)
        assert c.async_refresh_reports_today.await_count == int(refresh)
        assert not await ledger.exists(conn)
    finally:
        await db.async_close()
