"""The last open cycle is not proof of current circulation demand."""

import shutil
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.daikin_cycle_ml.binary_sensor import BINARY_SENSOR_DEFS
from custom_components.daikin_cycle_ml.const import (
    ATTR_3WAY_VALVE,
    ATTR_BOILER_DHW_DEMAND,
    ATTR_BOILER_OPERATION_DEMAND,
    ATTR_BUH_STEP1,
    ATTR_BUH_STEP2,
    ATTR_DEFROST_OPERATION,
    ATTR_FLOW_SENSOR,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE,
    ATTR_OPERATION_MODE,
    ATTR_OUTDOOR_AIR_R1T,
    ATTR_WATER_PUMP_OPERATION,
    SOURCE_TYPE_AUTO,
    SOURCE_TYPE_INDIVIDUAL,
    SOURCE_TYPE_MONOLITHIC,
    SOURCE_TYPE_P1P2,
)
from custom_components.daikin_cycle_ml.coordinator import (
    DaikinCycleMLCoordinator,
    DataSnapshot,
    _detection_blocked,
)
from custom_components.daikin_cycle_ml.sensor import _attrs_thermal_power_live
from tests.test_efficiency_native_card import _case, _run, _set
from tests.test_v1125_144_reverse_split import _mk_running


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
async def test_frozen_heating_flow_warning_requires_more_than_the_old_cycle_label():
    # The first three cases qualify only because all stop evidence is explicit
    # and belongs to the selected composite source.
    rows = {
        "stop_zero": ({}, "h_observed"),
        "stop_residual": ({"flow": 4}, "h_observed"),
        "auto_composite": ({"source_type": SOURCE_TYPE_AUTO}, "h_observed"),
        "active_compressor": ({"rps": 25}, "h_no_flow"),
        "active_positive_low": ({"rps": 25, "pump": "ON", "flow": 4}, "h_below_min"),
        "pump_only_positive_low": ({"pump": True, "flow": 4}, "h_below_min"),
        "pump_boolean_off": ({"pump": False}, "h_observed"),
        "active_dhw": ({"phase": "DHW", "rps": 25}, "h_no_flow"),
        "active_defrost": ({"defrost": "ON"}, "h_no_flow"),
        "active_buh": ({"buh": "ON"}, "h_no_flow"),
        "active_boiler": ({"boiler": "ON"}, "h_no_flow"),
        "dhw_valve": ({"valve": "ON"}, "h_no_flow"),
        "pump_on": ({"pump": "ON"}, "h_no_flow"),
        "pump_unknown": ({"pump": "unknown"}, "h_no_flow"),
        "pump_numeric_zero": ({"pump": 0.0}, "h_no_flow"),
        "rps_missing": ({"omit": (ATTR_INV_FREQUENCY_RPS,)}, "h_no_flow"),
        "rps_invalid": ({"rps": False}, "h_no_flow"),
        "boiler_roles_missing": ({"omit": (ATTR_BOILER_OPERATION_DEMAND, ATTR_BOILER_DHW_DEMAND)}, "h_no_flow"),
        "buh_roles_missing": ({"omit": (ATTR_BUH_STEP1, ATTR_BUH_STEP2)}, "h_no_flow"),
        "one_boiler_role_missing": ({"omit": (ATTR_BOILER_DHW_DEMAND,)}, "h_no_flow"),
        "foreign_composite": ({"foreign": True}, "h_no_flow"),
        "individual": ({"source_type": SOURCE_TYPE_INDIVIDUAL}, "h_no_flow"),
        "auto_split": ({"source_type": SOURCE_TYPE_AUTO, "foreign": True}, "h_no_flow"),
        "p1p2": ({"source_type": SOURCE_TYPE_P1P2}, "h_no_flow"),
        "source_unavailable": ({"unavailable": True}, "h_no_sensor"),
        "tracked_idle": ({"tracked": True}, "h_idle"),
    }
    cases = {}
    roles = {"compressor_running", "dhw_active", "defrost_active", "buh_active"}
    for name, (opts, _) in rows.items():
        phase = opts.get("phase", "Heating")
        attrs = {
            ATTR_FLOW_SENSOR: float(opts.get("flow", 0)),
            ATTR_INV_FREQUENCY_RPS: opts.get("rps", 0),
            ATTR_OPERATION_MODE: phase,
            ATTR_IU_OPERATION_MODE: phase,
            ATTR_WATER_PUMP_OPERATION: opts.get("pump", "OFF"),
            ATTR_DEFROST_OPERATION: opts.get("defrost", "OFF"),
            ATTR_BUH_STEP1: opts.get("buh", "OFF"),
            ATTR_BUH_STEP2: "OFF",
            ATTR_BOILER_OPERATION_DEMAND: opts.get("boiler", "OFF"),
            ATTR_BOILER_DHW_DEMAND: "OFF",
            ATTR_3WAY_VALVE: opts.get("valve", "OFF"),
        }
        for key in opts.get("omit", ()):
            del attrs[key]
        detector = _mk_running("dhw" if phase == "DHW" else "heating")
        coord = SimpleNamespace(
            detector=detector,
            source_type=opts.get("source_type", SOURCE_TYPE_MONOLITHIC),
            source_entity="sensor.selected",
            _async_dispatch_alerts=AsyncMock(),
            _tick_buh_and_defrost=Mock(),
        )
        source = "sensor.foreign" if opts.get("foreign") else "sensor.selected"
        snap = DataSnapshot(
            attrs=attrs,
            missing_attrs=[ATTR_OUTDOOR_AIR_R1T],
            last_sample_ts=1060,
            source_entity_ids=(source,),
            hydraulics_source_unavailable=bool(opts.get("unavailable")),
        )
        assert _detection_blocked(snap.missing_attrs, attrs)
        if opts.get("tracked"):
            detector.update(attrs, now=1060)
            snap.state = detector.state
            snap.mode = detector.snapshot()["mode"]
        else:
            await DaikinCycleMLCoordinator._frozen_source_snapshot(coord, snap)
            assert snap.state == "running"
            coord._async_dispatch_alerts.assert_awaited_once_with(snap, source_only=True)
        wire = _attrs_thermal_power_live(snap, SimpleNamespace())
        case = _case(history={}, config={"target_dt": 5, "min_flow": 11})
        _set(case, "current_cycle", state=snap.mode if snap.state == "running" else "idle")
        for spec in BINARY_SENSOR_DEFS:
            if spec["key"] in roles:
                _set(case, spec["key"], state="on" if spec["state_fn"](snap, coord) else "off")
        cases[name] = _set(case, "thermal_power_live", state="unknown", **wire)
    actual = _run(cases)["cases"]
    for name, (_, expected) in rows.items():
        assert actual[name]["v"]["hydraulics"][1] == expected, name
