"""Regression cases for learned Hmax, weather comparison and ML provenance."""
from __future__ import annotations

import sqlite3
from unittest.mock import AsyncMock
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.engine.anomaly_engine import evaluate_behaviour
from custom_components.daikin_cycle_ml.engine.cop_degradation import analyze_degradation
from custom_components.daikin_cycle_ml.engine import model_profile as mp
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline, READY_SAMPLES
from tests.test_473_hmax_learning import _coord, _db, _rows


@pytest.mark.parametrize(("manual", "sheet", "learned", "source", "expected", "accepted"), [
    (55, 64, 100, "manual", 49.5, True),
    (None, 64, 100, "datasheet", 57.6, True),
    (None, None, 100, "learned", 85.0, False),       # #1568: 85 % of a speed three runs reached
])
async def test_hmax_uses_effective_profile_speed(manual, sheet, learned, source, expected, accepted):
    profile = mp.edit({}, "epra12eav3", fields={"rps_max": manual}) if manual is not None else None
    c = _coord(profile=profile, learned={"rps_max": learned})
    model = {"kw": 12, "nom_cop": 4.5, **({"rps_max": sheet} if sheet is not None else {})}
    c._datasheet_merged = {"epra12eav3": model}
    db = SimpleNamespace()
    db.async_hmax_samples = AsyncMock(return_value=_rows(40, -7, 35, 9.4, 60))
    await c._refresh_hmax_learned(db)
    details = c.hmax_learned
    assert details["rps_threshold"] == expected
    assert details["rps_max_source"] == source
    assert bool(details["bands"]) is accepted


async def test_hmax_sql_read_failure_preserves_state_and_can_retry(tmp_path, monkeypatch):
    db = await _db(tmp_path)
    try:
        c = _coord(learned={"rps_max": 64.0})
        previous = {"bands": [{"hmax": 9.4, "t_out": -7, "t_lwc": 35}]}
        c._hmax_learned = previous
        await db.async_set_model_state("hmax_learned", previous)
        execute = db._conn.execute

        def fail_only_samples(sql, params=()):
            if "FROM cop_samples" in sql:
                raise sqlite3.OperationalError("locked")
            return execute(sql, params)

        with monkeypatch.context() as patch:
            patch.setattr(db._conn, "execute", fail_only_samples)
            await c._refresh_hmax_learned(db)
            assert c.hmax_learned == previous
            assert await db.async_get_model_state("hmax_learned") == previous
            assert c._hmax_learned_ts == 0
        # A successful empty read is evidence, not a database failure.
        await c._refresh_hmax_learned(db)
        assert not c.hmax_learned["bands"]
        assert not (await db.async_get_model_state("hmax_learned"))["bands"]
        assert c._hmax_learned_ts > 0
    finally:
        await db.async_close()


def _hours(day, *, hours=6, samples=30, outdoor=0, cop=3, lwt=35):
    return [{"ts_hour": day * 24 + i, "outdoor_mean": outdoor, "cop_mean": cop,
             "lwt_mean": lwt, "n_samples": samples} for i in range(hours)]


def test_unmatched_weather_cannot_manufacture_comparison_readiness():
    recent, previous = _hours(7), _hours(0, cop=4)
    changed = recent + _hours(8, samples=100, outdoor=16) + _hours(9, samples=100, outdoor=16)
    out = analyze_degradation(changed, previous, set())
    assert out["week_pct_raw"] == -25
    assert out["week_pct"] is None and out["severity"] == "none"
    assert out["n_matched_days_recent"] == 1
    assert out["n_matched_samples_recent"] == out["n_matched_samples_prev"] == 180
    assert out["n_samples_recent"] > out["n_matched_samples_recent"]


