"""Only instantaneous electrical power counts for the backup heater."""
from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pytest
from homeassistant.core import State

from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1
from tests.test_buh_power_sensor import BUH, MAIN, _coord


def _meter(entity, value, unit, device_class):
    attributes = {}
    if unit is not None:
        attributes["unit_of_measurement"] = unit
    if device_class is not None:
        attributes["device_class"] = device_class
    return State(entity, value, attributes, last_reported=datetime.fromtimestamp(1700000000, UTC))


@pytest.mark.parametrize(("value", "unit", "device_class"), [
    ("25000", "Wh", "energy"),
    ("25", "kWh", None),
    ("25", "J", None),
    ("800", "W", "energy"),
    ("1200", "VA", "apparent_power"),
    ("4.5", "A", None),
    ("800", "", None),
    ("unavailable", "W", "power"),
    ("nan", "W", "power"),
    ("inf", "W", "power"),
    ("1e308", "kW", "power"),  # finite source, but conversion overflows
])
def test_invalid_backup_meter_never_replaces_power_or_heater_step_estimate(value, unit, device_class):
    main = _meter(MAIN, "1.2", "kW", "power")
    c = _coord({MAIN: main, BUH: _meter(BUH, value, unit, device_class)})
    c.options = {"buh_step1_kw": 2.4}
    assert c._compute_electrical_power(1700000000, {}) == (1200.0, "power_meter")
    assert c._last_buh_meter_w is None
    assert c._buh_power_w({ATTR_BUH_STEP1: True}) == 2400.0
    assert c._buh_power_w({}) is None


def test_a_backup_meter_below_zero_is_off_unless_the_heater_runs():
    """#1570: an idle meter reads any value below zero; with the heater on it is mounted the wrong way round."""
    c = _coord({MAIN: _meter(MAIN, "1.2", "kW", "power"), BUH: _meter(BUH, "-800", "W", "power")})
    c.options = {"buh_step1_kw": 2.4}
    assert c._compute_electrical_power(1700000000, {}) == (1200.0, "power_meter")
    assert c._last_buh_meter_w == 0.0 and c._buh_power_w({}) == 0.0
    assert c._buh_power_w({ATTR_BUH_STEP1: True}) == 2400.0


@pytest.mark.parametrize(("value", "unit", "device_class", "watts"), [
    ("800", "W", "power", 800.0),
    ("0.8", "kW", "power", 800.0),
    ("800000", "mW", "power", 800.0),
    ("800", None, None, 800.0),
    ("0", "W", "power", 0.0),
])
def test_power_meter_accepts_compatible_units_and_authoritative_zero(value, unit, device_class, watts):
    c = _coord({MAIN: _meter(MAIN, "1.2", "kW", "power"), BUH: _meter(BUH, value, unit, device_class)})
    c.options = {"buh_step1_kw": 2.4}
    assert c._compute_electrical_power(1700000000, {}) == (1200.0 + watts, "power_meter")
    assert c._buh_power_w({ATTR_BUH_STEP1: True}) == watts


def test_legacy_template_with_explicit_null_unit_is_watts():
    states = {BUH: State(BUH, "800", {"unit_of_measurement": None})}
    assert _coord(states)._power_from_buh_meter() == 800.0


def test_main_energy_guard_and_unconfigured_heater_fallback_remain():
    c = _coord({MAIN: _meter(MAIN, "25000", "Wh", "energy")}, buh=None)
    c.options = {"buh_step1_kw": 2.4}
    with patch.object(c, "_power_from_v2_stats", return_value=820.0):
        assert c._compute_electrical_power(1700000000, {}) == (820.0, "espaltherma_v2_stats")
    assert c.power_meter_status == {"used": False, "unit": "Wh", "reason": "energy_sensor"}
    assert c._buh_power_w({ATTR_BUH_STEP1: True}) == 2400.0


def test_energy_counter_does_not_accumulate_as_meter_power():
    states = {BUH: _meter(BUH, "0.8", "kW", "power")}
    c = _coord(states)
    c._buh_meter_report_prev = c._last_runtime_tick_ts = 1700000000
    c._buh_meter_kwh = 0.0
    c._tick_report_acc = Mock()
    c._tick_buh_and_defrost({}, 1700000030)
    expected_kwh = 800.0 * 30 / 3_600_000
    assert c._buh_meter_kwh == pytest.approx(expected_kwh)

    states[BUH] = _meter(BUH, "25000", "Wh", "energy")
    c._tick_buh_and_defrost({}, 1700000060)
    assert c._last_buh_meter_w is None
    assert c._buh_meter_kwh == pytest.approx(expected_kwh)

    states[BUH] = _meter(BUH, "800", "W", "power")
    c._tick_buh_and_defrost({}, 1700000090)
    assert c._buh_meter_kwh == pytest.approx(expected_kwh)  # recovery does not bridge the invalid interval
    c._tick_buh_and_defrost({}, 1700000120)
    assert c._buh_meter_kwh == pytest.approx(2 * expected_kwh)
