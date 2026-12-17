"""One resource, one forecast revision and matched no-write replay."""
from dataclasses import replace
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine.native_feature_inventory import inventory
from custom_components.daikin_cycle_ml.engine.native_heat_plan import (
    Frame, coordinate, recheck, room_advice, source_advice, surplus_available,
)
from tests.test_894_joint_heat_advice import H, OPTIONS, SPACE, TANK, W

FRAME = Frame("one", "main", 1, 1, 0, 21, 12, True, 90, False, False, False, True)


def copy(feature, **inputs):
    path = f"daikin_cycle_ml/{feature}.yaml"
    raw = (Path("blueprints/automation") / path).read_bytes()
    item = inventory("one", f"automation.{feature}", path, raw, True, inputs)
    assert item is not None
    return item.associate("one", "main", frozenset())


ROOM = copy("room_temp_climate_start_stop", house_settings=False)
GUARD = copy("mild_weather_turnover_guard", house_settings=False)
HEAT = copy("cheap_hours_preheat")
WATER = copy("smart_hot_water")
SOLAR = copy("solar_boost")
TANK_NOW = replace(TANK, reserve_kwh=0, draws=((H, .8), (2*H, .8)))


def schedule(*copies, **overrides):
    args = dict(now=0, tank=TANK_NOW, windows=W, options=OPTIONS, space=SPACE, active_dhw=False, rest_s=300,
                min_run_s=1200)
    return coordinate(FRAME, copies, **(args | overrides))


def test_room_and_turnover_isolation():
    warm = replace(FRAME, room_c=22)
    cold = replace(FRAME, room_c=19, running=False)
    assert room_advice(warm, (ROOM,), 0) == "consider_stop"
    assert room_advice(cold, (ROOM,), 0) == "consider_start"
    assert room_advice(warm, (GUARD,), 0) == "turnover_risk"
    assert room_advice(warm, (ROOM, GUARD), 0) == "conflicting_controllers"
    assert room_advice(replace(cold, outdoor_c=-5), (ROOM,), 0) == "defer_to_frost_protection"
    for patch in ({"manual": True}, {"learning": True}, {"defrost": True}, {"elapsed_minutes": 5},
                  {"protections_clear": False}, {"room_c": float("nan")}):
        assert room_advice(replace(warm, **patch), (ROOM,), 0) == "keep_native"
    assert room_advice(warm, (copy("room_temp_climate_start_stop", house_settings=False,
                                   setpoint_unit="fahrenheit"),), 0) == "keep_native"
    assert not schedule(WATER, WATER) and not schedule(replace(WATER, entry="two"))
    assert not schedule(replace(WATER, enabled=False))
    assert not schedule(WATER, replace(WATER, instance="automation.other"))
    assert not schedule(WATER, replace(HEAT, instance=WATER.instance))
    inactive = replace(WATER, instance="automation.old", enabled=False)
    assert schedule(inactive, WATER) == schedule(WATER, inactive) == schedule(WATER)
    assert not schedule(copy("smart_hot_water", strategy="extra"))
    assert not schedule(replace(WATER, zone="other")) and not schedule(replace(WATER, zone=None))
    assert WATER.associate("one", "other", frozenset()) is None
    assert not schedule(WATER, ROOM, GUARD) and not schedule(copy("smart_hot_water", peak_limit_kw=3))
    assert source_advice(FRAME, 0, electricity=.25, gas=.1, efficiency=.9, cop=3, verified=True) == "heat_pump"
    assert source_advice(FRAME, 0, electricity=.25, gas=.1, efficiency=.9, cop=3, verified=False) is None


