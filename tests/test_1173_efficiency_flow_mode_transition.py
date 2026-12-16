"""Heating flow limits must not use a debounced cycle label during cooling."""

import shutil
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_FLOW_SENSOR,
    ATTR_INLET_WATER_R4T,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    ATTR_OPERATION_MODE,
)
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.sensor import _attrs_thermal_power_live
from tests.test_efficiency_native_card import _case, _run, _set
from tests.test_v1125_144_reverse_split import _mk_running


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_heating_flow_limit_does_not_follow_debounced_cycle_into_cooling():
    indoor, outdoor = ATTR_IU_OPERATION_MODE, ATTR_OPERATION_MODE
    rows = {
        "transition": (4, "Cooling", "Cooling", (), "heating", "cooling", "h_observed"),
        "zero": (0, "Cooling", "Cooling", (), "heating", "cooling", "h_no_flow"),
        "dhw": (4, "DHW", "DHW", (), "heating", "dhw", "h_observed"),
        "dhw_zero": (0, "DHW", "DHW", (), "heating", "dhw", "h_no_flow"),
        "heating": (4, "Heating", "Heating", (), "heating", "heating", "h_below_min"),
        "unknown": (4, "Unknown", "Unknown", (), "heating", "unknown", "h_below_min"),
        "established": (4, "Cooling", "Cooling", (), "cooling", "cooling", "h_observed"),
        "borrowed_indoor": (4, "Cooling", "Heating", (indoor,), "heating", "heating", "h_below_min"),
        "borrowed_both": (4, "Cooling", "Cooling", (indoor, outdoor), "heating", "unknown", "h_below_min"),
        "selected_outdoor": (4, "Heating", "Cooling", (indoor,), "heating", "cooling", "h_observed"),
        "selected_indoor": (4, "Cooling", "Heating", (outdoor,), "heating", "cooling", "h_observed"),
    }
    cases, modes = {}, {}
    for name, (flow, iu, ou, missing, cycle, _, _) in rows.items():
        attrs = {
            ATTR_FLOW_SENSOR: flow, ATTR_INV_FREQUENCY_RPS: 24, indoor: iu, outdoor: ou,
            ATTR_LEAVING_WATER_BEFORE_BUH: 31.91, ATTR_INLET_WATER_R4T: 30,
        }
        if name == "transition":
            detector = _mk_running("heating")
            detector.update(attrs, now=1060)
            assert detector.snapshot()["mode"] == "heating"
            assert detector._pending_mode == "cooling"
        snap = DataSnapshot(attrs=attrs, missing_attrs=list(missing), mode=cycle, power_w=500, cop=4)
        wire = _attrs_thermal_power_live(snap, SimpleNamespace())
        modes[name] = wire.get("input_operation_mode")
        case = _case(history={}, config={"target_dt": 5, "min_flow": 11})
        _set(case, "current_cycle", state=cycle)
        cases[name] = _set(case, "thermal_power_live", state="2", **wire)
    out = _run(cases)["cases"]
    for name, (*_, mode, verdict) in rows.items():
        assert out[name]["v"]["hydraulics"][1] == verdict, name
        expected = "w_dt_observed" if mode in {"dhw", "cooling"} else "w_dt_flow_limit"
        assert out[name]["v"]["water"] == ["info", expected], name
        assert modes[name] == mode, name
