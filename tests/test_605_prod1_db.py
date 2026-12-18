"""#605: the prod-1 database (2026-09-26 .. 2026-12-06) as a test base.

``tests/fixtures/db/epra12eav3_20261206.sql.gz`` is the maintainer's
EPRA12EAV3 database (24/7 heating, nightly DHW, BUH power sensor),
anonymised by ``tools/ingest_db.py``. These tests replay what it holds:

- the stored history is consistent (no overlaps, at most 24 h per day,
  the hourly roll-up matches the samples);
- the current schema bootstrap opens it without changing its rows;
- the short-pause alerts it logged at the heating -> DHW hand-over
  (03:02 and 03:37, "34 min, less than 5 min") no longer fire;
- a day row without a closed run has no shortest run (was 0.0 min);
- the "COP below datasheet" text shows the 1 h mean that raised it and
  the datasheet COP (was the tick value, +42.2 %, and "(datasheet)").
"""
from __future__ import annotations

import gzip
import hashlib
import json
import shutil
import sqlite3
import time
from collections import deque
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.const import COP_DS_MIN_SAMPLES
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.engine.cycle_detector import MAX_CYCLE_DURATION_S
from custom_components.daikin_cycle_ml.engine import building_day
from custom_components.daikin_cycle_ml.engine.cycle_events import (continues, short_off_pause)
from custom_components.daikin_cycle_ml.engine.period_reports import build_mode_row
from custom_components.daikin_cycle_ml.storage import db as db_mod
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tools import ingest_db

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ROOT / "tests" / "fixtures" / "db"
FIXTURE = FIXTURE_DIR / "epra12eav3_20261206.sql.gz"
INDEX = json.loads((FIXTURE_DIR / "INDEX.json").read_text())
ENTRY = next(f for f in INDEX["files"] if f["file"] == FIXTURE.name)
SHORT_OFF_S = 5 * 60.0
SHORT_RUN_S = 20 * 60.0


def _tools():
    return ingest_db


@pytest.fixture(scope="module")
def db() -> sqlite3.Connection:
    conn = _tools().load(FIXTURE)
    conn.row_factory = sqlite3.Row
    return conn


@pytest.fixture
def utc_plus_1(monkeypatch):
    # the fixture stores the offset (+1 h in December), never a zone name
    monkeypatch.setenv("TZ", "Etc/GMT-1")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _cycles(db: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in db.execute("SELECT * FROM cycles ORDER BY start_ts")]


# ---------------------------------------------------------------- fixture


def test_row_counts_match_index(db):
    for table, n in ENTRY["rows"].items():
        assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == n, table
    assert ENTRY["first_day"] == "2026-09-26" and ENTRY["last_day"] == "2026-12-06"


def test_no_entity_id_left_but_placeholders():
    text = gzip.decompress(FIXTURE.read_bytes()).decode()
    ids = set(_tools().ENTITY_RE.findall(text))
    assert ids, "the source had entity ids in alerts / model state"
    assert all(obj.startswith("user_") or obj.startswith("daikin_cycle_ml") for _, obj in ids), ids


def test_ingest_is_stable(tmp_path):
    """Same source -> same rows, and the same bytes twice in one run (no time
    stamp in the gzip header). The bytes are not compared with the committed
    file: SQLite versions quote floats differently in a dump (CI)."""
    tools = _tools()
    src = tmp_path / "src.db"
    tools.load(FIXTURE, src).close()
    conn, summary = tools.build(src, 0)
    out, again = tmp_path / "a.sql.gz", tmp_path / "b.sql.gz"
    tools.dump_gz(conn, out)
    tools.dump_gz(conn, again)
    assert set(summary["rows"]) == set(tools.FIELDS)
    assert summary["rows"]["model_state"] == 0
    assert hashlib.sha256(out.read_bytes()).digest() == hashlib.sha256(again.read_bytes()).digest()
    fresh, orig = tools.load(out), tools.load(FIXTURE)
    for table in tools.TIME:
        assert summary["rows"][table] == ENTRY["rows"][table]
        cols = [r[1] for r in fresh.execute(f"PRAGMA table_info({table})")]
        assert set(cols) <= set(tools.FIELDS[table].split())
        numeric = ",".join(k for k in cols if k not in tools.ENUM)
        q = f"SELECT {numeric} FROM {table} ORDER BY {numeric}"
        assert fresh.execute(q).fetchall() == orig.execute(q).fetchall(), table
    short, info = tools.build(src, 3)
    assert short.execute("SELECT MIN(ts) FROM cop_samples").fetchone()[0] >= time.mktime(
        time.strptime(info["first_day"], "%Y-%m-%d"))


