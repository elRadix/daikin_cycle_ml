"""A logged whole-day forecast keeps the same actual in the period rollup."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml.engine import day_expect as de


@pytest.mark.parametrize("published", [True, False])
def test_weather_forecast_uses_total_even_when_model_only_compares_heating(published: bool) -> None:
    fit = {"published": published, "ua_w_k": 100.0, "gains_w": 0.0, "solar_w": 0.0}
    cop = {"0": {"cop": 3.0}}
    modes = {
        "all": {"data": {"el_kwh": 18.0, "indoor_mean": 20.0, "outdoor_mean": 0.0}, "checks": []},
        "heating": {"data": {"el_kwh": 16.0, "th_kwh": 48.0}, "checks": []},
        "dhw": {"data": {"el_kwh": 2.0, "th_kwh": 5.0}, "checks": []},
    }
    prev = {"indoor_mean": 20.0, "outdoor_mean": 0.0}
    weather = de.day_metrics("2026-03-11", modes, fit, cop, {}, prev, {"el_kwh": 18.0})
    assert weather["el_basis"] == "heating"          # no current DHW baseline
    assert weather["forecast_source"] == "weather"
    assert weather["forecast_judged_kwh"] == 18.0
    assert weather["forecast_error_pct"] == 0.0
    period = de.aggregate([weather])
    assert period is not None
    assert period["forecast_days"] == 1
    assert period["forecast_wape_pct"] == period["forecast_bias_pct"] == 0.0

    # No logged weather forecast: the persistence forecast is heating-only.
    # It must not be compared to 18 kWh of total usage after the same update.
    persistence = de.day_metrics("2026-03-12", modes, fit, cop, {}, prev)
    assert persistence["forecast_source"] == "persistence"
    if published:
        assert persistence["forecast_judged_kwh"] == 16.0
        assert persistence["forecast_error_pct"] == 0.0
        period = de.aggregate([weather, persistence])
        assert period is not None
        assert period["forecast_days"] == 2
        assert period["forecast_wape_pct"] == period["forecast_bias_pct"] == 0.0
    else:
        assert persistence["forecast_error_pct"] is None
