"""Offline contract checks for shared hot-water actuator helpers."""
import pytest

from custom_components.daikin_cycle_ml import dhw_actuator as da
from homeassistant.core import State


@pytest.mark.parametrize(("entity", "method", "value"), [
    ("sensor.tank", "target", 53), ("switch.boost", "target", "on"),
    ("water_heater.tank", "temperature", "performance"),
])
def test_reject_command_not_matching_actuator(entity, method, value):
    assert da.command(entity, method, value) is None


def test_value_and_ownership_reject_missing_inputs():
    assert da.value_of(None, "target") is None
    assert da.value_of(State("number.tank", "unavailable"), "target") is None
    assert da.value_of(State("water_heater.tank", "eco", {"temperature": 51}), "temperature") == 51
    assert not da.same(None, 1) and not da.same(1, None)
    assert not da.owner_matches(None, "a", "solar_boost")
    assert not da.owner_matches({"automation": "a", "blueprint": "smart_hot_water"}, "a", "solar_boost")


def test_cooldown_is_monotonic_and_expires_at_boundary():
    state = {}
    assert not da.cooling(state, "tank", 0)
    da.cooldown(state, "tank", 10)
    da.cooldown(state, "tank", 5)
    assert da.cooling(state, "tank", 9.99)
    assert not da.cooling(state, "tank", 10)


def test_start_requires_available_and_supported_boost_mode():
    assert not da.valid_start(None, "switch", "on")
    assert not da.valid_start(State("switch.boost", "unknown"), "switch", "on")
    assert not da.valid_start(State("switch.boost", "off"), "switch", "off")
    st = State("water_heater.tank", "eco", {"operation_list": ["eco", "performance"]})
    assert da.valid_start(st, "performance", "performance")
    assert not da.valid_start(st, "performance", "eco")
    assert not da.valid_start(State("water_heater.tank", "eco"), "performance", "performance")


@pytest.mark.parametrize(("new", "allowed"), [(51, False), (54, True), (56, True), (57, False),
                                             (float("nan"), False), ("bad", False), (None, False)])
def test_target_must_be_finite_increasing_and_within_live_bounds(new, allowed):
    assert da.valid_start(State("number.tank", "51", {"min": 52, "max": 56}), "target", new) is allowed


def test_water_heater_temperature_has_global_cap():
    st = State("water_heater.tank", "eco", {"temperature": 51, "min_temp": 40, "max_temp": 70})
    assert da.valid_start(st, "temperature", 60)
    assert not da.valid_start(st, "temperature", 61)
