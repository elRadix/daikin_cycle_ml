"""Tests for engine.cycle_detector."""

from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_3WAY_VALVE,
    ATTR_BUH_STEP1,
    ATTR_DEFROST_OPERATION,
    ATTR_INLET_WATER_R4T,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE,
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_OPERATION_MODE,
    ATTR_OUTDOOR_AIR_R1T,
    OP_MODE_COOLING,
    OP_MODE_DHW,
    OP_MODE_FAN_ONLY,
    OP_MODE_HEATING,
    STATE_IDLE,
    STATE_RUNNING,
)
from custom_components.daikin_cycle_ml.engine.cycle_detector import (
    CycleDetector,
    classify_mode,
    detect_compressor_on,
)


def _on(rps=30.0, mode=OP_MODE_HEATING, leaving=35.0, inlet=30.0, outdoor=10.0):
    return {
        ATTR_INV_FREQUENCY_RPS: rps,
        ATTR_IU_OPERATION_MODE: mode,
        ATTR_LEAVING_WATER_AFTER_BUH: leaving,
        ATTR_INLET_WATER_R4T: inlet,
        ATTR_OUTDOOR_AIR_R1T: outdoor,
    }


def test_detect_compressor_on_rps_above_threshold():
    assert detect_compressor_on({ATTR_INV_FREQUENCY_RPS: 30}) is True


def test_detect_compressor_on_rps_below_threshold_no_power():
    assert detect_compressor_on({ATTR_INV_FREQUENCY_RPS: 0}) is False


def test_detect_compressor_on_power_fallback():
    assert detect_compressor_on({ATTR_INV_FREQUENCY_RPS: 0}, power_w=500.0) is True
    assert detect_compressor_on({ATTR_INV_FREQUENCY_RPS: 0}, power_w=50.0) is False


def test_detect_compressor_on_custom_thresholds():
    opts = {"compressor_rps_threshold": 10, "fallback_power_threshold_w": 1000}
    assert detect_compressor_on({ATTR_INV_FREQUENCY_RPS: 8}, opts) is False
    assert detect_compressor_on({ATTR_INV_FREQUENCY_RPS: 15}, opts) is True


def test_detect_compressor_on_flow_cop_fallback():
    """v1.19.7 #261: RPS invalid + flow+COP indicates compressor running."""
    from custom_components.daikin_cycle_ml.const import ATTR_COP, ATTR_FLOW_SENSOR
    attrs = {
        ATTR_INV_FREQUENCY_RPS: "Invalid",
        ATTR_FLOW_SENSOR: 16.5,
        ATTR_COP: 5.2,
    }
    assert detect_compressor_on(attrs) is True


def test_detect_compressor_on_flow_cop_low_cop_silent():
    """Low COP (defrost recovery) + flow is not proof of active heating."""
    from custom_components.daikin_cycle_ml.const import ATTR_COP, ATTR_FLOW_SENSOR
    attrs = {
        ATTR_INV_FREQUENCY_RPS: "Invalid",
        ATTR_FLOW_SENSOR: 16.5,
        ATTR_COP: 0.8,
    }
    assert detect_compressor_on(attrs) is False


def test_detect_compressor_on_flow_cop_no_flow_silent():
    """No circulation (pump off, flow<5) -> not running."""
    from custom_components.daikin_cycle_ml.const import ATTR_COP, ATTR_FLOW_SENSOR
    attrs = {
        ATTR_INV_FREQUENCY_RPS: "Invalid",
        ATTR_FLOW_SENSOR: 2.0,
        ATTR_COP: 5.2,
    }
    assert detect_compressor_on(attrs) is False


def test_detect_compressor_on_flow_cop_no_cop_silent():
    """Flow alone (pump sampling) is not proof of heat production."""
    from custom_components.daikin_cycle_ml.const import ATTR_FLOW_SENSOR
    attrs = {
        ATTR_INV_FREQUENCY_RPS: "Invalid",
        ATTR_FLOW_SENSOR: 16.5,
    }
    assert detect_compressor_on(attrs) is False


