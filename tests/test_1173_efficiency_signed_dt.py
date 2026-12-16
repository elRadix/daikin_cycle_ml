"""#1173: use explicit reverse ΔT as a veto without changing legacy scores."""

from __future__ import annotations

import shutil
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_FLOW_SENSOR,
    ATTR_INLET_WATER_R4T,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_LEAVING_WATER_AFTER_BUH,
)
from custom_components.daikin_cycle_ml.sensor import _attrs_thermal_power_live
from tests.test_efficiency_native_card import _case, _run, _set


@pytest.mark.parametrize(("before_buh", "signed"), [(31.91, 1.91), (28.09, -1.91), (29.8, None)])
def test_thermal_power_attributes_export_the_same_toleranced_delta_with_sign(before_buh, signed):
    snap = SimpleNamespace(
        attrs={
            "Leaving water temp. before BUH (R1T)": before_buh,
            ATTR_LEAVING_WATER_AFTER_BUH: 35.0,  # not the compressor-side R1T
            ATTR_INLET_WATER_R4T: 30.0,
            ATTR_INV_FREQUENCY_RPS: 20.0,
            ATTR_FLOW_SENSOR: 15.0,
        },
        power_w=500.0,
        cop=4.0,
        mode="heating",
    )
    attrs = _attrs_thermal_power_live(snap, SimpleNamespace())
    assert attrs["input_dt_signed_k"] == signed
    assert attrs["input_dt_k"] == (abs(signed) if signed is not None else None)
    assert attrs["input_flow_lmin"] == 15.0


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_reverse_delta_vetoes_heating_assessment_but_not_sensor_flow_warning():
    def case(signed: float | None, flow: float = 15.0) -> dict:
        value = _case(history={}, config={"target_dt": 5, "min_flow": 11})
        attrs = {"input_dt_signed_k": signed} if signed is not None else {}
        return _set(value, "thermal_power_live", state="2", input_flow_lmin=flow, input_dt_k=1.91, **attrs)

    out = _run({
        "positive": case(1.91),
        "reverse": case(-1.91),
        "legacy_sign_unknown": case(None),
        "reverse_with_low_flow": case(-1.91, flow=10),
    })["cases"]
    assert out["positive"]["v"]["water"] == ["info", "w_dt_flow_limit"]
    assert out["legacy_sign_unknown"]["v"]["water"] == ["info", "w_dt_flow_limit"]
    assert out["reverse"]["v"]["water"] == ["info", "w_dt_observed"]
    assert out["reverse"]["v"]["hydraulics"] == ["info", "h_observed"]
    assert out["reverse_with_low_flow"]["v"]["hydraulics"] == ["bad", "h_below_min"]
