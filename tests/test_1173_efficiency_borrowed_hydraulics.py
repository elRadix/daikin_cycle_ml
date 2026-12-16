"""#1173: AUTO supplementation must not validate unavailable hydraulic inputs."""

from __future__ import annotations

import shutil
from unittest.mock import AsyncMock

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN

from custom_components.daikin_cycle_ml.const import (
    ATTR_FLOW_SENSOR,
    ATTR_INLET_WATER_R4T,
    ATTR_IU_OPERATION_MODE,
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    ATTR_OPERATION_MODE,
    ATTR_OUTDOOR_AIR_R1T,
    SOURCE_TYPE_AUTO,
    SOURCE_TYPE_INDIVIDUAL,
)
from custom_components.daikin_cycle_ml.engine.espaltherma_v2.slug import make_json_key
from custom_components.daikin_cycle_ml.sensor import _attrs_thermal_power_live
from tests.test_678_sensor_sources import MONOLITHIC, PREFIX, _device_entities
from tests.test_efficiency_native_card import _case, _run, _set
from tests.test_v2_flap_recovery_e2e import _bare

SPLIT = {
    ATTR_LEAVING_WATER_AFTER_BUH: "35",
    ATTR_OUTDOOR_AIR_R1T: "8",
    ATTR_OPERATION_MODE: "Heating",
    ATTR_IU_OPERATION_MODE: "Heating",
}


@pytest.mark.parametrize(("label", "state", "composite", "split", "expected"), [
    ("both", STATE_UNAVAILABLE, {ATTR_FLOW_SENSOR: 0.0, ATTR_INLET_WATER_R4T: 30.0}, {}, ["flow", "return"]),
    ("flow_only", STATE_UNKNOWN, {ATTR_FLOW_SENSOR: 0.0}, {ATTR_INLET_WATER_R4T: "30"}, ["flow"]),
    ("return_only", STATE_UNAVAILABLE, {ATTR_INLET_WATER_R4T: 30.0}, {ATTR_FLOW_SENSOR: "0"}, ["return"]),
    ("supply_preferred", STATE_UNAVAILABLE, {ATTR_LEAVING_WATER_BEFORE_BUH: 32.0},
     {ATTR_FLOW_SENSOR: "15", ATTR_INLET_WATER_R4T: "30"}, ["supply"]),
    ("supply_not_chosen", STATE_UNAVAILABLE, {ATTR_LEAVING_WATER_AFTER_BUH: 37.0},
     {ATTR_LEAVING_WATER_AFTER_BUH: STATE_UNAVAILABLE, ATTR_LEAVING_WATER_BEFORE_BUH: "35",
      ATTR_FLOW_SENSOR: "15", ATTR_INLET_WATER_R4T: "30"}, []),
    ("split_wins", STATE_UNAVAILABLE, {ATTR_FLOW_SENSOR: 0.0, ATTR_INLET_WATER_R4T: 25.0},
     {ATTR_FLOW_SENSOR: "15", ATTR_INLET_WATER_R4T: "30"}, []),
    ("no_supply", STATE_UNAVAILABLE, {ATTR_FLOW_SENSOR: 0.0},
     {ATTR_LEAVING_WATER_AFTER_BUH: STATE_UNAVAILABLE, ATTR_INLET_WATER_R4T: "30"}, ["flow"]),
    ("valid_fallback", "on", {ATTR_FLOW_SENSOR: 0.0, ATTR_INLET_WATER_R4T: 30.0}, {}, []),
])
async def test_auto_marks_only_exact_borrowed_unavailable_hydraulic_inputs(
    hass, monkeypatch, label, state, composite, split, expected,
):
    c = _bare(SOURCE_TYPE_AUTO)
    c.hass = hass
    c.individual_prefix = PREFIX
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.async_check_repairs", AsyncMock())
    sensors = {
        PREFIX + make_json_key(key): value
        for key, value in {
            **SPLIT, ATTR_FLOW_SENSOR: STATE_UNAVAILABLE, ATTR_INLET_WATER_R4T: STATE_UNAVAILABLE, **split,
        }.items()
    }
    _device_entities(hass, "one_unit", (MONOLITHIC, *sensors))
    hass.states.async_set(MONOLITHIC, state, composite)
    for entity_id, value in sensors.items():
        hass.states.async_set(entity_id, value)
    snap = await c._async_update_data()

    assert c._source_resolution["chosen"] == SOURCE_TYPE_INDIVIDUAL, label
    assert snap.hydraulics_source_unavailable is False and MONOLITHIC not in snap.source_entity_ids, label
    attrs = _attrs_thermal_power_live(snap, c)
    assert attrs["input_flow_lmin"] == float(split.get(ATTR_FLOW_SENSOR, composite.get(ATTR_FLOW_SENSOR, 0))), label

    if label == "supply_preferred":
        assert attrs["input_dt_k"] == 2.0
    if label == "supply_not_chosen":
        assert attrs["input_dt_k"] == 5.0

    if shutil.which("node"):
        case = _case(history={}, config={"target_dt": 5, "min_flow": 11})
        case = _set(case, "thermal_power_live", state="2", **attrs)
        v = _run({label: case})["cases"][label]["v"]
        if "flow" in expected:
            assert v["hydraulics"] == ["info", "h_no_sensor"], label
        if label == "flow_only":
            assert v["water"] == ["info", "w_dt_in_band"]
        if "return" in expected:
            assert v["water"] == ["info", "w_no_dt"], label
        if "supply" in expected:
            assert v["water"] == ["info", "w_no_data"], label
        if label in ("return_only", "valid_fallback"):
            assert v["hydraulics"] == ["bad", "h_no_flow"], label
    assert attrs["unavailable_hydraulic_inputs"] == expected, label


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_borrowed_flow_can_never_prove_the_minimum_flow_estimate():
    value = _case(history={}, config={"target_dt": 5, "min_flow": 11})
    _set(value, "thermal_power_live", state="2", input_flow_lmin=15, input_dt_k=1.91,
         unavailable_hydraulic_inputs=["flow"])
    v = _run({"borrowed_flow": value})["cases"]["borrowed_flow"]["v"]
    assert v["water"] == ["info", "w_dt_low"]
    assert v["hydraulics"] == ["info", "h_no_sensor"]
