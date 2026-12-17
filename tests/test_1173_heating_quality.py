"""#1173: heating observations must not change the meaning of older reports."""
from __future__ import annotations

import time

from custom_components.daikin_cycle_ml.coordinator import score_and_count
from custom_components.daikin_cycle_ml.engine import period_reports as periods
from custom_components.daikin_cycle_ml.engine import report_compare
from custom_components.daikin_cycle_ml.engine.action_engine import generate_advice
from custom_components.daikin_cycle_ml.engine.anomaly_engine import evaluate_behaviour
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline
from custom_components.daikin_cycle_ml.engine.quality_scorer import rescore_history, score_breakdown, score_cycle
from custom_components.daikin_cycle_ml.storage import report_query, reports
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from custom_components.daikin_cycle_ml.storage.store import CycleStore


def test_no_hydraulic_diagnosis_from_one_heating_aggregate():
    rec = {"mode": "heating", "duration_s": 7200, "dT_max": 1.91}
    assert score_cycle(rec) == 100
    assert not generate_advice(None, rec)
    assert score_breakdown(dict(rec, duration_s=600))["short_run"] > 0
    assert score_breakdown(dict(rec, buh_used=True, buh_s=720))["buh"] == 10
    assert score_breakdown(dict(rec, mode="dhw"))["low_dt"] == 12.4
    assert score_breakdown(dict(rec, quality_version=2))["low_dt"] == 12.4
    assert not generate_advice(None, dict(rec, mode="dhw"))
    assert not generate_advice(None, {"dT_max": True})


def test_steady_heating_replay_preserves_persistent_anomaly():
    baseline = BehaviourBaseline()
    steady = {"duration_s": 7200, "rps_avg": 30, "dT_avg": 1.91,
              "cop_avg": 4.0, "lwt_avg": 32, "thermal_kw_avg": 2.0}
    for _ in range(60):
        baseline.update("heating", steady, 5.0)
    normal = evaluate_behaviour(baseline, "heating", steady, 5.0)
    assert normal.severity == "normal" and not normal.is_anomaly
    rec = dict(steady, mode="heating", dT_max=1.91)
    assert not generate_advice(normal, rec)
    assert score_cycle(rec) == 100
    # Change just the temperature gap at the same mode, load and outdoor band.
    unusual = dict(steady, dT_avg=3.95)
    first, second = [evaluate_behaviour(baseline, "heating", unusual, 5.0)
                     for _ in range(2)]
    assert not first.is_anomaly and second.is_anomaly
    assert [a.code for a in generate_advice(second, dict(rec, dT_max=3.95))] == ["anomaly_dt_avg"]


async def test_mixed_quality_rollup_and_history_across_upgrade(tmp_path):
    day = "2026-01-15"
    start = time.mktime(time.strptime(day, "%Y-%m-%d")) + 3600
    path = tmp_path / "quality.db"
    db = CycleDB(str(path))
    await db.async_initialize()
    try:
        # Keep a scored cycle in the actual old schema through initialization.
        conn = db._require()
        for table in ("cycles", "daily_summary"):
            await conn.execute(f"ALTER TABLE {table} DROP COLUMN quality_version")
        await conn.execute(
            "INSERT INTO cycles (start_ts,end_ts,duration_s,mode,dT_max,quality_score) "
            "VALUES (?, ?, 3600, 'heating', 1.91, 88)", (start, start + 3600),
        )
        await conn.commit()
        await db.async_close()
        db = CycleDB(str(path))
        await db.async_initialize()
        rec = {"start_ts": start + 7200, "end_ts": start + 10800,
               "duration_s": 3600, "mode": "heating", "dT_max": 1.91}
        score_and_count(rec, {}, CycleStore(maxlen=10), rec["end_ts"])
        await db.async_insert_cycle(rec)
        rows = await db.async_fetch_recent_cycles_for_hydration()
        assert [(r["quality_version"], r["quality_score"]) for r in rows] == [(2, 88), (3, 100)]
        await db.async_rescore_all_cycles(lambda records, events: rescore_history(records, {}, events))
        rows = await db.async_fetch_recent_cycles_for_hydration()
        assert [(r["quality_version"], r["quality_score"]) for r in rows] == [(2, 88), (3, 100)]
        await db.async_rollup_day(day)
        conn = db._require()
        source = (await reports.fetch_sources(conn, day, day, sample_interval_s=30))[day]
        heat = periods.build_mode_row(source["modes"]["heating"], sample_interval_s=30)
        assert heat["quality_version"] == 0
        assert heat["quality_mean"] == 94
        all_modes = periods.build_all_row(day, {"heating": heat}, source, {}, 86400)
        mixed = periods.aggregate([{"data": all_modes}], n_days_in_period=1)
        assert mixed["quality_version"] == 0
        previous = {"quality_mean": 88, "coverage_days": 1, "cop": 3.5}
        current = dict(previous, quality_version=3, quality_mean=100)
        for a, b in ((previous, current), (current, previous), (mixed, mixed)):
            result = report_compare.compare(a, b, "nl18")
            assert result["metrics"]["quality_mean"]["delta"] is None
            assert "quality_mean" not in result["verdicts"]
        assert report_compare.compare(current, current, "nl18")["verdicts"]["quality_mean"] == "good"
        for month, data in enumerate([previous, previous, current, current, current], 1):
            key = f"2026-{month:02d}"
            await reports.upsert_period(conn, "month", key, "heating", key + "-01", key + "-28", data, True)
        report = await report_query.get_report(conn, period_type="month", mode="heating")
        assert report["trend"]["quality_mean"] is None
        assert [p["quality_mean"] for p in report["history"]] == [None, None, 100, 100, 100]
        old = await report_query.get_report(conn, period_type="month", mode="heating", key="2026-02")
        assert old["data"]["quality_mean"] == 88
        assert report["trend"]["cop"]["direction"] == "flat"
        same = await report_query.get_report(conn, period_type="month", mode="heating", history=3)
        assert same["trend"]["quality_mean"]["direction"] == "flat"
    finally:
        await db.async_close()