def test_replan_on_change_and_no_double_solar_allocation():
    proposal = schedule(HEAT, WATER, SOLAR, windows=(replace(W[0], spare_kwh=3), *W[1:]))
    step = recheck(proposal, FRAME, 0)
    assert step.kind == "dhw" and step.start == 0
    assert all(a.end + 300 <= b.start for a, b in zip(proposal.advice.ordered, proposal.advice.ordered[1:]))
    assert not recheck(proposal, FRAME, 121)
    for patch in ({"forecast": 2}, {"manual": True}, {"revision": 2}, {"room_c": 22}, {"zone": "second"}):
        assert recheck(proposal, replace(FRAME, **patch), 0) is None
    assert schedule(HEAT).advice.next is None or schedule(HEAT).advice.next.kind != "dhw"
    assert schedule(WATER, active_dhw=True).advice.next is None
    assert schedule(WATER, HEAT, space=replace(SPACE, room_peak_c=24)).advice.next.kind == "dhw"
    args = dict(battery_ready=True, peak_clear=True, residual_kwh=step.electrical_kwh,
                boost=dict(ok=True, start=step.start, end=step.end, boost_kwh=step.electrical_kwh,
                           heat_kwh=step.tank_added_kwh, window_spare_kwh=step.electrical_kwh, extra_k=2))
    assert surplus_available(proposal, FRAME, 0, **args)
    for method in ("offset", "room"):
        other = schedule(HEAT, WATER, copy("solar_boost", method=method), windows=proposal.windows)
        assert not surplus_available(other, FRAME, 0, **args)
    assert not surplus_available(proposal, FRAME, 0, **(args | {"residual_kwh": True}))
    for update in ({"peak_clear": False}, {"battery_ready": False}, {"residual_kwh": 0},
                   {"boost": {**args["boost"], "heat_kwh": None}}):
        assert not surplus_available(proposal, FRAME, 0, **(args | update))
    assert not surplus_available(schedule(WATER), FRAME, 0, **args)
    assert not surplus_available(schedule(WATER, SOLAR), FRAME, 0, **args)


def test_held_out_draws_and_recovery_cannot_influence_selection():
    from custom_components.daikin_cycle_ml.engine import blueprint_heat_shadow as shadow
    from custom_components.daikin_cycle_ml.engine.delayed_house_plan import Bounds, Physics, State
    from custom_components.daikin_cycle_ml.engine.joint_heat_advice import Action
    from custom_components.daikin_cycle_ml.engine.native_heat_plan import matched_replay

    # Synthetic trajectories with equal delivered room heat. One moves a
    # matched water charge earlier. A later draw is withheld until scoring.
    tank = replace(TANK, loss_kwh_per_hour=0, draws=((5*H, 1.6),))
    choices = tuple(replace(o, target_c=52) for o in OPTIONS if o.target_c == 52 or o.native)
    proposal = schedule(WATER, tank=tank, options=choices, space=None)
    assert proposal.advice.next.start == 2*H  # higher COP at the same export rate
    original = Action("native", 4*H, 5*H, 1.3/2.5, 52, 2.4, 1.3)
    weather = tuple(shadow.Window(1, 21, 0, 6, 20, 23, True, .4, 2, True) for _ in W)
    parameters = dict(actual_draws=((5.5*H, 1.7),), reference=(original,), physics=Physics(1, .1, .2, 10),
                      initial=Bounds(State(21, 0), State(21, 0)), weather=weather)
    results = matched_replay(proposal, **parameters)
    assert results["joint"].cost < results["native"].cost
    assert results["joint"].backup_heat_kwh is None
    for changes in ({"actual_draws": ((7*H, 1),)}, {"reference": (replace(original, end=3*H),)},
                    {"reference": ()}, {"actual_draws": ((H, 2),)},
                    {"weather": tuple(replace(w, duration_h=.5) for w in weather)},
                    {"weather": tuple(replace(w, floor_c=22) for w in weather)},
                    {"reference": (replace(original, tank_added_kwh=1.1),)},
                    {"reference": (original, Action("deferred_space", 5*H, 6*H, .8))}):
        assert matched_replay(proposal, **(parameters | changes)) is None
