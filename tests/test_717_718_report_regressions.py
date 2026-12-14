"""#717/#718: direction-aware sample checks and season mode reconciliation."""
from __future__ import annotations

import sqlite3

import pytest

from custom_components.daikin_cycle_ml.storage import report_builder as builder
from custom_components.daikin_cycle_ml.storage import report_query as query
from custom_components.daikin_cycle_ml.storage import report_repairs
from custom_components.daikin_cycle_ml.storage import reports as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB

DAY = "2026-07-26"
TODAY = "2026-11-01"


@pytest.fixture
async def db(tmp_path):
    instance = CycleDB(str(tmp_path / "report-regressions.db"))
    await instance.async_open()
    await instance.async_initialize()
    try:
        yield instance
    finally:
        await instance.async_close()


@pytest.mark.parametrize(
    ("mode", "leave", "ret", "stored_heat", "good_samples", "total_samples", "estimate", "mismatch"),
    [
        ("cooling", 18, 20, 6, 12, 12, 2.093, True),
        ("cooling", 18, 20, 2.093, 12, 12, 2.093, False),
        ("heating", 30, 28, 2.093, 12, 12, 2.093, False),
        ("heating", 28, 30, 6, 12, 12, 0.0, False),
        ("cooling", 20, 18, 6, 12, 12, 0.0, False),
        ("cooling", 18, 20, 6, 6, 12, 1.046, False),
        ("cooling", 18, 20, 6, 9, 12, 1.57, True),
        ("cooling", 18, 20, 6, 0, 0, None, False),
    ],
)
async def test_report_crosschecks_mode_direction_with_thermal_coverage(
    db, mode, leave, ret, stored_heat, good_samples, total_samples, estimate, mismatch
):
    start = store.day_start_ts(DAY) + 3600
    await db.async_set_model_state("energy_acc." + DAY, {f"{mode}_el_kwh": 1.0, f"{mode}_th_kwh": stored_heat})
    await db.async_insert_cycle({"start_ts": start, "end_ts": start + 3600, "duration_s": 3600, "mode": mode})
    await db.async_rollup_day(DAY)
    for i in range(total_samples):
        await db.async_insert_cop_sample({
            "ts": start + i * 300, "mode": mode, "cop": 2.093,
            "r1t": leave, "r4t": ret, "lwt": leave, "outdoor": 10.0,
            "flow_lmin": 15.0 if i < good_samples else None, "power_w": 1000.0,
        })
    await builder.build_reports(db, today="2026-07-27")
    report = await query.get_report(db._require(), period_type="day", key=DAY, mode=mode, include_days=True)
    (row,) = report["days"]
    assert row["th_kwh"] == stored_heat and row["el_kwh"] == 1
    assert row["samples"] == total_samples
    assert row["dt_mean"] == (leave - ret if total_samples else None)
    assert row["heat_sample_s"] == (good_samples * 300 if estimate else 0)
    if estimate is None:
        assert row["heat_est_kwh"] is None
    else:
        assert row["heat_est_kwh"] == pytest.approx(estimate, abs=0.001)
    assert ("heat_mismatch" in row["checks"]) is mismatch


async def test_unknown_mode_is_not_credited_as_thermal_energy(db):
    await db.async_insert_cop_sample({
        "ts": store.day_start_ts(DAY) + 3600, "mode": None, "cop": 2.0, "r1t": 30, "r4t": 28, "flow_lmin": 15,
    })
    src = await store.fetch_sources(db._require(), DAY, DAY, sample_interval_s=300)
    sample = src[DAY]["modes"]["unknown"]["samples"]
    assert sample["dt_mean"] == 2
    assert sample["heat_kwh"] in (None, 0)


async def _saved_seasons(db):
    conn = db._require()
    cool = {"el_kwh": 3.0, "th_kwh": 12.0, "runtime_s": 10800}
    heat = {"el_kwh": 5.0, "th_kwh": 18.0, "runtime_s": 18000}
    await store.upsert_days(conn, [("2025-08-20", mode, cool, [], True) for mode in ("all", "cooling")]
                            + [("2025-10-10", mode, heat, [], True) for mode in ("all", "heating")])
    for key, period in (("2025-10-10", "day"), ("2025-W41", "week"), ("2025-10", "month")):
        await store.upsert_period(conn, period, key, "all", "2025-10-10", "2025-10-10", heat, True)
    await conn.commit()
    assert await store.first_source_day(conn) is None
    await builder.build_reports(db, today=TODAY, season_start_month=8)
    return conn