def test_matched_weather_context_ignores_unrelated_high_water_temp_and_requires_both_windows():
    recent = sum((_hours(d) for d in (7, 8, 9)), [])
    previous = sum((_hours(d, cop=4) for d in (0, 1, 2)), [])
    good = analyze_degradation(recent, previous, set())
    assert good["valid"] and good["severity"] == "critical"
    # Unmatched wet hours must not alter LWT context or hide a real drop.
    hotter = recent + _hours(10, outdoor=16, lwt=60, samples=100)
    out = analyze_degradation(hotter, previous, set())
    assert out["valid"] and out["severity"] == "critical"
    assert out["lwt_shift_c"] == 0
    assert not analyze_degradation(recent, previous[:6], set())["valid"]
    shifted = analyze_degradation([{**r, "lwt_mean": 42} for r in recent], previous, set())
    assert shifted["severity"] == "warning" and shifted["lwt_shift_detected"]


def test_anomaly_top_dimension_keeps_its_own_reference():
    from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BEHAVIOUR_DIMS
    duration = next(k for k in BEHAVIOUR_DIMS if "duration" in k)
    lwt = next(k for k in BEHAVIOUR_DIMS if "lwt" in k)
    model = BehaviourBaseline()
    for _ in range(READY_SAMPLES):
        model.update("heating", {duration: 900}, outdoor=12)
        model.update("heating", {lwt: 30}, outdoor=0)
    values = {duration: 3600, lwt: 30}
    result = evaluate_behaviour(model, "heating", values, outdoor=0, learn=False)
    assert result.details["top_dim_name"] == duration
    assert result.details["group"] == "heating"
    assert result.details["groups_by_dim"] == {duration: "heating", lwt: "heating|0"}
    for _ in range(READY_SAMPLES):
        model.update("heating", {duration: 900}, outdoor=0)
    result = evaluate_behaviour(model, "heating", values, outdoor=0, learn=False)
    assert result.details["group"] == "heating|0"


def test_matched_lwt_does_not_confuse_weather_mix_with_temperature_shift():
    def window(days, *, cold_samples, mild_samples, cop, omit_cold_lwt=False):
        return sum((
            _hours(d, samples=cold_samples, outdoor=0, cop=cop, lwt=None if omit_cold_lwt else 42)
            + [{**r, "ts_hour": r["ts_hour"] + 6}
               for r in _hours(d, samples=mild_samples, outdoor=12, cop=cop, lwt=30)]
            for d in days
        ), [])

    recent = window((7, 8, 9), cold_samples=100, mild_samples=10, cop=3)
    prev = window((0, 1, 2), cold_samples=10, mild_samples=100, cop=4)
    out = analyze_degradation(recent, prev, set())
    assert out["severity"] == "critical"
    assert out["lwt_mean_recent"] == out["lwt_mean_prev"] == 36
    prev = window((0, 1, 2), cold_samples=10, mild_samples=100, cop=4, omit_cold_lwt=True)
    out = analyze_degradation(recent, prev, set())
    assert out["lwt_mean_recent"] == out["lwt_mean_prev"] == 30
    assert out["severity"] == "critical"


def test_unmatched_dirty_hours_do_not_influence_matched_skew():
    recent = sum((_hours(d) for d in (7, 8, 9)), [])
    previous = sum((_hours(d, cop=4) for d in (0, 1, 2)), [])
    unmatched = _hours(10, outdoor=16)
    dirty = {r["ts_hour"] for r in unmatched}
    result = analyze_degradation(recent + unmatched, previous, dirty)
    assert result["severity"] == "critical"
    assert result["exclusion_skew"] == .25
    assert result["matched_exclusion_skew"] == 0
    dirty = {r["ts_hour"] for r in recent[:3]}
    result = analyze_degradation(recent, previous, dirty)
    assert not result["valid"]
    assert result["matched_exclusion_skew"] == pytest.approx(3 / 18)


def test_matching_days_cannot_supply_missing_previous_samples():
    recent = sum((_hours(d) for d in (7, 8, 9)), [])
    previous = sum((_hours(d, cop=4, samples=8) for d in (0, 1, 2)), [])
    assert not analyze_degradation(recent, previous, set())["valid"]
