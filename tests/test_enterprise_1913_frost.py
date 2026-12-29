"""The 'stays on' advisory contract must not become negotiable at high tariffs."""
from custom_components.daikin_cycle_ml.engine import room_plan


def solve(running=True,held=9):
    steps=[room_plan.Step(3.0,-5.,21.,9.,2.,True)]*12+[room_plan.Step(.25,-5.,21.,9.,2.,True)]*12
    return room_plan.solve(steps,room_c=21.,ua_kw_k=.2,capacity_kwh_k=10.,gains_kw=.3,
        margin_k=.5,start_kwh=.15,run_steps=2,rest_steps=2,running=running,held_steps=held)


def test_cold_guard_remains_mandatory_even_at_high_price():
    assert solve()==[True]*24


def test_cold_guard_waits_only_for_initial_required_rest():
    assert solve(running=False,held=1)==[False]+[True]*23
