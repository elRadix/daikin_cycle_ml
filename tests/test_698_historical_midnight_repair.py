"""Conservative #698 upgrade with isolated synthetic and recorded SQLite files."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml.const import BUILDING_MIDNIGHT_REPAIR_MARKER, BUILDING_REBUILD_MARKER
from custom_components.daikin_cycle_ml.storage import building_history as bh
from custom_components.daikin_cycle_ml.storage import reports as rs
from custom_components.daikin_cycle_ml.storage.report_builder import REPORTS_STATE_KEY
from tests.test_495_building_history import _sample
from tests.test_508_period_reports_coordinator import _coord, _mk_db
from tests.test_605_prod1_db import FIXTURE
from tools import ingest_db

LEFT = "2026-10-25"  # 25-hour Brussels day (fall back)
RIGHT = "2026-10-26"


@pytest.fixture
def brussels(monkeypatch):
    with monkeypatch.context() as patch:
        patch.setenv("TZ", "Europe/Brussels")
        time.tzset()
        yield
    time.tzset()


async def _snapshot(conn):
    async with conn.execute("SELECT * FROM daily_stats ORDER BY day, mode") as cur:
        return {(r["day"], r["mode"]): dict(r) for r in await cur.fetchall()}


async def _prepared_db(tmp_path, *, case="ok"):
    db = await _mk_db(tmp_path)
    conn = db._require()
    left, midnight = rs.day_start_ts(LEFT), rs.day_start_ts(RIGHT)
    if case != "pruned":
        await _sample(conn, left - 5, mode="dhw")
    await _sample(conn, midnight - 60)
    await _sample(conn, midnight + (1000 if case == "gap" else 60), mode="dhw")
    # Retained originals can bracket the entire pair, without lending any heat.
    await _sample(conn, midnight + rs.day_length_s(RIGHT) + 60, mode="dhw")
    await _sample(conn, midnight + 3600)
    await _sample(conn, midnight + 3660, mode="dhw")
    old = bh._heat_totals(await bh._heat_samples(conn), split=False)
    for day in (LEFT, RIGHT):
        kwh, seconds = bh._stored_heat(old.get(day))
        if case == "stale" and day == RIGHT:
            seconds -= 1
        data = {"building_reconstructed": not (case == "live" and day == LEFT),
                "heat_sh_s": seconds, "heat_sh_signed_kwh": kwh, "indoor_mean": 21,
                "expect": {"expected": 14}, "heat_off_s": 1 if case == "off" and day == RIGHT else 0}
        await rs.upsert_days(conn, [(day, "all", data, ["existing"], case != "open" or day == LEFT)])
    if case == "live_state":
        await db.async_set_model_state("runtime_acc." + LEFT, {"building": {"heat_sh_s": 42}})
    await db.async_set_model_state(BUILDING_REBUILD_MARKER, {"completed": True})
    await db.async_set_model_state(REPORTS_STATE_KEY, {"expect_v": 2, "day_periods": True})
    return db


async def test_migration_corrects_pair_and_rejudges_once(tmp_path, brussels):
    db = await _prepared_db(tmp_path)
    try:
        conn = db._require()
        before = await _snapshot(conn)
        c = _coord(db)
        await c._maybe_repair_midnight_heat()
        after = await _snapshot(conn)
        assert before.keys() == after.keys()
        total = 0.0
        for day, sec in ((LEFT, -60), (RIGHT, 60)):
            orig, curr = before[day, "all"], after[day, "all"]
            raw, updated = json.loads(orig["data_json"]), json.loads(curr["data_json"])
            assert updated.pop("heat_sh_s") - raw.pop("heat_sh_s") == sec
            total += updated.pop("heat_sh_signed_kwh") - raw.pop("heat_sh_signed_kwh")
            assert updated == raw
            assert orig["finalised"] == curr["finalised"] == 1
            assert orig["checks"] == curr["checks"]
        assert total == pytest.approx(0.0, abs=.0011)
        assert await db.async_get_model_state(REPORTS_STATE_KEY) == {"expect_v": None, "day_periods": True}
        assert await db.async_get_model_state(BUILDING_MIDNIGHT_REPAIR_MARKER) == {"completed": True, "repaired_days": 2}
        await c._maybe_repair_midnight_heat()
        assert await _snapshot(conn) == after
    finally:
        await db.async_close()


@pytest.mark.parametrize("case", ["pruned", "gap", "stale", "live", "live_state", "off", "open"])
async def test_migration_preserves_unproven_pairs(tmp_path, brussels, case):
    db = await _prepared_db(tmp_path, case=case)
    try:
        conn = db._require()
        before = await _snapshot(conn)
        assert await bh.repair_midnight_heat(conn, REPORTS_STATE_KEY) == {"repaired_days": 0}
        assert await _snapshot(conn) == before
        assert (await db.async_get_model_state(REPORTS_STATE_KEY))["expect_v"] == 2
    finally:
        await db.async_close()


async def test_migration_failure_leaves_both_days_and_retries(tmp_path, brussels, caplog):
    db = await _prepared_db(tmp_path)
    try:
        conn = db._require()
        c = _coord(db)
        before = await _snapshot(conn)
        await conn.execute(f"""
            CREATE TRIGGER reject_right BEFORE UPDATE ON daily_stats
            WHEN OLD.day = '{RIGHT}' BEGIN SELECT RAISE(FAIL, 'test mid-write failure'); END
        """)
        await c._maybe_repair_midnight_heat()
        assert "test mid-write failure" in caplog.text
        assert await _snapshot(conn) == before
        assert await db.async_get_model_state(BUILDING_MIDNIGHT_REPAIR_MARKER) is None
        assert (await db.async_get_model_state(REPORTS_STATE_KEY))["expect_v"] == 2
        await conn.execute("DROP TRIGGER reject_right")
        await c._maybe_repair_midnight_heat()
        assert await _snapshot(conn) != before
    finally:
        await db.async_close()


async def test_migration_uses_only_recorded_cop_evidence(tmp_path, brussels):
    digest = hashlib.sha256(FIXTURE.read_bytes()).digest()
    path = tmp_path / "recorded.db"
    ingest_db.load(FIXTURE, path).close()
    async with aiosqlite.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        before = await _snapshot(conn)
        raw_before = list(await (await conn.execute("SELECT * FROM cop_samples ORDER BY ts")).fetchall())
        first = await bh.repair_midnight_heat(conn, REPORTS_STATE_KEY)
        after = await _snapshot(conn)
        assert raw_before == list(await (await conn.execute("SELECT * FROM cop_samples ORDER BY ts")).fetchall())
        actual = {k for k in before if before[k] != after[k]}
        assert first["repaired_days"] == len(actual) > 0
        seconds, kwh = 0, 0.0
        for key in actual:
            assert key[1] == "all"
            data, corrected = json.loads(before[key]["data_json"]), json.loads(after[key]["data_json"])
            assert data["building_reconstructed"] and corrected["building_reconstructed"]
            seconds += corrected.pop("heat_sh_s") - data.pop("heat_sh_s")
            kwh += (corrected.pop("heat_sh_signed_kwh") or 0) - (data.pop("heat_sh_signed_kwh") or 0)
            assert data == corrected
            assert before[key]["checks"] == after[key]["checks"]
            assert before[key]["finalised"] == after[key]["finalised"] == 1
        # Stored day outputs round to whole seconds and milli-kWh.
        assert seconds == pytest.approx(0, abs=len(actual))
        assert kwh == pytest.approx(0.0, abs=.001 * len(actual))
        assert await bh.repair_midnight_heat(conn, REPORTS_STATE_KEY) == {"repaired_days": 0}
        assert await _snapshot(conn) == after
    assert hashlib.sha256(FIXTURE.read_bytes()).digest() == digest


async def test_migration_skips_fresh_install_or_no_db(tmp_path):
    await _coord()._maybe_repair_midnight_heat()
    db = await _mk_db(tmp_path)
    try:
        await _coord(db)._maybe_repair_midnight_heat()
        assert await db.async_get_model_state(BUILDING_MIDNIGHT_REPAIR_MARKER) is None
        assert await bh.repair_midnight_heat(db._require(), REPORTS_STATE_KEY) == {"repaired_days": 0}
        assert (await db.async_get_model_state(BUILDING_MIDNIGHT_REPAIR_MARKER))["completed"]
    finally:
        await db.async_close()


async def test_offsetting_verified_transfers_leave_middle_day_untouched(tmp_path, brussels):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        days = (LEFT, RIGHT, "2026-10-27")
        a, b, c = map(rs.day_start_ts, days)
        await _sample(conn, a - 5, mode="dhw")
        for midnight in (b, c):
            await _sample(conn, midnight - 60)
            await _sample(conn, midnight + 60, mode="dhw")
        await _sample(conn, c + rs.day_length_s(days[-1]) + 60, mode="dhw")
        old = bh._heat_totals(await bh._heat_samples(conn), split=False)
        for day in days:
            kwh, seconds = bh._stored_heat(old.get(day))
            row = {"building_reconstructed": True, "heat_sh_s": seconds, "heat_sh_signed_kwh": kwh}
            await rs.upsert_days(conn, [(day, "all", row, [], True)])
        before = await _snapshot(conn)
        assert await bh.repair_midnight_heat(conn, REPORTS_STATE_KEY) == {"repaired_days": 2}
        after = await _snapshot(conn)
        assert before[RIGHT, "all"] == after[RIGHT, "all"]
        assert json.loads(after[days[-1], "all"]["data_json"])["heat_sh_s"] == 60
    finally:
        await db.async_close()
