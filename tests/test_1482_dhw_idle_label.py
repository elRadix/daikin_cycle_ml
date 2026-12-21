"""Indoor idle-label transitions must not look like a hot-water run."""

from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.binary_sensor import _is_dhw_active
from custom_components.daikin_cycle_ml.const import (
    ATTR_3WAY_VALVE,
    ATTR_DEFROST_OPERATION,
    ATTR_FLOW_SENSOR,
    ATTR_INLET_WATER_R4T,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE,
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_WATER_PUMP_OPERATION,
)
from custom_components.daikin_cycle_ml.engine import building_day
from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector, classify_mode


def frame(mode, valve, flow, rpm, *, pump="ON", defrost=False):
    return {
        ATTR_IU_OPERATION_MODE: mode,
        ATTR_3WAY_VALVE: valve,
        ATTR_FLOW_SENSOR: flow,
        ATTR_INV_FREQUENCY_RPS: rpm,
        ATTR_WATER_PUMP_OPERATION: pump,
        ATTR_DEFROST_OPERATION: defrost,
        ATTR_LEAVING_WATER_AFTER_BUH: 30,
        ATTR_INLET_WATER_R4T: 25,
    }


@pytest.mark.parametrize("later_pump", ["ON", "OFF"])
def test_heating_stop_dhw_idle_label_does_not_create_hot_water(later_pump):
    detector = CycleDetector({})
    records = []
    active = []
    # About one minute between samples, as in the v1 reporter's capture.
    for now, attrs in enumerate([
        frame("Heating", "OFF", 10.4, 23),
        frame("DHW", "OFF", 0, 23),
        frame("DHW", "OFF", 0, 15, pump=later_pump),
        frame("DHW", "OFF", 0, 0, pump="OFF"),
    ], 1):
        if record := detector.update(attrs, 61.0 * now):
            records.append(record)
        snap = SimpleNamespace(attrs=attrs, state=detector.state, mode=detector.snapshot()["mode"])
        active.append(_is_dhw_active(snap, None))

    assert len(records) == 1
    assert records[0]["mode"] == "heating"
    assert records[0]["duration_s"] > 120
    assert not any(active)


def test_confirmed_tank_run_still_splits_and_reports_dhw():
    detector = CycleDetector({})
    heat = frame("Heating", "OFF", 10.4, 23)
    tank = frame("Heating + DHW", "ON", 26, 23)
    assert detector.update(heat, 100) is None
    assert detector.update(tank, 130) is None
    split = detector.update(tank, 160)
    assert split["mode"] == "heating" and split["ended_by"] == "split"
    assert detector.snapshot()["mode"] == "dhw"
    assert _is_dhw_active(SimpleNamespace(attrs=tank, state="running"), None)
    assert building_day.space_heat_kw(tank) is None


@pytest.mark.parametrize(("valve", "flow", "mode", "expected"), [
    ("OFF", 0.0, "DHW", "unknown"),
    (False, 0.1, " dhw ", "unknown"),
    ("OFF", "0.0", "DHW", "dhw"),
    (None, 0, "DHW", "dhw"),
    ("unknown", 0, "DHW", "dhw"),
    ("OFF", None, "DHW", "dhw"),
    ("OFF", False, "DHW", "dhw"),
    ("OFF", -0.01, "DHW", "dhw"),
    ("OFF", float("nan"), "DHW", "dhw"),
    ("OFF", 0.2, "DHW", "dhw"),
    ("ON", 0, "DHW", "dhw"),
    ("OFF", 0, "Heating + DHW", "dhw"),
])
def test_idle_label_is_only_ignored_with_explicit_hydraulic_evidence(valve, flow, mode, expected):
    attrs = frame(mode, valve, flow, 15)
    assert classify_mode(attrs) == expected
    assert _is_dhw_active(SimpleNamespace(attrs=attrs, state="running"), None) is (expected == "dhw")


def test_building_day_counts_known_idle_label_as_no_space_heat():
    attrs = frame("DHW", "OFF", 0.1, 15)
    acc = building_day.new_acc()
    building_day.tick(acc, attrs, dt_s=60, indoor=None, indoor_src=None, sun_elevation=None)
    assert acc["heat_sh_s"] == acc["heat_off_s"] == 60
    assert acc["heat_sh_kwh"] == 0
    assert not building_day.heat_known_off(frame("DHW", "OFF", 0.1, 15, defrost=True))


def test_defrost_remains_part_of_heating_and_has_signed_heat():
    detector = CycleDetector({})
    heat = frame("Heating", "OFF", 10.4, 23)
    df = frame("DHW", "OFF", 10, 0, defrost=True)
    df[ATTR_LEAVING_WATER_AFTER_BUH] = 23
    assert detector.update(heat, 100) is None
    assert detector.update(df, 160) is None
    assert detector.update(heat, 220) is None
    assert detector.snapshot()["mode"] == "heating"
    assert building_day.space_heat_kw(df) < 0
