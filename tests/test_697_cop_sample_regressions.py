"""Current COP decisions and durable recovery (#697)."""
from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import patch

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml import coordinator as co
from custom_components.daikin_cycle_ml.const import (
    ATTR_BUH_STEP1,
    ATTR_DEFROST_OPERATION,
    ATTR_FLOW_SENSOR,
    ATTR_INLET_WATER_R4T,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    ATTR_OUTDOOR_AIR_R1T,
    V2_STATS_HEAT_KEY,
)
from custom_components.daikin_cycle_ml.storage.db import CycleDB

ATTRS = {
    ATTR_DEFROST_OPERATION: False,
    ATTR_FLOW_SENSOR: 15.0,
    ATTR_INLET_WATER_R4T: 27.0,
    ATTR_LEAVING_WATER_BEFORE_BUH: 30.0,
    ATTR_OUTDOOR_AIR_R1T: 22.0,
    V2_STATS_HEAT_KEY: 4.0,
}


def _coord(db):
    c = co.DaikinCycleMLCoordinator.__new__(co.DaikinCycleMLCoordinator)
    c.db = db
    c.detector = SimpleNamespace(state="running")
    c._last_cop_sample_ts = 0.0
    c._last_mode_change_ts = 0.0
    c.options = {}
    c.hass = SimpleNamespace(states={})
    c.cop_sensor_entity = None
    return c


def _snap(now, **kw):
    d = dict(last_success_ts=now, last_sample_ts=now, attrs=dict(ATTRS),
             state="running", mode="heating", cop=4.0, cop_source="espaltherma_heat_output")
    return co.DataSnapshot(**(d | kw))


async def test_current_snapshot_records_mode_and_ignores_stop_and_defrost():
    db = CycleDB(":memory:")
    try:
        await db.async_initialize()
        now = time.time() - 1500
        c = _coord(db)
        c.data = _snap(now - 300)
        await c._maybe_collect_cop_sample(now, _snap(now, state="idle"))
        c.data = _snap(now, state="idle")
        dhw = _snap(now + 301, mode="dhw", attrs=ATTRS | {ATTR_BUH_STEP1: True})
        await c._maybe_collect_cop_sample(now + 301, dhw)
        c.data = _snap(now + 301)
        d = _snap(now + 602, attrs=ATTRS | {ATTR_DEFROST_OPERATION: True})
        await c._maybe_collect_cop_sample(now + 602, d)
        rows = await db.async_fetch_cop_samples()
        assert [(r["ts"], r["mode"]) for r in rows] == [(now + 301, "dhw")]
        # #239: keep BUH-tagged samples only in system/non-strict history.
        assert await db.async_fetch_cop_samples(include_buh=False) == []
    finally:
        await db.async_close()


@pytest.mark.parametrize("external", ["12", "0.00", "3"])
async def test_validated_cop_persists_live_fallback_and_provenance(external):
    db = CycleDB(":memory:")
    try:
        await db.async_initialize()
        now = time.time() - 1
        c = _coord(db)
        c.cop_sensor_entity = "sensor.test_cop"
        c.hass.states[c.cop_sensor_entity] = SimpleNamespace(state=external)
        c._compute_electrical_power = lambda _now, _attrs: (1000.0, "meter")
        cop, source = c._read_cop_effective(now, ATTRS)
        s = _snap(now, cop=cop, cop_source=source, cop_sensor_report_ts=now)
        await c._maybe_collect_cop_sample(now, s)
        rows = await db.async_fetch_cop_samples(include_artifacts=False)
        expected = 3.0 if external == "3" else 4.0
        assert [(r["cop"], r["cop_source"]) for r in rows] == [
            (expected, "cop_sensor" if external == "3" else "espaltherma_heat_output"),
        ]
        await c._maybe_collect_cop_sample(now + 301, _snap(now + 301, cop=12))
        assert await db.async_count_cop_samples() == 1
    finally:
        await db.async_close()


async def test_future_rows_do_not_seed_or_enter_current_windows():
    db = CycleDB(":memory:")
    try:
        await db.async_initialize()
        now = time.time() - 3000
        c = _coord(db)
        await db.async_insert_cop_sample({"ts": now + 7200, "mode": "heating", "cop": 9.0})
        with patch.object(time, "time", return_value=now):
            assert await db.async_fetch_cop_samples() == []
            assert await db.async_fetch_cop_samples_between(now - 100, now + 9000) == []
            assert await db.async_rollup_cop_hourly() == 0
            await c._maybe_collect_cop_sample(now, _snap(now))
        with patch.object(time, "time", return_value=now - 301):
            c._last_mode_change_ts = now
            await c._maybe_collect_cop_sample(now - 301, _snap(now - 301))
            assert [r["ts"] for r in await db.async_fetch_cop_samples()] == [now - 301]
        assert await db.async_count_cop_samples() == 3   # no clock-skew history deleted
    finally:
        await db.async_close()


