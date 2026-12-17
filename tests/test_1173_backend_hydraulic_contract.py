"""Verify the scoring, advice and notification boundaries for issue #1173."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_FLOW_SENSOR,
    ATTR_INLET_WATER_R4T,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    OP_MODE_HEATING,
)
from custom_components.daikin_cycle_ml.engine.action_engine import generate_advice
from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector
from custom_components.daikin_cycle_ml.engine.notification_engine import evaluate_alerts
from custom_components.daikin_cycle_ml.engine.quality_scorer import score_breakdown
from custom_components.daikin_cycle_ml.ml.features import FEATURE_NAMES


@pytest.mark.parametrize(("feature", "code"), [
    ("dT_max", "anomaly_dt"),
    ("dT_avg", "anomaly_dt_avg"),
])
def test_delta_t_action_codes_are_not_alert_types(feature: str, code: str) -> None:
    anomaly = SimpleNamespace(
        is_anomaly=True,
        severity="warning",
        top_dim=FEATURE_NAMES.index(feature),
        max_abs_z=5.0,
    )
    actions = generate_advice(anomaly, {"mode": "heating", "dT_max": 1.91})
    assert {action.code for action in actions} == {code}
    assert "similar load" in actions[0].description
    assert "Critical" not in actions[0].title

    now = 100_000.0
    options = {"action_advice_enabled": False, "alert_agg_ml_anomaly_min": 60}
    action_states = {"low_dt": True, code: True}
    assert evaluate_alerts(action_states, options, now, {}) == []
    states = {**action_states, "ml_anomaly": True}
    alerts = evaluate_alerts(states, options, now, {})
    assert [(alert.alert_type, alert.severity) for alert in alerts] == [
        ("ml_anomaly", "info"),
    ]
    last_sent = {"ml_anomaly": now}
    assert evaluate_alerts(states, options, now + 3599, last_sent) == []
    assert [
        alert.alert_type
        for alert in evaluate_alerts(states, options, now + 3600, last_sent)
    ] == ["ml_anomaly"]


def test_cycle_thermal_aggregates_do_not_prove_heat_delivery_direction() -> None:
    for difference_k in (1.91, -1.91):
        detector = CycleDetector()
        attrs = {
            ATTR_IU_OPERATION_MODE: OP_MODE_HEATING,
            ATTR_INV_FREQUENCY_RPS: 30,
            ATTR_FLOW_SENSOR: 15,
            ATTR_INLET_WATER_R4T: 30.0,
            ATTR_LEAVING_WATER_BEFORE_BUH: 30.0 + difference_k,
        }
        for tick in range(1000, 8200, 30):
            assert detector.update(attrs, now=float(tick)) is None
        record = detector.update({ATTR_INV_FREQUENCY_RPS: 0}, now=8200.0)
        assert record is not None
        assert record["mode"] == "heating"
        assert record["dT_max"] == pytest.approx(1.91)
        assert record["dT_avg"] == pytest.approx(1.91)
        assert record["thermal_kw_avg"] == pytest.approx(1.99595)
        assert score_breakdown(record)["low_dt"] == 0
        assert score_breakdown(dict(record, quality_version=2))["low_dt"] == 12.4


def test_lower_heating_delta_still_learns_without_starting_or_extending_alerts():
    from custom_components.daikin_cycle_ml.engine.anomaly_engine import evaluate_behaviour
    from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline

    baseline = BehaviourBaseline()
    usual = {"dT_avg": 5.0, "cop_avg": 4.0, "rps_avg": 20.0}
    for mode in ("heating", "dhw"):
        for _ in range(60):
            baseline.update(mode, usual, 6)
    small = {**usual, "dT_avg": 1.91}
    assert baseline.score("heating", small, 6).top == "dT_avg"
    for _ in range(3):
        result = evaluate_behaviour(baseline, "heating", small, 6)
        assert not result.is_anomaly
        assert "dT_avg" not in result.details["z"]
        assert not evaluate_alerts({"ml_anomaly": result.is_anomaly}, {}, 100_000, {})
    assert baseline.sample_count("heating") == 63
    assert evaluate_behaviour(baseline, "dhw", small, 6, learn=False).is_anomaly
    # A lower ΔT must never supply the first hit for another feature.
    weak = {**small, "cop_avg": 3.3}
    assert not evaluate_behaviour(baseline, "heating", weak, 6, learn=False).is_anomaly
    second = evaluate_behaviour(baseline, "heating", weak, 6, learn=False)
    assert second.is_anomaly and second.details["top_dim_name"] == "cop_avg"
    assert {a.code for a in generate_advice(second, small)} == {"anomaly_cop"}
    assert not evaluate_behaviour(baseline, "heating", small, 6, learn=False).is_anomaly
    assert not evaluate_behaviour(baseline, "heating", weak, 6, learn=False).is_anomaly
    high = evaluate_behaviour(baseline, "heating", {**usual, "dT_avg": 10.0}, 6, learn=False)
    assert high.is_anomaly and high.details["top_dim_name"] == "dT_avg"
    assert {a.code for a in generate_advice(high, usual)} == {"anomaly_dt_avg"}
    states = {"ml_anomaly": True, "anomaly_dt_avg": True, "low_dt": True}
    assert [a.alert_type for a in evaluate_alerts(states, {}, 100_000, {})] == ["ml_anomaly"]


def test_lower_gap_as_only_ready_dimension_is_observational():
    from custom_components.daikin_cycle_ml.engine.anomaly_engine import evaluate_behaviour
    from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline

    baseline = BehaviourBaseline()
    for _ in range(40):
        baseline.update("heating", {"dT_avg": 5.0})
    result = evaluate_behaviour(baseline, "heating", {"dT_avg": 1.91})
    assert result.details["reason"] == "lower_heating_dt"
    assert not result.is_anomaly