def test_detect_compressor_on_rps_wins_over_flow_cop():
    """Preservation: RPS path still works even with low flow/COP."""
    from custom_components.daikin_cycle_ml.const import ATTR_COP, ATTR_FLOW_SENSOR
    attrs = {
        ATTR_INV_FREQUENCY_RPS: 30.0,
        ATTR_FLOW_SENSOR: 0.0,
        ATTR_COP: 0.5,
    }
    assert detect_compressor_on(attrs) is True


def test_classify_mode_iu_primary():
    assert classify_mode({ATTR_IU_OPERATION_MODE: OP_MODE_HEATING}) == "heating"
    assert classify_mode({ATTR_IU_OPERATION_MODE: OP_MODE_COOLING}) == "cooling"
    assert classify_mode({ATTR_IU_OPERATION_MODE: OP_MODE_DHW}) == "dhw"


def test_classify_mode_iu_beats_operation_mode():
    attrs = {
        ATTR_IU_OPERATION_MODE: OP_MODE_HEATING,
        ATTR_OPERATION_MODE: OP_MODE_FAN_ONLY,
    }
    assert classify_mode(attrs) == "heating"


def test_classify_mode_fallback_to_operation_mode():
    assert classify_mode({ATTR_OPERATION_MODE: OP_MODE_DHW}) == "dhw"


def test_classify_mode_unknown():
    assert classify_mode({}) == "unknown"
    assert classify_mode({ATTR_IU_OPERATION_MODE: OP_MODE_FAN_ONLY}) == "unknown"


def test_detector_starts_idle():
    d = CycleDetector()
    assert d.state == STATE_IDLE
    assert d.update(_on(rps=0), now=100.0) is None
    assert d.state == STATE_IDLE


def test_detector_full_cycle_emits_record():
    d = CycleDetector()
    assert d.update(_on(rps=30, leaving=35, inlet=30), now=100.0) is None
    assert d.state == STATE_RUNNING
    assert d.update(_on(rps=35, leaving=38, inlet=30), now=130.0) is None
    assert d.state == STATE_RUNNING

    record = d.update({ATTR_INV_FREQUENCY_RPS: 0}, now=200.0)
    assert record is not None
    assert d.state == STATE_IDLE
    assert record["start_ts"] == 100.0
    assert record["end_ts"] == 200.0
    assert record["duration_s"] == 100
    assert record["mode"] == "heating"
    assert record["rps_max"] == 35.0
    assert record["rps_avg"] == 32.5
    assert record["dT_max"] == 8.0
    assert record["outdoor_temp"] == 10.0


def test_detector_tracks_buh_and_defrost():
    d = CycleDetector()
    a1 = _on(rps=30)
    d.update(a1, now=0.0)
    a2 = {**a1, ATTR_BUH_STEP1: True, ATTR_DEFROST_OPERATION: True}
    d.update(a2, now=10.0)
    # #596: BUH inside a defrost (and 900 s after it) belongs to the defrost
    d.update({**a1, ATTR_BUH_STEP1: True}, now=20.0)
    assert d._buh_used is False
    d.update({**a1, ATTR_BUH_STEP1: True}, now=20.0 + 900.0 + 1)   # long after: real BUH use
    record = d.update({ATTR_INV_FREQUENCY_RPS: 0}, now=940.0)
    assert record["buh_used"] is True
    assert record["defrost_used"] is True


def test_detector_snapshot_reflects_state():
    d = CycleDetector()
    s0 = d.snapshot()
    assert s0["state"] == STATE_IDLE
    assert s0["start_ts"] is None

    d.update(_on(rps=30), now=100.0)
    s1 = d.snapshot()
    assert s1["state"] == STATE_RUNNING
    assert s1["start_ts"] == 100.0
    assert s1["mode"] == "heating"
    assert s1["rps_samples"] == 1