# -------------------------------------------------------------- invariants


def test_cycles_are_closed_ordered_and_consistent(db):
    cycles = _cycles(db)
    prev = None
    for c in cycles:
        assert c["end_ts"] is not None and c["duration_s"] > 0, c["id"]
        assert abs((c["end_ts"] - c["start_ts"]) - c["duration_s"]) <= 60, c["id"]
        assert c["duration_s"] <= 48 * 3600, c["id"]
        if prev is not None:
            assert c["start_ts"] >= prev["end_ts"] - 1.0, (prev["id"], c["id"])
        prev = c


def test_runtime_per_local_day_at_most_24h(db, utc_plus_1):
    per_day: dict[str, float] = {}
    for c in _cycles(db):
        t = c["start_ts"]
        while t < c["end_ts"]:
            day = time.strftime("%Y-%m-%d", time.localtime(t))
            nxt = time.mktime(time.strptime(day, "%Y-%m-%d")) + 86400
            end = min(c["end_ts"], nxt)
            per_day[day] = per_day.get(day, 0.0) + end - t
            t = end
    assert max(per_day.values()) <= 86400 + 1
    summary = db.execute("SELECT day, SUM(total_duration_s) s FROM daily_summary GROUP BY day").fetchall()
    assert summary and all(r["s"] <= 86400 + 1 for r in summary)


_MISMATCH_SQL = (
    "SELECT h.ts_hour, h.mode, h.n_samples, ("
    " SELECT COUNT(*) FROM cop_samples s WHERE s.ts >= h.ts_hour * 3600"
    " AND s.ts < h.ts_hour * 3600 + 3600 AND COALESCE(s.mode, 'unknown') = h.mode"
    " AND COALESCE(s.is_transition_artifact, 0) = 0 AND COALESCE(s.boiler_active, 0) = 0) AS n"
    " FROM cop_hourly h"
)


def _mismatches(conn: sqlite3.Connection) -> list[tuple]:
    return [tuple(r[:4]) for r in conn.execute(_MISMATCH_SQL) if r[2] != r[3]]


def test_stored_hours_cut_at_the_window_edge(db):
    """68 of 1348 stored hours hold fewer samples than cop_samples: each was
    rewritten 30 days (the roll-up window) after its hour."""
    off = _mismatches(db)
    assert len(off) == 68
    for hour, mode, _, _ in off:
        upd = db.execute("SELECT updated_ts FROM cop_hourly WHERE ts_hour = ? AND mode = ?",
                         (hour, mode)).fetchone()[0]
        assert 29 * 86400 < upd - hour * 3600 < 31 * 86400


