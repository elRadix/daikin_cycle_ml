"""#1222: COP sample power provenance, observed stability and heat evidence.

The prod-1 audit found ``power_stable = 1`` on every stored sample (the
source path hard-coded it), power that may be derived from the COP itself,
and legacy samples without water-side heat. Rows below follow the audit's
categories; values are synthetic.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import State

from custom_components.daikin_cycle_ml import ml_shadow
from custom_components.daikin_cycle_ml.const import COP_SAMPLE_INTERVAL_S
from custom_components.daikin_cycle_ml.engine import cop_context_evidence as e
from custom_components.daikin_cycle_ml.storage import building_query as bq
from custom_components.daikin_cycle_ml.storage import cop_provenance as cp
from custom_components.daikin_cycle_ml.storage.db import CycleDB

T0 = 1_797_000_000.0
STEP = COP_SAMPLE_INTERVAL_S

# ---------- classification ------------------------------------------------------


@pytest.mark.parametrize(("meter", "derived", "previous", "expected"), [
    (2000.0, None, None, ("meter", "unknown")),                         # first metered sample
    (2000.0, None, (T0 - STEP, 1900.0), ("meter", "similar_endpoints")),
    (2000.0, None, (T0 - STEP, 1700.0), ("meter", "step")),             # 17.6 % apart
    (2000.0, None, (T0 - STEP - 61, 2000.0), ("meter", "unknown")),     # not the adjacent sample
    (2000.0, None, (T0 - 10, 2000.0), ("meter", "unknown")),
    (None, 950.0, (T0 - STEP, 2000.0), ("from_cop", "unknown")),        # heat / COP: not independent
    (0.0, None, None, (None, "unknown")),
    (float("nan"), None, None, (None, "unknown")),
    (True, None, None, (None, "unknown")),
])
def test_classify(meter: Any, derived: Any, previous: Any, expected: tuple[str | None, str]) -> None:
    assert cp.classify(meter, derived, T0, previous) == expected


# ---------- the sample path stores what it observed --------------------------------


def _coord(power: list[float | None]):
    from tests.test_218_evlq_hybrid import _cop_coord

    c = _cop_coord(state="running", boiler_active=False)
    c.hass = MagicMock()
    readings = iter(power)
    c._read_power_w = lambda: next(readings)
    c._cop_power_prev = None
    return c


async def _collect(c: Any, times: list[float],
                   reports: list[tuple[str, float, float]] | None = None) -> list[dict[str, Any]]:
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator

    for i, t in enumerate(times):
        if reports is not None:
            c.power_sensor, stamp, watts = reports[i]
            c.hass.states.get.return_value = State(
                c.power_sensor, str(watts), {"unit_of_measurement": "W"},
                last_updated=datetime.fromtimestamp(T0 - 7200, UTC),
                last_reported=datetime.fromtimestamp(stamp, UTC),
            )
        await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=t)
    return [call.args[0] for call in c.db.async_insert_cop_sample.await_args_list]


async def test_source_samples_record_observed_stability_not_an_assumed_flag() -> None:
    power = [2000.0, 2050.0, 2600.0, 2600.0]
    c = _coord(power)
    ts = [T0, T0 + STEP, T0 + 2 * STEP, T0 + 4 * STEP]
    rows = await _collect(c, ts, [("sensor.power", t, watts) for t, watts in zip(ts, power, strict=True)])
    assert [(r["power_basis"], r["power_stability"], r["power_stable"]) for r in rows] == [
        ("meter", "unknown", False),             # nothing to compare with yet
        ("meter", "similar_endpoints", True),
        ("meter", "step", False),                # +27 %
        ("meter", "unknown", False),             # a missed sample in between
    ]


@pytest.mark.parametrize(("reports", "expected"), [
    ([("sensor.power", T0 - 3600, 1150.0)] * 2, "unknown"),
    ([("sensor.power", T0, 1150.0)] * 2, "unknown"),
    ([("sensor.power", T0, 1150.0), ("sensor.power", T0 + STEP, 1150.0)], "similar_endpoints"),
    ([("sensor.power", T0, 1150.0), ("sensor.other", T0 + STEP, 1150.0)], "unknown"),
    ([("sensor.power", T0, 1150.0), ("sensor.power", T0 + STEP + 1, 1150.0)], "unknown"),
    ([("sensor.power", T0, 1150.0), ("sensor.power", T0 + STEP, 1300.0)], "unknown"),
])
async def test_meter_power_samples_need_distinct_fresh_reports(reports, expected) -> None:
    c = _coord([1150.0, 1150.0])
    rows = await _collect(c, [T0, T0 + STEP], reports)
    assert [(r["power_basis"], r["power_stability"]) for r in rows] == [
        ("meter", "unknown"), ("meter", expected)]
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE TABLE samples (power_basis, power_stability, flow_lmin, thermal_kw)")
        conn.executemany("INSERT INTO samples VALUES (:power_basis, :power_stability, :flow_lmin, :thermal_kw)", rows)
        assert conn.execute(
            f"SELECT COUNT(*) FROM samples WHERE {cp.STEADY_METER} AND {cp.INDEPENDENT_HEAT}"
        ).fetchone() == (int(expected == "similar_endpoints"),)


@pytest.mark.parametrize(("entity", "watts"), [
    (None, 1150.0), ("", 1150.0), ("sensor.power", None),
    ("sensor.power", float("inf")), ("sensor.power", 0.0),
])
def test_cop_meter_report_needs_meter_identity_and_positive_power(entity, watts) -> None:
    from custom_components.daikin_cycle_ml.coordinator import _cop_meter_report

    c = _coord([])
    c.power_sensor = entity
    assert _cop_meter_report(c, T0, watts) is None


@pytest.mark.parametrize(("reported", "state", "unit", "expected"), [
    (None, "1150", "W", None),
    (T0, "unavailable", "W", None),
    (T0, "1.15", "kWh", None),
    (T0, "1.15", "kW", ("sensor.power", T0)),
])
def test_cop_meter_report_needs_report_time_and_power_units(reported, state, unit, expected) -> None:
    from custom_components.daikin_cycle_ml.coordinator import _cop_meter_report

    c = _coord([])
    c.power_sensor = "sensor.power"
    c.hass.states.get.return_value = None if reported is None else State(
        c.power_sensor, state, {"unit_of_measurement": unit},
        last_reported=datetime.fromtimestamp(reported, UTC),
    )
    assert _cop_meter_report(c, T0, 1150.0) == expected


async def test_without_a_meter_power_is_derived_from_the_cop_and_never_steady() -> None:
    c = _coord([None, None])
    rows = await _collect(c, [T0, T0 + STEP])
    assert [(r["power_basis"], r["power_stability"], r["power_stable"]) for r in rows] == [
        ("from_cop", "unknown", False), ("from_cop", "unknown", False)]
    assert rows[0]["power_w"] == pytest.approx(rows[0]["thermal_kw"] / 4.5 * 1000, abs=0.2)
    assert c._cop_power_prev is None


# ---------- storage and data migration v38 -------------------------------------------

_OLD_SCHEMA = (
    "CREATE TABLE cop_samples (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, cop REAL NOT NULL, "
    "lwt REAL, outdoor REAL, r1t REAL, r4t REAL, flow_lmin REAL, power_stable INTEGER DEFAULT 0, "
    "mode TEXT DEFAULT 'unknown', source TEXT DEFAULT 'interval', cop_source TEXT, mode_original TEXT, "
    "is_transition_artifact INTEGER DEFAULT 0, boiler_active INTEGER DEFAULT 0, boiler_mode TEXT DEFAULT '', "
    "thermal_kw REAL, power_w REAL, rps REAL, is_reconstructed INTEGER DEFAULT 0, buh_active INTEGER DEFAULT 0)"
)


async def test_migration_v38_keeps_history_and_marks_it_unknown(tmp_path) -> None:
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(_OLD_SCHEMA)
        conn.executemany("INSERT INTO cop_samples (ts, cop, power_stable, mode) VALUES (?, 4.0, ?, 'heating')",
                         [(T0, 1), (T0 + STEP, 1), (T0 + 2 * STEP, 0)])
        conn.commit()
    db = CycleDB(str(path))
    await db.async_open()
    try:
        await db.async_initialize()
        stats = await db.async_migrate_to_v38()
        assert stats == {"columns_added": 0, "unknown_rows": 3, "legacy_power_stable_rows": 2,
                         "completed": True}           # the table check added the columns already
        assert await db.async_migrate_to_v38() == {"skipped": 1}
        conn = db._require()
        async with conn.execute("SELECT power_stable, power_basis, power_stability FROM cop_samples ORDER BY ts") as cur:
            assert [tuple(r) for r in await cur.fetchall()] == [(1, None, None), (1, None, None), (0, None, None)]
        await db.async_insert_cop_sample({"ts": T0 + 3 * STEP, "cop": 4.0, "mode": "heating", "power_stable": True,
                                          "power_basis": "meter", "power_stability": "similar_endpoints"})
        await db.async_insert_cop_sample({"ts": T0 + 4 * STEP, "cop": 4.0, "mode": "heating",
                                          "power_basis": "estimated", "power_stability": 1})
        assert await cp.summary(conn) == {"meter/similar_endpoints": 1, "unknown/unknown": 4}
    finally:
        await db.async_close()


async def test_migration_adds_columns_to_a_table_without_them(tmp_path) -> None:
    db = MagicMock()
    db.async_get_model_state = AsyncMock(return_value=None)
    db.async_set_model_state = AsyncMock()
    db.async_ensure_cop_samples_table = AsyncMock()
    import aiosqlite

    async with aiosqlite.connect(tmp_path / "bare.db") as conn:
        await conn.execute(_OLD_SCHEMA)
        await conn.execute("INSERT INTO cop_samples (ts, cop, power_stable) VALUES (1, 4, 1)")
        db._require = lambda: conn
        stats = await cp.migrate_v38(db)
        assert stats == {"columns_added": 2, "unknown_rows": 1, "legacy_power_stable_rows": 1, "completed": True}
        db.async_set_model_state.assert_awaited_once_with(cp.MIGRATION_MARKER, stats)
        assert await cp.add_columns(conn) == 0
        await conn.execute("DROP TABLE cop_samples")
        assert await cp.summary(conn) == {"error": "OperationalError"}


# ---------- legacy thermal evidence cannot qualify as delivered heat ----------------

# (flow, r1t, r4t, thermal_kw): the audit's zero-flow and non-positive dT rows,
# a stored heat value without flow, and one measured sample.
_HEAT_ROWS = [(0.0, 32.0, 28.0, None), (15.0, 30.0, 30.5, None), (0.0, 32.0, 28.0, 6.0), (15.0, 32.0, 28.0, 4.186)]


async def _heat_db(tmp_path) -> CycleDB:
    db = CycleDB(str(tmp_path / "heat.db"))
    await db.async_open()
    await db.async_initialize()
    for i, (flow, r1t, r4t, kw) in enumerate(_HEAT_ROWS):
        await db.async_insert_cop_sample({"ts": T0 + i * STEP, "cop": 4.0, "mode": "heating", "outdoor": 2.0,
                                          "lwt": r1t, "r1t": r1t, "r4t": r4t, "flow_lmin": flow,
                                          "thermal_kw": kw, "rps": 60.0})
    return db


async def test_max_heat_learning_reads_only_measured_water_side_heat(tmp_path) -> None:
    db = await _heat_db(tmp_path)
    try:
        rows = await db.async_hmax_samples(T0 - 1)
        assert [r[3] for r in rows] == [pytest.approx(4.186)]
    finally:
        await db.async_close()


async def test_building_minimum_heat_reads_only_measured_water_side_heat(tmp_path, monkeypatch) -> None:
    import datetime as dt

    db = await _heat_db(tmp_path)
    seen: list[Any] = []
    monkeypatch.setattr(bq.hl, "pmin_fit", lambda pts: seen.extend(pts))
    try:
        today = (dt.date.fromtimestamp(T0) + dt.timedelta(days=1)).isoformat()
        await bq.pmin(db._require(), today, 70.0)
        assert seen == [(2.0, pytest.approx(4.186))]
    finally:
        await db.async_close()


@pytest.mark.parametrize(("flow", "kw", "reason"), [
    (0.0, None, "unsupported_water_heat"), (15.0, None, "unsupported_water_heat"),
    (0.0, 6.0, "unsupported_water_heat"), (15.0, 4.186, "missing_power"),
])
def test_ml_v3_rejects_samples_without_water_side_heat(flow: float, kw: float | None, reason: str) -> None:
    row = {"flow_lmin": flow, "thermal_kw": kw, "power_w": None, "is_transition_artifact": 0,
           "buh_active": 0, "boiler_active": 0}
    assert ml_shadow._quality(row, None, True) == reason


# ---------- offline evidence reads the observed stability ---------------------------

_BASE = {"mode": "heating", "source": "interval", "cop": 4.1, "outdoor": 4.0, "lwt": 32.0, "power_w": 1000.0,
         "is_transition_artifact": 0, "boiler_active": 0, "buh_active": 0, "is_reconstructed": 0,
         "power_stable": 1, "cop_source": "computed_power_meter"}
_TS = (10, 310, 910, 1510, 1810, 2410, 2710, 3310)


def test_offline_evidence_uses_observed_stability_and_labels_legacy_rows() -> None:
    steady = [{**_BASE, "ts": ts, "power_stability": "similar_endpoints"} for ts in _TS]
    hours, audit = e.aggregate(steady)
    assert len(hours) == 1 and "legacy_power_flag" not in audit
    mixed = [{**_BASE, "ts": ts, "power_stability": s}
             for ts, s in zip(_TS, ("step", None, "unknown", *["similar_endpoints"] * 5), strict=True)]
    _, audit = e.aggregate(mixed)
    assert audit["reported_exclusion"] == 1 and audit["power_stability_unknown"] == 2
    legacy = [{**_BASE, "ts": ts} for ts in _TS]
    hours, audit = e.aggregate(legacy)
    assert len(hours) == 1 and audit["legacy_power_flag"] == 8


async def test_diagnostics_list_samples_per_power_basis(tmp_path) -> None:
    from custom_components.daikin_cycle_ml.diagnostics import _db_extra

    db = await _heat_db(tmp_path)
    try:
        assert (await _db_extra(db))["cop_power_provenance"] == {"unknown/unknown": 4}
    finally:
        await db.async_close()
    broken = MagicMock(is_open=True, async_daily_summary=AsyncMock(return_value=[]),
                       async_get_model_state=AsyncMock(return_value=None))
    broken._require.side_effect = RuntimeError("closed")
    assert "cop_power_provenance" not in await _db_extra(broken)


@pytest.mark.parametrize(
    ("case", "expected"), [
        ("split", []),
        ("external", []),
        ("flag_off_but_power", []),
        ("flag_off_bad_total", []), ("flag_off_stale_zero", []), ("flag_off_duplicate", []),
        ("stale", []), ("invalid", []), ("missing", []), ("duplicate", []),
        ("zero", []), ("wrong_total", []), ("estimated_total", []),
        ("main_mismatch", []), ("stale_main", []),
        ("inactive", [(2.75, 900., "meter", "unknown", 0),
                      (2.75, 900., "meter", "similar_endpoints", 0)]),
        ("whole_system", [(2.75, 900., "meter", "unknown", 1),
                          (2.75, 900., "meter", "similar_endpoints", 1)]),
    ],
)
async def test_cop_split_meter_scope_in_real_sqlite(monkeypatch, case, expected) -> None:
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator as C
    from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1
    from tests.test_218_evlq_hybrid import _cop_coord

    c = _cop_coord("running", False)
    c.hass = MagicMock()
    c.power_sensor = "sensor.main"
    c.buh_power_sensor = (
        None if case == "whole_system" else c.power_sensor if case.endswith("duplicate") else "sensor.backup"
    )
    c._power_from_buh_meter = lambda: C._power_from_buh_meter(c)
    c._cop_sensor_report_fresh = C._cop_sensor_report_fresh
    c.cop_sensor_entity = "sensor.cop"
    s = c.data
    s.power_w = 900.
    s.electrical_power_w = 900. if case in {"wrong_total", "inactive", "whole_system", "flag_off_stale_zero"} else 1900.
    s.electrical_power_source = "inverter_estimated_v1" if case == "estimated_total" else "power_meter"
    s.cop, s.cop_source = 2.75, "cop_sensor" if case == "external" else "computed_power_meter"
    s.attrs[ATTR_BUH_STEP1] = "OFF" if case == "inactive" or case.startswith("flag_off_") else "ON"
    c.db = CycleDB(":memory:")
    await c.db.async_open()
    await c.db.async_initialize()
    collect = AsyncMock()
    monkeypatch.setattr(ml_shadow, "collect", collect)
    try:
        for t in (T0, T0 + STEP):
            s.last_success_ts = s.cop_sensor_report_ts = t

            def state(entity, t=t):
                if case == "missing" and entity == "sensor.backup":
                    return None
                if entity == "sensor.cop":
                    watts, unit, stamp = "2.75", None, t
                elif entity == c.power_sensor:
                    watts = "850" if case == "main_mismatch" else "900"
                    unit, stamp = "W", t - 3600 if case == "stale_main" else t
                else:
                    watts = "0" if case in {"zero", "inactive", "flag_off_bad_total", "flag_off_stale_zero"} else "1.0"
                    unit = "kWh" if case in {"invalid", "external"} else "kW"
                    stamp = t - 3600 if case in {"stale", "flag_off_stale_zero"} else t
                return State(entity, watts, {"unit_of_measurement": unit},
                             last_reported=datetime.fromtimestamp(stamp, UTC))

            c.hass.states.get.side_effect = state
            await C._maybe_collect_cop_sample(c, t, s)
        async with c.db._require().execute(
            "SELECT cop,power_w,power_basis,power_stability,buh_active FROM cop_samples ORDER BY ts"
        ) as cursor:
            rows = [tuple(row) for row in await cursor.fetchall()]
        assert rows == expected
        assert collect.await_count == len(expected)
    finally:
        await c.db.async_close()


@pytest.mark.parametrize(
    ("case", "expected"), [
        ("stale_backup", None), ("unknown_cop_with_input", None),
        ("unknown_cop_backup_off", 0.11), ("idle", 0.11),
        ("old_snapshot", 0.11), ("gap_write_failed", None),
        ("between_samples", None), ("settling", None),
        ("between_idle", 0.11), ("between_heating", 0.11), ("between_no_cycle", 0.11),
        ("between_missing_backup", 0.11), ("between_missing_main", 0.11),
        ("between_same_meter", 0.11), ("between_stale_backup", 0.11),
        ("between_off", 0.11), ("between_stale_source", 0.11), ("between_future_source", 0.11),
        ("between_source_uninitialized", 0.11), ("between_write_retry", None),
    ],
)
async def test_rejected_dhw_split_meter_observation_breaks_integration_after_reopen(tmp_path, case, expected) -> None:
    from unittest.mock import patch
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator as C
    from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1
    from custom_components.daikin_cycle_ml.storage import dhw_samples
    from tests.test_218_evlq_hybrid import _cop_coord

    db = CycleDB(str(tmp_path / "gap.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        # Without the gap an upper-bound 330 s interval looks like polling jitter
        # and both weeks have 100% artificial coverage.
        for start, watts, stamps in [
            (T0, 1500., (0., 330., 630.)),
            (T0 + 1000, 900., (0., 300., 600.)),
        ]:
            await db._require().execute(
                "INSERT INTO cycles(start_ts,end_ts,mode) VALUES(?,?,'dhw')",
                (start, start + stamps[-1]),
            )
            for offset in stamps:
                await db.async_store_cop_sample({
                    "ts": start + offset, "mode": "dhw", "cop": 2.75,
                    "power_w": watts, "power_basis": "meter",
                })
        boundary = (T0, T0 + 900, T0 + 2000)
        assert await dhw_samples.meter_change(db._require(), *boundary) == 0.11
        c = _cop_coord("running", False)
        c.db = db
        c.hass = MagicMock()
        c.power_sensor, c.buh_power_sensor = "sensor.main", "sensor.backup"
        c._power_from_buh_meter = lambda: C._power_from_buh_meter(c)
        c._resolve_cop_sample_mode.return_value = "dhw"
        c._last_cop_sample_ts = T0
        c._dhw_meter_gap_window = None
        s = c.data
        s.cop, s.cop_source = (None, "heat_unknown") if case.startswith("unknown_cop") else (2.75, "computed_power_meter")
        backup_off = case in ("unknown_cop_backup_off", "between_off")
        s.power_w, s.electrical_power_w, s.electrical_power_source = 900., (900. if backup_off else 1900.), "power_meter"
        s.attrs[ATTR_BUH_STEP1] = "OFF" if backup_off else "ON"
        s.state = "idle" if case in ("idle", "between_idle") else "running"
        t = T0 + (150. if case.startswith("between_") else 300.)
        if case.startswith("between_") or case == "settling":
            s.cycle_start_ts = 0. if case == "between_no_cycle" else T0
            s.mode = "heating" if case == "between_heating" else "dhw"
            s.cop, s.cop_source = None, "heat_unknown"
        if case == "settling":
            c._last_mode_change_ts = T0 + 200.
            c.options = {}
        if case == "between_missing_main":
            c.power_sensor = None
        if case == "between_missing_backup":
            c.buh_power_sensor = None
        if case == "between_same_meter":
            c.buh_power_sensor = c.power_sensor
        s.last_success_ts = t - 3600 if case in ("old_snapshot", "between_stale_source") else t
        if case == "between_future_source":
            s.last_success_ts = t + 10.
        if case == "between_source_uninitialized":
            s.last_success_ts = 0.

        def state(entity):
            main = entity == c.power_sensor
            watts = "900" if main else "0" if backup_off else "1000"
            when = t - 3600 if not main and case in ("stale_backup", "between_stale_backup") else t
            return State(entity, watts, {"unit_of_measurement": "W"},
                         last_reported=datetime.fromtimestamp(when, UTC))

        c.hass.states.get.side_effect = state
        if case == "gap_write_failed":
            c.db = MagicMock()
            c.db.async_store_cop_sample = AsyncMock(return_value="failed")
        if case == "between_write_retry":
            with patch.object(db, "async_store_cop_sample", AsyncMock(return_value="failed")) as failed:
                await C._maybe_collect_cop_sample(c, t, s)
                failed.assert_awaited_once()
                assert getattr(c, "_dhw_meter_gap_window", None) is None
        await C._maybe_collect_cop_sample(c, t, s)
        if case in ("between_samples", "between_write_retry"):
            assert c._last_cop_sample_ts == T0
            # Repeated reports from the same cycle must not spam the ledger.
            with patch.object(db, "async_store_cop_sample", wraps=db.async_store_cop_sample) as store:
                await C._maybe_collect_cop_sample(c, t + 30.0, s)
                store.assert_not_awaited()
                # An accepted COP endpoint closes the previous marker window;
                # a second draw must be recorded for the shadow learner too.
                c._last_cop_sample_ts = T0 + 330.
                t = T0 + 480.
                s.last_success_ts = t
                await C._maybe_collect_cop_sample(c, t, s)
                store.assert_awaited_once_with({"ts": t, "dhw_meter_gap": True})
        if case == "gap_write_failed":
            assert c._last_cop_sample_ts == T0
            c.db.async_store_cop_sample.assert_awaited_once_with({"ts": t, "dhw_meter_gap": True})
            return
        assert await db.async_count("cop_samples") == 6
        await db.async_close()
        await db.async_open()
        await db.async_initialize()
        assert await dhw_samples.meter_change(db._require(), *boundary) == expected
    finally:
        await db.async_close()


@pytest.mark.parametrize("settling", [False, True])
async def test_cop_compatibility_skip_without_snapshot_does_not_store_gap(settling: bool) -> None:
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator as C
    from tests.test_218_evlq_hybrid import _cop_coord

    c = _cop_coord("running", False)
    c.options = {}
    c._last_cop_sample_ts = T0 - 300. if settling else T0 - 30.
    c._last_mode_change_ts = T0 - 100. if settling else 0.
    c.db.async_store_cop_sample = AsyncMock()
    c.db.async_insert_cop_sample = AsyncMock()
    await C._maybe_collect_cop_sample(c, T0)
    c.db.async_store_cop_sample.assert_not_awaited()
    c.db.async_insert_cop_sample.assert_not_awaited()


async def test_legacy_split_meter_sample_without_snapshot_is_not_cop_evidence() -> None:
    c = _coord([900.])
    c.power_sensor, c.buh_power_sensor = "sensor.main", "sensor.backup"
    assert await _collect(c, [T0]) == []


async def test_dhw_meter_gaps_follow_cop_retention(monkeypatch) -> None:
    from custom_components.daikin_cycle_ml.storage import db as database

    db = CycleDB(":memory:")
    await db.async_open()
    await db.async_initialize()
    try:
        monkeypatch.setattr(database.time, "time", lambda: T0)
        old, recent = [T0 - 86400 * days for days in (5, 1)]
        for t in (old, recent):
            assert await db.async_store_cop_sample({"ts": t, "dhw_meter_gap": True}) == "stored"
        await db.async_run_maintenance(cop_retention_days=2, vacuum=False)
        async with db._require().execute("SELECT ts FROM dhw_cop_meter_gaps ORDER BY ts") as cur:
            assert [float(row[0]) for row in await cur.fetchall()] == [recent]
    finally:
        await db.async_close()


@pytest.mark.parametrize("case", ["off_cadence", "no_gap", "reopen", "repeated"])
async def test_live_dhw_shadow_does_not_train_across_meter_gap(tmp_path, case) -> None:
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator as C
    from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1
    from tests.test_218_evlq_hybrid import _cop_coord

    c = _cop_coord("running", False)
    c.entry.entry_id = "entry"
    c.hass = MagicMock()
    c.power_sensor, c.buh_power_sensor = "sensor.main", "sensor.backup"
    c._power_from_buh_meter = lambda: C._power_from_buh_meter(c)
    c._resolve_cop_sample_mode.return_value = "dhw"
    c._last_mode_change_ts = 0.0
    c._cop_power_prev = None
    s = c.data
    s.mode, s.cycle_start_ts = "dhw", T0
    s.source_entity_ids = ("sensor.source",)
    s.power_w, s.electrical_power_source = 900., "power_meter"
    c.db = CycleDB(str(tmp_path / "shadow.db"))
    await c.db.async_initialize()
    try:
        reports = (0, 1000, 0, 1000, 0) if case == "repeated" else (
            0, 0 if case == "no_gap" else 1000, 0
        )
        for i, watts in enumerate(reports):
            if case == "reopen" and i == 2:
                await c.db.async_close()
                c.db = CycleDB(str(tmp_path / "shadow.db"))
                await c.db.async_initialize()
                c._dhw_meter_gap_window = None
                c._cop_power_prev = None
            t = s.cycle_start_ts + i * 150
            s.last_success_ts = t
            s.cop, s.cop_source = (None, "heat_unknown") if watts else (2.75, "computed_power_meter")
            s.electrical_power_w = 900. + watts
            s.attrs[ATTR_BUH_STEP1] = "ON" if watts else "OFF"
            c.hass.states.get.side_effect = lambda eid: State(
                eid, str(watts if eid == c.buh_power_sensor else 900),
                {"unit_of_measurement": "W"},
                last_reported=datetime.fromtimestamp(t, UTC))
            await C._maybe_collect_cop_sample(c, t, s)
        expected = [] if case == "no_gap" else [T0 + 150, T0 + 450] if case == "repeated" else [T0 + 150]
        async with c.db._require().execute("SELECT ts FROM dhw_cop_meter_gaps ORDER BY ts") as cur:
            assert [r[0] for r in await cur.fetchall()] == expected
        async with c.db._require().execute("SELECT power_stability FROM cop_samples ORDER BY ts") as cur:
            assert [r[0] for r in await cur.fetchall()] == (
                ["unknown", "similar_endpoints"] if case == "no_gap" else ["unknown"] * (len(expected) + 1)
            )
        saved = await c.db.async_get_model_state(ml_shadow.KEY)
        assert len(saved["dhw"]["train"]) == int(case == "no_gap")
        assert saved["dhw"]["pending"]["at"] == T0 + 150 * (len(reports) - 1)
    finally:
        await c.db.async_close()


async def test_shadow_meter_gap_query_uses_open_previous_bound_and_only_adjacent_split_samples() -> None:
    from types import SimpleNamespace

    db = CycleDB(":memory:")
    await db.async_initialize()
    try:
        split = SimpleNamespace(db=db, buh_power_sensor="sensor.backup")
        for t in (T0, T0 + 330):
            assert await db.async_store_cop_sample({"ts": t, "dhw_meter_gap": True}) == "stored"
        assert not await ml_shadow._crosses_dhw_meter_gap(SimpleNamespace(db=db), T0, T0 + 330)
        assert not await ml_shadow._crosses_dhw_meter_gap(split, T0, T0 + 299)
        assert not await ml_shadow._crosses_dhw_meter_gap(split, T0, T0 + 361)
        assert not await ml_shadow._crosses_dhw_meter_gap(split, T0, T0 + 300)
        assert await ml_shadow._crosses_dhw_meter_gap(split, T0, T0 + 330)
        split._observed_dhw_meter_gap_ts = T0 + 150
        assert await ml_shadow._crosses_dhw_meter_gap(split, T0, T0 + 300)
    finally:
        await db.async_close()