async def test_season_rebuild_reconciles_every_key_mode_and_preserves_its_source(db):
    conn = await _saved_seasons(db)
    before_days = await query.export(conn, table="days")
    before_periods = {p: await store.fetch_periods(conn, p) for p in ("day", "week", "month")}
    before = await query.get_report(conn, period_type="season", key="2025/26", season_start_month=8)
    assert before["by_mode"]["cooling"]["el_kwh"] == 3

    await builder.build_reports(db, today=TODAY, season_start_month=10)
    after = await query.get_report(conn, period_type="season", key="2025/26", season_start_month=10)
    assert after["first_day"] == "2025-10-01" and after["finalised"]
    assert after["data"]["el_kwh"] == 5
    assert after["by_mode"]["heating"]["el_kwh"] == 5 and "cooling" not in after["by_mode"]
    old = await query.get_report(conn, period_type="season", key="2025/26", mode="cooling", season_start_month=10)
    assert not old["found"]
    cool = await query.export(conn, table="periods", period_type="season", mode="cooling")
    assert [(r["period_key"], r["el_kwh"]) for r in cool["rows"]] == [("2024/25", 3)]
    seasons = await store.fetch_periods(conn, "season")
    await builder.build_reports(db, today=TODAY, season_start_month=10)
    assert await store.fetch_periods(conn, "season") == seasons
    # A different one-time migration does not trigger a repeat season rebuild.
    state = await db.async_get_model_state(builder.REPORTS_STATE_KEY)
    state.pop(report_repairs.COOLING_FORECAST_REPAIR_KEY)
    await db.async_set_model_state(builder.REPORTS_STATE_KEY, state)
    assert await builder.build_reports(db, today=TODAY, season_start_month=10) == {"days": 0, "periods": 0}
    assert await store.fetch_periods(conn, "season") == seasons
    assert await query.export(conn, table="days") == before_days
    assert {p: await store.fetch_periods(conn, p) for p in before_periods} == before_periods


async def test_failed_season_prune_rolls_back_rebuilt_modes(db):
    conn = await _saved_seasons(db)
    before = await store.fetch_periods(conn, "season")
    await conn.execute("""
        CREATE TEMP TRIGGER failed_season_prune BEFORE DELETE ON period_reports
        WHEN OLD.period_type = 'season' AND OLD.mode = 'cooling' AND OLD.period_key = '2025/26'
        BEGIN SELECT RAISE(ABORT, 'season mode deletion failed'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="season mode deletion failed"):
        await builder.build_reports(db, today=TODAY, season_start_month=10)
    await conn.commit()  # Even another writer's later commit cannot expose a partial season.
    assert await store.fetch_periods(conn, "season") == before
    await conn.execute("DROP TRIGGER failed_season_prune")
    await builder.build_reports(db, today=TODAY, season_start_month=10)
    exported = await query.export(conn, table="periods", period_type="season", mode="cooling")
    assert [r["period_key"] for r in exported["rows"]] == ["2024/25"]


async def test_upgrade_refreshes_an_already_changed_season_once(db):
    from unittest.mock import AsyncMock

    from freezegun import freeze_time

    from custom_components.daikin_cycle_ml.const import REPORTS_BACKFILL_MARKER
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
    from custom_components.daikin_cycle_ml.engine import day_expect, period_reports

    conn = await _saved_seasons(db)
    # Recreate the old cache's stale mode under an already updated setting.
    await builder.build_reports(db, today=TODAY, season_start_month=10)
    await store.upsert_period(conn, "season", "2025/26", "cooling", "2025-08-01", "2026-07-31",
                              {"el_kwh": 3.0}, True, force=True)
    await db.async_set_model_state(REPORTS_BACKFILL_MARKER, {"completed": True})
    await db.async_set_model_state(builder.REPORTS_STATE_KEY, {
        "day_periods": True, "last_day": TODAY, "expect_v": day_expect.EXPECT_VERSION,
        "checks_v": period_reports.CHECKS_VERSION, "season_start_month": 10,
        report_repairs.COOLING_FORECAST_REPAIR_KEY: True,
    })
    coordinator = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    coordinator.options = {"season_start_month": 10}
    coordinator.db = db
    coordinator.async_refresh_report_summary = AsyncMock()
    with freeze_time(TODAY + " 12:00", tick=True):
        assert await coordinator._maybe_backfill_reports() is False
        rows = await store.fetch_periods(conn, "season", mode="cooling")
        assert [r["period_key"] for r in rows] == ["2024/25"]
        coordinator.async_build_reports = AsyncMock()
        assert await coordinator._maybe_backfill_reports() is False
        coordinator.async_build_reports.assert_not_awaited()


async def test_season_reconciliation_leaves_unverifiable_cache_when_no_days_remain(db):
    conn = db._require()
    await store.upsert_period(conn, "season", "2024/25", "cooling", "2024-08-01", "2025-07-31",
                              {"el_kwh": 3.0}, True)
    await conn.commit()
    before = await store.fetch_periods(conn, "season")
    for _ in range(2):
        assert await builder.build_reports(db, today=TODAY, season_start_month=10) == {"days": 0, "periods": 0}
        assert await store.fetch_periods(conn, "season") == before