@pytest.mark.parametrize("meter, expected", [(None, 1308.1), (1111.0, 1111.0)])
async def test_cooling_power_magnitude_and_meter_precedence(meter, expected):
    db = CycleDB(":memory:")
    try:
        await db.async_initialize()
        now = time.time() - 1
        c = _coord(db)
        attrs = ATTRS | {ATTR_LEAVING_WATER_BEFORE_BUH: 15.0, ATTR_INLET_WATER_R4T: 20.0}
        await c._maybe_collect_cop_sample(now, _snap(now, attrs=attrs, mode="cooling", power_w=meter))
        async with db._require().execute("SELECT mode, thermal_kw, power_w FROM cop_samples") as cur:
            row = await cur.fetchone()
        assert tuple(row) == ("cooling", pytest.approx(5.232, abs=0.001), expected)
    finally:
        await db.async_close()


async def test_stale_readings_do_not_reenter_history_but_equal_fresh_values_do():
    db = CycleDB(":memory:")
    try:
        await db.async_initialize()
        c = _coord(db)
        now = time.time() - 2500
        stale = _snap(now - 1800)
        for t in (now, now + 300, now + 600):
            await c._maybe_collect_cop_sample(t, stale)
        assert await db.async_count_cop_samples() == 0
        for t in (now + 900, now + 1200):
            await c._maybe_collect_cop_sample(t, _snap(t))
        assert [r["cop"] for r in await db.async_fetch_cop_samples()] == [4.0, 4.0]
    finally:
        await db.async_close()


@pytest.mark.parametrize("recovery", ["rollup", "maintenance", "close", "still_locked"])
async def test_queue_recovers_without_next_sample_and_reports_unsaved(tmp_path, caplog, recovery):
    path = tmp_path / "cop.sqlite"
    db = CycleDB(path, journal_mode="wal")
    await db.async_initialize()
    try:
        await db._require().execute("PRAGMA busy_timeout=1")
        now = time.time() - 1
        async with aiosqlite.connect(path, isolation_level=None) as other:
            await other.execute("BEGIN IMMEDIATE")
            result = await db.async_store_cop_sample({"ts": now, "mode": "heating", "cop": 4.0})
            assert result == "queued" and db.pending_cop_samples == 1
            if recovery != "still_locked":
                await other.execute("ROLLBACK")
            if recovery == "rollup":
                assert await db.async_rollup_cop_hourly() == 1
            elif recovery == "maintenance":
                await db.async_run_maintenance(vacuum=False)
            started = time.monotonic()
            await db.async_close()
            assert time.monotonic() - started < 3.0
        db = CycleDB(path)
        await db.async_open()
        rows = await db.async_fetch_cop_samples()
        if recovery == "still_locked":
            assert rows == []
            assert "Closing database with 1 unsaved queued COP sample(s)" in caplog.text
        else:
            assert [r["cop"] for r in rows] == [4.0]
    finally:
        await db.async_close()


async def test_real_refresh_does_not_log_previous_running_snapshot(hass):
    """The actual HA refresh must send its stopped tick to the sampler."""
    from custom_components.daikin_cycle_ml.const import ATTR_INV_FREQUENCY_RPS, ATTR_WATER_PUMP_OPERATION
    from tests.test_v2_ha_lifecycle_e2e import _make_entry, _set_mono_state

    db = CycleDB(":memory:")
    await db.async_initialize()
    try:
        _set_mono_state(hass)
        entry = _make_entry(hass, "cop_refresh_697")
        c = co.DaikinCycleMLCoordinator(hass, entry)
        c.db = db
        s = hass.states.get(c.source_entity)
        hass.states.async_set(c.source_entity, s.state, {
            **s.attributes, ATTR_INV_FREQUENCY_RPS: "0", ATTR_FLOW_SENSOR: "0",
            ATTR_WATER_PUMP_OPERATION: "OFF",
        })
        c.data = _snap(time.time() - 300)
        stopped = await c._async_update_data()
        assert stopped.state == "idle"
        assert not stopped.errors
        assert await db.async_count_cop_samples() == 0
    finally:
        await db.async_close()


