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
