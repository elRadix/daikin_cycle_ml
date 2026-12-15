"""Chronological DHW validation with independently defined synthetic outcomes."""
import datetime as dt

import pytest

from tools import replay_dhw_holdout as replay


@pytest.mark.parametrize(("day", "hours"), [(dt.date(2026, 3, 29), 23), (dt.date(2026, 10, 25), 25)])
def test_holdout_has_no_training_overlap_and_preserves_safe_fallback(day, hours):
    result = replay.replay(day)
    assert result["elapsed_hours"] == [hours, 24, 24, 24]
    assert result["scored_days"] == result["demand_available_days"] == 2
    assert result["excluded"] == {"partial": 1, "intervention": 1}
    assert result["quiet_tank_points"] == 24
    assert result["synthetic_quiet_tank_mae_c"] < result["synthetic_quiet_persistence_mae_c"]
    assert result["stale_fallback"] == "tank_stale"
    changed = replay.replay(day, draw_k=6.0)
    # Changing only future truth does not refit the forecast.
    assert changed["synthetic_demand_mae_kwh"] > result["synthetic_demand_mae_kwh"]
    assert changed["synthetic_quiet_tank_mae_c"] == result["synthetic_quiet_tank_mae_c"]


@pytest.mark.parametrize("day", [dt.date(2026, 3, 29), dt.date(2026, 10, 25)])
def test_prior_median_is_frozen_and_uses_same_qualified_target_days(day):
    normal = replay.replay(day)
    larger = replay.replay(day, draw_k=6)
    paired = normal["synthetic_paired_demand"]
    changed = larger["synthetic_paired_demand"]
    for row in (paired, changed):
        assert row["days"] == row["prior_median_available_days"] == 2
    assert paired["prior_median_prediction_kwh"] == changed["prior_median_prediction_kwh"] == .628
    assert paired["prior_median_mae_kwh"] == paired["prior_median_bias_kwh"] == 0
    assert changed["prior_median_mae_kwh"] == .628
    assert changed["prior_median_bias_kwh"] == -.628
    assert paired["learner_bias_kwh"] > 0 > changed["learner_bias_kwh"]


def test_baseline_availability_without_paired_demand_is_not_scored(monkeypatch):
    plan = replay.dhw_comfort.plan
    monkeypatch.setattr(replay.dhw_comfort, "plan", lambda **kwargs: {**plan(**kwargs), "coverage": None})
    result = replay.replay(dt.date(2026, 10, 25))
    paired = result["synthetic_paired_demand"]
    assert paired["days"] == 0
    assert paired["prior_median_available_days"] == 2
    assert paired["prior_median_mae_kwh"] is paired["prior_median_bias_kwh"] is paired["learner_bias_kwh"] is None
    assert result["synthetic_demand_mae_kwh"] is None


def test_public_fixture_does_not_invent_demand_or_temperature_labels():
    assert replay.public_inventory() == {
        "dhw_cycles": 85, "tank_samples": 0, "measured_demand_labels": "not available",
        "measured_tank_holdout": "not scored", "measured_comfort_or_cost": "not scored",
    }