@pytest.mark.asyncio
async def test_v35_repairs_the_cut_hours(tmp_path):
    path = tmp_path / "prod1.db"
    _tools().load(FIXTURE, path).close()
    cdb = CycleDB(path)
    await cdb.async_initialize()
    stats = await cdb.async_migrate_to_v35()
    assert stats == {"hours_rebuilt": 68, "rows_deleted": 0, "completed": True}
    assert await cdb.async_migrate_to_v35() == {"skipped": 1}
    await cdb.async_close()
    conn = sqlite3.connect(path)
    assert _mismatches(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM cop_hourly").fetchone()[0] == ENTRY["rows"]["cop_hourly"]
    conn.close()


@pytest.mark.asyncio
async def test_rollup_window_edge_keeps_the_whole_oldest_hour(tmp_path, monkeypatch):
    """A roll-up at 10:37 with a 24 h window re-rolled yesterday's 10:00
    hour from its 10:37 .. 10:59 samples only."""
    path = tmp_path / "prod1.db"
    _tools().load(FIXTURE, path).close()
    conn = sqlite3.connect(path)
    hour, n_full = conn.execute(
        "SELECT CAST(ts / 3600 AS INTEGER) h, COUNT(*) n FROM cop_samples WHERE mode = 'heating' "
        "AND COALESCE(is_transition_artifact, 0) = 0 AND ts > ? GROUP BY h HAVING n >= 11 ORDER BY h LIMIT 1",
        (ENTRY["newest_ts"] - 5 * 86400,)).fetchone()
    conn.close()
    monkeypatch.setattr(db_mod.time, "time", lambda: (hour + 24) * 3600 + 37 * 60)
    cdb = CycleDB(path)
    await cdb.async_initialize()
    await cdb.async_rollup_cop_hourly(window_hours=24)
    await cdb.async_close()
    got = sqlite3.connect(path).execute(
        "SELECT n_samples FROM cop_hourly WHERE ts_hour = ? AND mode = 'heating'", (hour,)).fetchone()[0]
    assert got == n_full


@pytest.mark.asyncio
async def test_schema_bootstrap_keeps_every_row(db, tmp_path):
    path = tmp_path / "prod1.db"
    _tools().load(FIXTURE, path).close()
    cdb = CycleDB(path)
    await cdb.async_initialize()
    await cdb.async_close()
    after = sqlite3.connect(path)
    for table, n in ENTRY["rows"].items():
        assert after.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == n, table
    after.close()


@pytest.mark.asyncio
async def test_rollup_on_prod1_samples_reproduces_stored_hours(db, tmp_path, monkeypatch):
    path = tmp_path / "prod1.db"
    _tools().load(FIXTURE, path).close()
    before = {(r[0], r[1]): (r[2], r[3]) for r in sqlite3.connect(path).execute(
        "SELECT ts_hour, mode, n_samples, cop_mean FROM cop_hourly")}
    monkeypatch.setattr(db_mod.time, "time", lambda: ENTRY["newest_ts"] + 60)
    cdb = CycleDB(path)
    await cdb.async_initialize()
    await cdb.async_rollup_cop_hourly(window_hours=24 * 7)
    await cdb.async_close()
    after = {(r[0], r[1]): (r[2], r[3]) for r in sqlite3.connect(path).execute(
        "SELECT ts_hour, mode, n_samples, cop_mean FROM cop_hourly")}
    week = ENTRY["newest_ts"] / 3600 - 24 * 7 + 1
    for key, (n, mean) in before.items():
        if week <= key[0] < ENTRY["newest_ts"] // 3600:
            assert after[key][0] == n and after[key][1] == pytest.approx(mean, abs=1e-9), key


# ------------------------------------------------------------------ replays


def test_short_off_not_alerted_at_the_dhw_handover(db):
    """prod-1 logged short_off at 03:02 ("1 min") and 03:37 ("34 min, less
    than 5 min") on 12-03, 12-04 and 12-06: a 4.5 min pause the morning
    before, alerted when the 21 h run after it closed. Fixed in #606."""
    alerts = db.execute(
        "SELECT ts FROM alerts WHERE alert_type = 'short_off' AND ts >= ? ORDER BY ts",
        (time.mktime((2026, 12, 3, 0, 0, 0, 0, 0, 0)) - 3600,),
    ).fetchall()
    assert len(alerts) == 6
    cycles = _cycles(db)
    for (ts,) in alerts:
        closed = [c for c in cycles if c["end_ts"] <= ts]
        recs = []
        for c in closed[-2:]:
            i = cycles.index(c)
            prev = cycles[i - 1] if i else None
            rec = dict(c, off_s=c["start_ts"] - prev["end_ts"] if prev else None)
            rec["continued"] = continues(c, prev, cap_s=MAX_CYCLE_DURATION_S)
            recs.append(rec)
        assert recs[-1]["off_s"] < SHORT_OFF_S  # the pause is real ...
        assert ts - recs[-1]["start_ts"] > 3600  # ... but a day old
        assert short_off_pause(recs, now=ts, short_off_s=SHORT_OFF_S,
                               short_run_s=SHORT_RUN_S) is None


def test_day_without_closed_run_has_no_shortest_run(db):
    """12-06 heating: 2 runs overlap the day, none closed yet (duration_min
    NULL); the day row said run_min_min 0.0 next to run_max_min 174.5."""
    row = dict(db.execute(
        "SELECT * FROM daily_summary WHERE day = '2026-12-06' AND mode = 'heating'").fetchone())
    assert row["duration_min"] is None and row["runs"] == 2
    out = build_mode_row({"daily_summary": row}, sample_interval_s=300)
    assert out["run_min_min"] is None
    assert out["run_max_min"] == pytest.approx(row["duration_max"] / 60, abs=0.05)
    for r in db.execute("SELECT * FROM daily_summary"):
        m = build_mode_row({"daily_summary": dict(r)}, sample_interval_s=300)
        if m["run_min_min"] is not None and m["run_max_min"] is not None:
            assert m["run_min_min"] <= m["run_max_min"]


def _bare_coordinator():
    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.options = {}
    c._kmeans_stale = {}
    c._db_retention_stale = {}
    c._energy_daily_anomaly = {}

    class _Store:
        def last_cycle(self):
            return {"mode": "heating", "duration_s": 3600}

    c.store = _Store()
    return c


def test_cop_below_datasheet_text_shows_the_mean_and_datasheet_cop(db):
    """prod-1 11-27 20:31: "COP below datasheet ... differs 42.2 % from the
    datasheet value (datasheet)". The alert is raised by the 1 h mean; the
    text took the tick value and a cache key that is never set."""
    logged = db.execute(
        "SELECT message FROM alerts WHERE alert_type = 'cop_vs_datasheet_low' ORDER BY ts").fetchall()
    assert any("differs 42.2 %" in m[0] and "(datasheet)" in m[0] for m in logged)

    c = _bare_coordinator()
    now = time.time()
    c._cop_ds_window = deque((now - i, -24.0) for i in range(COP_DS_MIN_SAMPLES))
    c._datasheet_cache = {"cop_vs_datasheet_pct": 42.2, "cop_datasheet_live": 4.05}
    snap = DataSnapshot()
    snap.cop_vs_datasheet_pct = 42.2
    ctx = c._build_alert_context(snap)["cop_vs_datasheet_low"]
    assert ctx["pct_diff"] == "-24.0"
    assert ctx["cop_expected"] == "4.05"


def test_cop_below_datasheet_text_without_window_uses_tick():
    c = _bare_coordinator()
    c._cop_ds_window = deque()
    c._datasheet_cache = {}
    snap = DataSnapshot()
    snap.cop_vs_datasheet_pct = -18.0
    ctx = c._build_alert_context(snap)["cop_vs_datasheet_low"]
    assert ctx["pct_diff"] == "-18.0" and ctx["cop_expected"] == "datasheet"


def test_load_into_file_roundtrip(tmp_path):
    path = tmp_path / "x.db"
    conn = _tools().load(FIXTURE, path)
    conn.close()
    shutil.copy(path, tmp_path / "y.db")
    assert sqlite3.connect(tmp_path / "y.db").execute("SELECT COUNT(*) FROM cycles").fetchone()[0] == ENTRY["rows"]["cycles"]


def test_room_drift_stays_with_the_room_sensor(db):
    """prod-1 12-04 / 12-05: the room sensor read 22.41 .. 22.1; at midnight
    it was unavailable for a tick and the unit's fixed 20.0 became 12-04's
    last and 12-05's first value: drift -2.41 K / +2.09 K, both days judged
    "room_drift" and left out of the heat-loss check."""
    acc_04 = json.loads(db.execute(
        "SELECT value_json FROM model_state WHERE key = 'runtime_acc.2026-12-04'").fetchone()[0])["building"]
    acc_05 = json.loads(db.execute(
        "SELECT value_json FROM model_state WHERE key = 'runtime_acc.2026-12-05'").fetchone()[0])["building"]
    assert (acc_04["indoor_first"], acc_04["indoor_last"]) == (22.41, 20.0)
    assert (acc_05["indoor_first"], acc_05["indoor_last"]) == (20.0, 22.09)

    view = {"Leaving water temp. before BUH (R1T)": 31.0, "Inlet water temp. (R4T)": 28.0, "Flow sensor (l/min)": 16.0}
    day4 = building_day.new_acc()
    for t_in in (22.41, 22.3, 22.1):
        building_day.tick(day4, view, dt_s=3600, indoor=t_in, indoor_src="sensor", sun_elevation=None, hour=12)
    building_day.tick(day4, view, dt_s=30, indoor=20.0, indoor_src="controller", sun_elevation=None, hour=23)
    assert building_day.day_fields({"building": day4})["indoor_drift"] == pytest.approx(-0.31)

    day5 = building_day.new_acc()
    building_day.tick(day5, view, dt_s=30, indoor=20.0, indoor_src="controller", sun_elevation=None, hour=0)
    for t_in in (21.6, 21.9, 22.09):
        building_day.tick(day5, view, dt_s=3600, indoor=t_in, indoor_src="sensor", sun_elevation=None, hour=1)
    f = building_day.day_fields({"building": day5})
    assert f["indoor_drift"] == pytest.approx(0.49) and f["indoor_source"] == "sensor"
    night = building_day._night_fields(day5)
    assert night["night_indoor_drift"] == pytest.approx(0.49)
    building_day.tick(day5, view, dt_s=30, indoor=20.0, indoor_src="controller", sun_elevation=None, hour=2)
    assert building_day._night_fields(day5)["night_indoor_drift"] == pytest.approx(0.49)

    unit_only = building_day.new_acc()
    for t_in in (20.0, 20.5):
        building_day.tick(unit_only, view, dt_s=3600, indoor=t_in, indoor_src="controller", sun_elevation=None)
    assert building_day.day_fields({"building": unit_only})["indoor_drift"] == pytest.approx(0.5)
