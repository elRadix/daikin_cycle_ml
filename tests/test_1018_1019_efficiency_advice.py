"""Efficiency Advice respects enabled tabs and compares room readings in Celsius."""
from datetime import datetime

import pytest

from tests.test_efficiency_native_card import _case, _run, _set, _text


def test_advice_shortcut_only_links_to_enabled_curve():
    views = _run({
        key: _case(config={"tabs": tabs})
        for key, tabs in {"hidden": ["live", "advice"], "alone": ["advice"],
                          "visible": ["advice", "curve"], "default": []}.items()
    })["cases"]
    for key in ("hidden", "alone"):
        assert 'data-eff-panel="advice"' in views[key]["html"]["advice"]
        assert 'data-tab="curve"' not in views[key]["html"]["advice"]
    for key in ("visible", "default"):
        assert '<button type="button" class="ctl" data-act="tab" data-tab="curve">' in views[key]["html"]["advice"]


def test_advice_normalizes_thermostat_and_recorder_room_temperatures():
    entity = "climate.living"
    case = _case(config={"room_entity": entity}, hass_config={"unit_system": {"temperature": "°F"}})
    now = datetime.fromisoformat(case["now"]).timestamp()
    case["states"][entity] = {
        "state": "heat", "last_updated": case["now"],
        "attributes": {"current_temperature": 68, "temperature": 70},
    }
    case["history"][entity] = [
        {"s": "heat", "lu": now - 3600 + i * 300, "a": {"current_temperature": 68}} for i in range(12)
    ]
    view = _run({"fahrenheit": case})["cases"]["fahrenheit"]
    assert view["live"]["room"] == 20
    assert view["live"]["roomSp"] == pytest.approx(21.111111)
    assert view["live"]["room1h"] == 20
    rendered = _text(view["html"]["advice"])
    assert "20.0 °C" in rendered and "21.1 °C" in rendered
    assert "68.0 °C" not in rendered and "70.0 °C" not in rendered


def test_advice_preserves_integrated_target_and_ignores_unsupported_sensor_units():
    entity = "sensor.living"
    cases = {}
    for unit, value in (("°F", "68"), ("°C", "20"), ("W", "85")):
        case = _set(_case(config={"room_entity": entity}), "thermal_power_live", room_c=19, room_setpoint_c=21)
        case["states"][entity] = {"state": value, "attributes": {"unit_of_measurement": unit}}
        cases[unit] = case
    out = _run(cases)["cases"]
    assert [out[unit]["live"]["room"] for unit in cases] == [20, 20, 19]
    assert [out[unit]["live"]["roomSp"] for unit in cases] == [21, 21, 21]


@pytest.mark.parametrize("state", ["unknown", "unavailable"])
def test_unavailable_room_thermostat_does_not_override_integrated_temperature(state):
    entity = "climate.living"
    case = _set(_case(config={"room_entity": entity}), "thermal_power_live", room_c=19, room_setpoint_c=21)
    now = datetime.fromisoformat(case["now"]).timestamp()
    case["states"][entity] = {"state": state, "last_updated": case["now"],
                              "attributes": {"current_temperature": 28, "temperature": 25}}
    case["history"][entity] = [{"s": state, "lu": now-3600+i*300,
                                "a": {"current_temperature": 28}} for i in range(12)]
    got = _run({"unavailable": case})["cases"]["unavailable"]["live"]
    assert got["room"] == 19 and got["roomSp"] == 21
    assert got["room1h"] is None
