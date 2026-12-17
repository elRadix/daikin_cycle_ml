"""Reported BUH steps cannot override a configured zero power estimate (#674)."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_BUH_STEP1, ATTR_BUH_STEP2, ATTR_FLOW_SENSOR, ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_LEAVING_WATER_BEFORE_BUH,
)
from custom_components.daikin_cycle_ml.sensor import _buh_energy_kwh_est
from tests.test_605_hunt import _buh_coord


@pytest.mark.parametrize(("one", "two", "kw"), [(0, 0, 0), (0, 6, 6), (3, 0, 3), (None, None, 6)])
def test_configured_zero_survives_both_estimates(one, two, kw):
    c = _buh_coord(buh_step1_kw=one, buh_step2_kw=two)
    c.entry = SimpleNamespace(data={})
    signals = {
        ATTR_BUH_STEP1: "ON", ATTR_BUH_STEP2: "ON", ATTR_FLOW_SENSOR: 0,
        ATTR_LEAVING_WATER_BEFORE_BUH: 35, ATTR_LEAVING_WATER_AFTER_BUH: 35,
    }
    assert c._buh_power_w(signals) == kw * 1000
    assert _buh_energy_kwh_est(c, 3600, 3600) == kw
    c._tick_energy(signals, 1030, mode="heating", power_w=None, cop=None)
    assert c.energy_snapshot["heating"]["el"] == pytest.approx(kw * 30 / 3600)
    # This is an estimate setting, not proof of absent hardware.
    c.buh_power_sensor = "sensor.heater"
    c.hass.states.get.return_value = MagicMock(state="2870", attributes={"unit_of_measurement": "W"})
    assert c._buh_power_w(signals) == 2870