def test_detector_clock_skew_ignored():
    d = CycleDetector()
    d.update(_on(rps=30), now=100.0)
    assert d.update(_on(rps=30), now=50.0) is None
    assert d.state == STATE_RUNNING



@pytest.mark.parametrize("explicit", [False, True])
def test_new_dhw_debounce_after_source_gap(explicit):
    detector = CycleDetector()
    dhw = {**_on(mode=OP_MODE_DHW), ATTR_3WAY_VALVE: "ON"}
    assert detector.update(_on(), now=1000) is None
    assert detector.update(dhw, now=1020) is None
    if explicit:
        detector.interrupt_interval()
    resumed = 1040 if explicit else 1620
    assert detector.update(dhw, now=resumed) is None
    assert detector.snapshot()["mode"] == "heating"
    record = detector.update(dhw, now=resumed + 30)
    assert record["mode"] == "heating" and record["ended_by"] == "split"
    assert detector.snapshot()["mode"] == "dhw"


@pytest.mark.parametrize(("flag", "seconds"), [(ATTR_BUH_STEP1, "buh_s"), (ATTR_DEFROST_OPERATION, "defrost_s")])
def test_no_auxiliary_time_from_before_cycle_start(flag, seconds):
    detector = CycleDetector()
    detector.update(_on(rps=0), now=1000)
    detector.update({**_on(), flag: True}, now=1060)
    detector.update({**_on(), flag: True}, now=1062)
    record = detector.update(_on(rps=0), now=1065)
    assert record["duration_s"] == 5
    assert record[seconds] == 2


def test_new_mode_segment_does_not_inherit_elapsed_tick():
    detector = CycleDetector()
    dhw = {**_on(mode=OP_MODE_DHW), ATTR_3WAY_VALVE: "ON"}
    detector.update(_on(), now=1000)
    detector.update(dhw, now=1020)
    assert detector.update({**dhw, ATTR_BUH_STEP1: True}, now=1050)["ended_by"] == "split"
    assert detector.update(_on(rps=0), now=1055)["buh_s"] == 0


@pytest.mark.parametrize("mode", [OP_MODE_HEATING, OP_MODE_DHW])
def test_cycle_thermal_average_does_not_count_observed_reverse_defrost_as_heat(mode):
    from custom_components.daikin_cycle_ml.const import ATTR_FLOW_SENSOR

    d = CycleDetector()
    forward = dict(_on(mode=mode, leaving=35.0, inlet=30.0), **{ATTR_FLOW_SENSOR: 20.0})
    for at in (1000.0, 1030.0, 1060.0):
        assert d.update(forward, at) is None
    reverse = dict(forward, **{ATTR_LEAVING_WATER_AFTER_BUH: 25.0, ATTR_DEFROST_OPERATION: True})
    assert d.update(reverse, 1090.0) is None
    assert d.partial_record(1090.0)["thermal_kw_avg"] == pytest.approx((20 / 60) * 4.18 * 5 * .75)
    record = d.update({ATTR_INV_FREQUENCY_RPS: 0}, 1120.0)
    assert record is not None
    assert record["thermal_kw_avg"] == pytest.approx((20 / 60) * 4.18 * 5 * .75)
    assert record["defrost_used"] is True
    assert record["dT_avg"] == 5.0


def test_cycle_thermal_average_still_counts_normal_cooling_output():
    from custom_components.daikin_cycle_ml.const import ATTR_FLOW_SENSOR

    d = CycleDetector()
    forward = dict(_on(mode=OP_MODE_COOLING, leaving=25.0, inlet=30.0), **{ATTR_FLOW_SENSOR: 20.0})
    for at in (1000.0, 1030.0, 1060.0):
        assert d.update(forward, at) is None
    record = d.update({ATTR_INV_FREQUENCY_RPS: 0}, 1090.0)
    assert record is not None
    assert record["thermal_kw_avg"] == pytest.approx((20 / 60) * 4.18 * 5)
