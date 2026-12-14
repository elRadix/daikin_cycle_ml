"""Chronological, paired shadow comparison (#831)."""
import pytest
from custom_components.daikin_cycle_ml.engine import cop_context as c
from tools import replay_cop_context as replay


def test_context_fit_only_predicts_supported_operating_range():
    rows = [((float(i % 9), 34.0+i%5, 1.0+i%4/4), 2.5+i%9/5) for i in range(100)]
    assert c.fit(rows[:10]) is None
    assert c.fit([((5, 35, 1), 3.0)]*40) is None
    model = c.fit(rows)
    assert model is not None
    assert model.predict((3.5,35,1.5)) < model.predict((4.5,35,1.5))
    assert model.predict((20,35,1.5)) is None
    assert model.predict((7,90,1)) is None
    assert model.predict(None) is None
    assert c.interval_radius([0.3]*11) is None
    assert c.interval_radius([-0.5]*12) == 0.5


def test_pairs_do_not_use_current_or_future_weather_and_load():
    rows = replay.synthetic()[:4]
    prior, current = rows[:2]
    first = replay.pairs(rows)[0]
    assert first[1] == prior.x and first[3] == current.cop
    changed = replay.Hour(current.ts, current.mode, (15,70,10), current.cop, current.count)
    assert replay.pairs([prior, changed])[0] == first
    assert replay.pairs([prior, rows[3]])[0][1:3] == (None,None)
    sparse = replay.Hour(prior.ts, prior.mode, None, prior.cop, prior.count, 9.0)
    assert replay.pairs([sparse, current])[0][1:3] == (None,9.0)


def test_paired_recorded_metrics_do_not_count_fallback_as_candidate():
    rows, counts = replay.recorded()
    result = replay.evaluate(rows)
    h = result["heating"]
    assert counts["raw_samples"] == 13237
    assert 0 < h["paired_count"] <= h["available"]["planner_hourly"] <= h["holdout"]
    assert h["available"]["candidate"] < h["available"]["candidate_with_planner_fallback"]
    assert h["interval_count"] > 0 and 0 <= h["interval_coverage"] <= 1
    assert result["dhw"]["paired_planner_hourly"] is None
    assert result["cooling"]["paired_candidate"] is None


def test_invalid_training_label_and_weather_decision_rule():
    assert not c.valid((0, 35, 1), 9)
    assert c.valid((0, 35, 1))
    assert c.fit_weather([(5, 3)] * 30 + [(100, 4), (5, 99)]) is None
    assert c.fit_weather([(5, 3)]) is None
    model = c.fit_weather([(0, 2)] * 12 + [(10, 4)] * 12 + [(12, 8)] * 12)
    assert model is not None
    assert model.predict(None) is None
    assert model.predict(-0.1) is None
    assert model.predict(13) is None
    assert model.predict(5) is None
    assert model.predict(0) == 2
    assert model.predict(11) == pytest.approx(6)


def test_second_candidate_is_paired_and_no_holdout_changes_calibration():
    rows = replay.synthetic()
    result = replay.evaluate_weather(rows)["heating"]
    assert result["paired_count"] == result["holdout"]
    assert result["interval_count"] == result["holdout"]
    assert result["paired_weather"] is not None and result["paired_planner_hourly"] is not None
    last = rows[-1]
    changed = replay.Hour(last.ts, last.mode, last.x, 8.0, last.count)
    updated = replay.evaluate_weather(rows[:-1] + [changed])["heating"]
    assert updated["interval_count"] == result["interval_count"]
    assert updated["nominal_90pct_radius"] == result["nominal_90pct_radius"]
    assert updated["paired_weather"]["mae"] > result["paired_weather"]["mae"]
