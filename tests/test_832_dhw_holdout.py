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


def test_public_fixture_does_not_invent_demand_or_temperature_labels():
    assert replay.public_inventory() == {
        "dhw_cycles": 85, "tank_samples": 0, "measured_demand_labels": "not available",
        "measured_tank_holdout": "not scored", "measured_comfort_or_cost": "not scored",
    }