async def test_cop_provenance_schema_upgrades_without_rewriting_history():
    db = CycleDB(":memory:")
    try:
        await db.async_initialize()
        now = time.time() - 20
        assert await db.async_store_cop_sample({"ts": now, "mode": "heating", "cop": 4.0}) == "stored"
        conn = db._require()
        await conn.execute("ALTER TABLE cop_samples DROP COLUMN cop_source")
        await conn.commit()
        assert (await db.async_fetch_cop_samples())[0]["cop_source"] is None
        assert await db.async_store_cop_sample(
            {"ts": now + 10, "mode": "heating", "cop": 3.0, "cop_source": "cop_sensor"},
        ) == "stored"
        assert [(r["cop"], r["cop_source"]) for r in await db.async_fetch_cop_samples()] == [
            (4.0, None), (3.0, "cop_sensor"),
        ]
    finally:
        await db.async_close()


async def test_queue_budget_reports_overflow_and_does_not_claim_durability(monkeypatch, caplog):
    """If the flush budget is exhausted, a new sample is only queued."""
    from collections import deque
    from unittest.mock import AsyncMock

    db = CycleDB(":memory:")
    await db.async_initialize()
    try:
        now = time.time() - 10
        old = {"ts": now, "mode": "heating", "cop": 3.0}
        new = {**old, "ts": now + 1, "cop": 4.0}
        db._pending_cop_samples = deque([old], maxlen=1)
        with monkeypatch.context() as m:
            m.setattr(db, "_drain_pending_cop_samples", AsyncMock())
            assert await db.async_store_cop_sample(new) == "queued"
        assert await db.async_count_cop_samples() == 0
        assert "dropping the oldest unsaved sample" in caplog.text
        assert await db.async_flush_pending_cop_samples() == 0
        assert [r["cop"] for r in await db.async_fetch_cop_samples()] == [4.0]
    finally:
        await db.async_close()


async def test_unexpected_flush_failure_keeps_pending_and_does_not_break_close(monkeypatch, caplog):
    from unittest.mock import AsyncMock

    db = CycleDB(":memory:")
    await db.async_initialize()
    db._pending_cop_samples.append({"ts": time.time() - 1, "mode": "heating", "cop": 4.0})
    with monkeypatch.context() as m:
        m.setattr(db, "async_ensure_cop_samples_table", AsyncMock(side_effect=RuntimeError("test schema failure")))
        assert await db.async_flush_pending_cop_samples() == 1
        assert await db.async_store_cop_sample({"ts": time.time(), "cop": 2.0}) == "failed"
    assert "Pending COP flush failed" in caplog.text
    with monkeypatch.context() as m:
        m.setattr(db, "async_flush_pending_cop_samples", AsyncMock(side_effect=RuntimeError("test shutdown failure")))
        await db.async_close()
    assert not db.is_open
    assert "COP shutdown flush failed" in caplog.text
    assert "unsaved queued COP sample" in caplog.text


async def test_failed_write_does_not_consume_current_sample_cadence(monkeypatch):
    from unittest.mock import AsyncMock

    db = CycleDB(":memory:")
    await db.async_initialize()
    try:
        c = _coord(db)
        now = time.time() - 1
        with monkeypatch.context() as m:
            m.setattr(db, "async_store_cop_sample", AsyncMock(return_value="failed"))
            await c._maybe_collect_cop_sample(now, _snap(now))
        assert c._last_cop_sample_ts == 0.0
        await c._maybe_collect_cop_sample(now, _snap(now))
        assert c._last_cop_sample_ts == now
        assert await db.async_count_cop_samples() == 1
    finally:
        await db.async_close()


def test_explicit_mode_does_not_use_legacy_detector_state():
    c = _coord(None)
    c.detector.state = "dhw"
    assert c._resolve_cop_sample_mode() == "dhw"
    assert c._resolve_cop_sample_mode(_snap(1.0, mode="cooling")) == "cooling"


@pytest.mark.parametrize("measured", [(1730.0, 62.0), (0.0, 0.0)])
async def test_v34_preserves_nonnull_power_and_rps(measured):
    db = CycleDB(":memory:")
    await db.async_initialize()
    try:
        # Even when a covering cycle offers another speed, keep the sample's
        # own measurement (including zero) and reconstruct only missing data.
        assert await db.async_insert_cycle({
            "start_ts": 1000, "end_ts": 1200, "duration_s": 200,
            "mode": "heating", "rps_avg": 44.0,
        })
        assert await db.async_insert_cop_sample({
            "ts": 1100, "mode": "heating", "cop": 4.0, "flow_lmin": 15.0,
            "r1t": 35.0, "r4t": 30.0, "power_w": measured[0], "rps": measured[1],
        })
        assert await db.async_migrate_to_v34() == {"samples_reconstructed": 1, "completed": True}
        async with db._require().execute(
            "SELECT thermal_kw, power_w, rps, is_reconstructed FROM cop_samples",
        ) as cur:
            row = await cur.fetchone()
        assert tuple(row) == (pytest.approx(5.2325), *measured, 1)
        assert await db.async_migrate_to_v34() == {"skipped": 1}
    finally:
        await db.async_close()


