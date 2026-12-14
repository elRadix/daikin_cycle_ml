"""Conservative model comparisons without any automation service."""
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.blueprint_heat_shadow import Window, preheat, start_stop
from custom_components.daikin_cycle_ml.engine.delayed_house_plan import Bounds, Physics, State


def test_start_stop_wait_or_heat_before_floor_only_when_supported() -> None:
    physics = Physics(1, .2, .2, 2)
    window = Window(.5, 0, 0, 8, 20, 23, True)
    healthy = Bounds(State(21, 4), State(21, 5))
    assert start_stop(physics, healthy, [window], [6], [0]).recommendation == "wait"
    cold = Bounds(State(20.3, 0), State(20.3, .1))
    assert start_stop(physics, cold, [window], [6], [0]) is None
    assert start_stop(physics, cold, [window], [0], [8]).recommendation == "heat_earlier"
    assert start_stop(physics, cold, [window], [0], [0]) is None
    assert start_stop(physics, cold, [window], [8], [2]) is None
    assert start_stop(physics, cold, [replace(window, eligible=False)], [0], [8]) is None
    # Long lag does not deliver preventive heat in time.
    assert start_stop(replace(physics, tau_h=3), cold, [window], [0], [8]) is None
    assert start_stop(physics, healthy, [], [6], [0]) is None
    assert start_stop(physics, healthy, [window], [6], []) is None
    assert start_stop(physics, healthy, [window], [6], [9]) is None


def test_preheat_uses_partial_slot_and_signed_fresh_prices() -> None:
    physics = Physics(1, .1, .2, 10)
    initial = Bounds(State(21, .5), State(21, .6))
    first = Window(.25, 20, 0, 6, 20, 23, True, -.2, 2, True)
    second = replace(first, duration_h=1, price=.4)
    windows = [first, second]
    result = preheat(physics, initial, windows, [0, .25], [1, 0])
    assert result is not None
    assert result.reference_cost == pytest.approx(.05)
    assert result.alternative_cost == pytest.approx(-.025)
    assert preheat(physics, initial, [replace(first, fresh_price=False), second], [0, .25], [1, 0]) is None
    assert preheat(physics, initial, [replace(first, cop=None), second], [0, .25], [1, 0]) is None
    assert preheat(physics, initial, [first, replace(second, eligible=False)], [0, .25], [1, 0]) is None
    assert preheat(physics, initial, windows, [0, .25], [0, .25]) is None
    assert preheat(physics, initial, windows, [0, .25], [5, 0]) is None  # unequal terminal comfort
    assert preheat(physics, initial, [replace(first, price=1), second], [0, .25], [1, 0]) is None


def test_preheat_reports_comfort_rescue_without_economic_claim() -> None:
    physics = Physics(1, .2, .2, 2)
    initial = Bounds(State(20.3, 0), State(20.3, .1))
    slot = Window(.5, 0, 0, 8, 20, 23, True, 1, 2, True)
    result = preheat(physics, initial, [slot, slot], [0, 8], [8, 8])
    assert result is not None and result.recommendation == "earlier_slot"
    assert result.reference_cost is None and result.alternative_cost is None


def test_never_compares_overflowed_costs_or_ambiguous_misses() -> None:
    physics = Physics(1, .2, .2, 2)
    cold = Bounds(State(20.3, 0), State(20.3, 5))
    slot = Window(.5, 0, 0, 8, 20, 23, True, 1, 2, True)
    assert start_stop(physics, cold, [replace(slot, floor_c=19.7)], [0], [8]) is None
    extreme = replace(slot, duration_h=1, price=1e308, cop=1)
    assert preheat(physics, cold, [extreme, extreme], [0, 8], [8, 0]) is None
