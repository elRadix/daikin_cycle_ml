"""Equivalent external temperatures across configured live-state consumers."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from homeassistant.core import State

from custom_components.daikin_cycle_ml.blueprint_support import live_flags
from custom_components.daikin_cycle_ml.const import (
    ATTR_INDOOR_AMBIENT_R1T, ATTR_OUTDOOR_AIR_R1T, CONF_OUTDOOR_SENSOR, CONF_ROOM_SOURCE,
)
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.sensor import _live_temps
from custom_components.daikin_cycle_ml.temperature_sensor import read_configured_temperature_c

ROOM = "sensor.room_fixture"
OUTDOOR = "sensor.outdoor_fixture"
VIEW = {ATTR_INDOOR_AMBIENT_R1T: 20.0, ATTR_OUTDOOR_AIR_R1T: 10.0}


def _state(entity, value, unit):
    attrs = {"device_class": "temperature"}
    if unit is not None:
        attrs["unit_of_measurement"] = unit
    return State(entity, value, attrs)


def _coord(room, outdoor, *, choice="combined"):
    states = {ROOM: room, OUTDOOR: outdoor}
    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.indoor_temp_entity = ROOM
    c.hass = SimpleNamespace(states=SimpleNamespace(get=states.get))
    c.options = {CONF_OUTDOOR_SENSOR: OUTDOOR, CONF_ROOM_SOURCE: choice}
    c.data = SimpleNamespace(attrs=VIEW)
    c.detector = SimpleNamespace(state="running")
    c._tick_battery = Mock()
    c._read_cop = lambda: None
    c._cycle_indoor_sum = 0.0
    c._cycle_indoor_count = 0
    return c


def _replay(c):
    s = SimpleNamespace(attrs=VIEW)
    c._tick_building(VIEW, 60.0)
    acc = c._building_acc
    c._accumulate_cycle_samples(VIEW)
    return {
        "advice_room": c._room_now(VIEW),
        "cycle_room_sum": c._cycle_indoor_sum,
        "cycle_room_samples": c._cycle_indoor_count,
        "blueprint_room": live_flags(s, c)["room_c"],
        "card_room": _live_temps(s, c)["room_c"],
        "forecast_outdoor": c._outdoor_now(),
        "battery_outdoor": c._tick_battery.call_args.args[3],
        "building_room": acc["indoor_sum"] / acc["indoor_s"] if acc["indoor_s"] else None,
        "building_room_seconds": acc["indoor_s"],
        "building_room_source": acc["indoor_src"],
        "building_outdoor": acc["out_sum"] / acc["out_s"] if acc["out_s"] else None,
    }


@pytest.mark.parametrize(("room", "room_unit", "outdoor", "outdoor_unit"), [
    ("20", "°C", "10", "°C"),
    ("68", "°F", "50", "°F"),
    ("68", "°F", "10", "°C"),
    ("20", "°C", "50", "°F"),
    ("293.15", "K", "283.15", "K"),
    ("20", None, "10", None),
])
def test_configured_live_consumers_are_unit_independent(room, room_unit, outdoor, outdoor_unit):
    c = _coord(_state(ROOM, room, room_unit), _state(OUTDOOR, outdoor, outdoor_unit))
    assert _replay(c) == {
        "advice_room": 20.0, "cycle_room_sum": 20.0, "cycle_room_samples": 1,
        "blueprint_room": 20.0, "card_room": 20.0, "forecast_outdoor": 10.0, "battery_outdoor": 10.0,
        "building_room": 20.0, "building_room_seconds": 60.0,
        "building_room_source": "combined", "building_outdoor": 10.0,
    }


@pytest.mark.parametrize(("raw", "unit"), [
    ("unavailable", "°F"), ("unknown", "°C"), ("", "°C"), ("malformed", "°F"),
    ("NaN", "°C"), ("inf", "°F"), ("-inf", "K"), ("68", "%"), ("68", ""),
    (None, None),
])
def test_invalid_configured_reading_is_not_replaced_where_dcm_decides(raw, unit):
    c = _coord(_state(ROOM, raw, unit) if raw is not None else None,
               _state(OUTDOOR, raw, unit) if raw is not None else None)
    assert _replay(c) == {
        # #1875: nor does the curve advice (a fixed 20.0 asked for 3 K warmer water)
        "advice_room": None, "cycle_room_sum": 0.0, "cycle_room_samples": 0,
        # #1679: control never takes the unit's own value for a configured sensor
        "blueprint_room": None, "card_room": 20.0, "forecast_outdoor": 10.0, "battery_outdoor": 10.0,
        # #1566: the learned building values leave the room unknown (was the unit's
        # 20.0: another place, often a fixed number)
        "building_room": None, "building_room_seconds": 0.0,
        "building_room_source": None, "building_outdoor": 10.0,
    }


def test_explicit_sensor_room_policy_remains_sensor_only():
    c = _coord(_state(ROOM, "bad", "°F"), _state(OUTDOOR, "0", "°F"), choice="sensor")
    actual = _replay(c)
    assert actual["building_room"] is None
    assert actual["building_room_seconds"] == 0.0
    assert actual["building_outdoor"] == pytest.approx(-17.7777778)
    assert actual["advice_room"] is None


@pytest.mark.parametrize(("raw", "unit"), [(True, "°C"), (10 ** 400, "°F"), (20, [])])
def test_unexpected_state_types_are_not_treated_as_temperatures(raw, unit):
    state = SimpleNamespace(state=raw, attributes={"unit_of_measurement": unit})
    c = _coord(state, None)
    assert read_configured_temperature_c(c.hass, ROOM) is None