async def test_v34_recorded_fixture_copy_is_negative_control(tmp_path):
    """A repo fixture with no eligible NULL thermal stays unchanged."""
    import hashlib
    from pathlib import Path

    from tools.ingest_db import load

    fixture = Path(__file__).parent / "fixtures" / "db" / "epra12eav3_20261206.sql.gz"
    path = tmp_path / "v34-recorded-copy.sqlite"
    conn = load(fixture, path)
    conn.close()
    db = CycleDB(path)
    await db.async_open()
    try:
        async def sample_digest():
            # Compare scalar digests only; never print recorded row contents.
            async with db._require().execute(
                "SELECT id, thermal_kw, power_w, rps, is_reconstructed FROM cop_samples ORDER BY id",
            ) as cur:
                rows = [tuple(row) for row in await cur.fetchall()]
            return hashlib.sha256(repr(rows).encode()).hexdigest()

        before = await sample_digest()
        assert await db.async_migrate_to_v34() == {"skipped": 1}
        # Only the disposable copy loses its marker, to exercise the actual
        # SQL against this fixture as well as the already-completed path.
        await db._require().execute(
            "DELETE FROM model_state WHERE key = 'data_migration_v34_completed'",
        )
        await db._require().commit()
        assert await db.async_migrate_to_v34() == {"samples_reconstructed": 0, "completed": True}
        assert await sample_digest() == before
    finally:
        await db.async_close()


@pytest.mark.parametrize("migration, preserve_summaries", [("v31", False), ("v35", True)])
async def test_hourly_upgrade_distinguishes_summary_only_and_disqualified_raw(migration, preserve_summaries):
    db = CycleDB(":memory:")
    await db.async_initialize()
    try:
        # One hour with a power mode to rebuild, a mode whose raw was flagged
        # and a summary-only sibling. A separate summary-only hour is kept
        # by v35 as well. v31 explicitly retains its old orphan policy.
        hour = int(time.time() // 3600) - 2
        ts = hour * 3600 + 1
        for mode in ("heating", "dhw"):
            await db.async_insert_cop_sample({"ts": ts, "mode": mode, "cop": 4.0})
        assert await db.async_rollup_cop_hourly() == 2

        conn = db._require()
        for other_hour, mode in ((hour, "cooling"), (hour - 1, "heating")):
            await conn.execute(
                "INSERT INTO cop_hourly (ts_hour, mode, n_samples, cop_mean, updated_ts) "
                "VALUES (?, ?, 3, 5.0, ?)",
                (other_hour, mode, ts),
            )
        await conn.execute("UPDATE cop_samples SET is_transition_artifact=1 WHERE mode='dhw'")
        await conn.commit()

        await db.async_insert_cop_sample({"ts": ts + 30, "mode": "heating", "cop": 6.0})
        migrate = getattr(db, f"async_migrate_to_{migration}")
        assert await migrate() == {
            "hours_rebuilt": 1, "rows_deleted": 1 if preserve_summaries else 3, "completed": True,
        }
        assert await migrate() == {"skipped": 1}
        async with conn.execute(
            "SELECT ts_hour, mode, n_samples, cop_mean FROM cop_hourly ORDER BY ts_hour, mode",
        ) as cur:
            result = [tuple(row) for row in await cur.fetchall()]
        retained = [(hour - 1, "heating", 3, 5.0), (hour, "cooling", 3, 5.0)] if preserve_summaries else []
        assert result == [*retained, (hour, "heating", 2, 5.0)]
    finally:
        await db.async_close()


async def test_rollup_current_hour_includes_now_but_not_its_future_samples():
    db = CycleDB(":memory:")
    await db.async_initialize()
    try:
        start = int(time.time() // 3600) * 3600
        now = start + 900
        for ts, cop in ((start + 60, 4.0), (now, 5.0), (now + 60, 6.0), (start + 3600, 7.0)):
            await db.async_insert_cop_sample({"ts": ts, "mode": "heating", "cop": cop})
        with patch.object(time, "time", return_value=now):
            assert await db.async_rollup_cop_hourly() == 1
            rows = await db.async_query_cop_hourly(since_ts=start, until_ts=start + 7200)
            assert [(r["ts_hour"], r["n_samples"], r["cop_mean"]) for r in rows] == [(start // 3600, 2, 4.5)]
        with patch.object(time, "time", return_value=now + 60):
            assert await db.async_rollup_cop_hourly() == 1
            rows = await db.async_query_cop_hourly(since_ts=start)
            assert [(r["n_samples"], r["cop_mean"]) for r in rows] == [(3, 5.0)]
        assert await db.async_count_cop_samples() == 4  # invisible future rows are not deleted
    finally:
        await db.async_close()
