"""The delayed candidate is an independently modeled, advice-only trajectory."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine import delayed_house_plan as delay


def _setup(**kw: Any) -> dict[str, Any]:
    src: dict[str, Any] = dict(
        step_h=1.0, room_c=20.6, band_c=(20.0, 22.0), target_c=20.6, delay_h=2.0,
        pending_kw=(2.6, 2.9), ua_w_k=165.0, capacity_kwh_k=6.0,
        price=[.01] * 5 + [.80] * 3, outdoor_c=[3.0] * 8, cop=[4.0] * 8,
        heat_cap_kw=[8.0] * 8, gains_kw=[.2] * 8, reference_heat_kw=[3.0] * 8,
    )
    return src | kw


def _numerical(room: float, pending: float, physics: delay.Physics, heat: float, outdoor: float, gains: float,
               ) -> tuple[float, float, float, float]:
    room_min, room_max = room, room
    steps = 6000
    dt_h = physics.step_h / steps
    for _ in range(steps):
        room += dt_h * (pending + gains - physics.loss_kw_k * (room - outdoor)) / physics.capacity_kwh_k
        pending += dt_h * (heat - pending) / physics.tau_h
        room_min, room_max = min(room, room_min), max(room, room_max)
    return room, pending, room_min, room_max


@pytest.mark.parametrize(("physics", "pending", "heat"), [
    (delay.Physics(1.0, .5, .2, 9.0), 0.0, 5.0),  # dips before warming
    (delay.Physics(1.0, .5, .2, 9.0), 8.0, 0.0),  # warms before cooling
    (delay.Physics(1.0, 2.0, .5, 1.0), 5.0, 5.0),  # poles coincide
    (delay.Physics(.25, 2.0, .1, 8.0), 5.0, 5.0),  # ordinary monotonic partial step
])
def test_continuous_dynamics_match_independent_fine_simulation(physics, pending, heat):
    state = delay.State(20.0, pending)
    end, lo, hi = delay.advance(state, physics, heat, 5.0, .1)
    want = _numerical(state.room_c, state.arriving_kw, physics, heat, 5.0, .1)
    assert (end.room_c, end.arriving_kw, lo, hi) == pytest.approx(want, abs=.0005)
    if pending == 0:
        assert lo < min(state.room_c, end.room_c)
    if heat == 0:
        assert hi > max(state.room_c, end.room_c)


@pytest.mark.parametrize("first", [None, .25])
def test_comparison_respects_both_warm_start_bounds_and_active_tariff_duration(first):
    src = _setup(price=[-.2] * 8, first_step_h=first)
    result = delay.plan(**src)
    assert result is not None and result["reference_feasible"]
    assert result["reference_cost"] == pytest.approx(-.2 * (7.0 + (first or 1.0)) * 3 / 4)
    assert result["cost"] < result["reference_cost"]
    assert result["modeled_saving"] == pytest.approx(result["reference_cost"] - result["cost"])
    thermal = result["heat_kw"]
    durations = [first or 1.0] + [1.0] * 7
    assert result["cost"] == pytest.approx(sum(p * e * h for p, e, h in zip(src["price"], result["hp_kw"], durations)))
    assert not ({"actions", "act", "service_data"} & result.keys())
    # No floor/ceiling violations between hour endpoints; pending heat at the
    # last step may not exceed the reference or steal tomorrow's useful heat.
    for i, initial in enumerate(src["pending_kw"]):
        room, q, ref_room, ref_q = src["room_c"], initial, src["room_c"], initial
        for j, (h, heat) in enumerate(zip(durations, thermal)):
            assert 0.0 <= heat <= src["heat_cap_kw"][j]
            assert result["hp_kw"][j] == pytest.approx(heat / src["cop"][j])
            physics = delay.Physics(h, src["delay_h"], src["ua_w_k"] / 1000, src["capacity_kwh_k"])
            room, q, lo, hi = _numerical(room, q, physics, heat, src["outdoor_c"][j], src["gains_kw"][j])
            ref_room, ref_q, *_ = _numerical(
                ref_room, ref_q, physics, src["reference_heat_kw"][j], src["outdoor_c"][j], src["gains_kw"][j])
            assert lo >= src["band_c"][0] - .001 and hi <= src["band_c"][1] + .001
            trend = result["room_low_c"] if i == 0 else result["room_high_c"]
            assert room == pytest.approx(trend[j], abs=.001)
        assert q <= ref_q + .001
        assert room * src["capacity_kwh_k"] + q * src["delay_h"] >= (
            ref_room * src["capacity_kwh_k"] + ref_q * src["delay_h"] - .001)


def test_cheaper_candidate_across_a_price_rise():
    src = _setup()
    result = delay.plan(**src)
    assert result is not None and result["reference_feasible"]
    assert result["modeled_saving"] > .35
    assert sum(result["heat_kw"][:5]) > sum(src["reference_heat_kw"][:5])
    assert sum(result["heat_kw"][5:]) < sum(src["reference_heat_kw"][5:])


def test_instantaneous_reference_can_be_too_cold_without_fabricated_savings():
    src = _setup(room_c=20.2, pending_kw=(.2, .7), first_step_h=.33,
                 price=[.10, .07, .07, .40, .45, .40, .20, .20])
    result = delay.plan(**src)
    assert result is not None and result["reference_feasible"] is False
    assert result["modeled_saving"] is None and result["reference_cost"] is None
    assert min(result["room_low_c"]) >= src["band_c"][0]
    assert max(result["room_high_c"]) <= src["band_c"][1]


def test_no_feasible_schedule_when_already_on_floor_without_arriving_heat():
    assert delay.plan(**_setup(room_c=20.0, pending_kw=(0.0, .3))) is None


def test_no_candidate_for_no_better_comparable_plan_or_too_warm_start():
    assert delay.plan(**_setup(price=[0.0] * 8)) is None
    assert delay.plan(**_setup(room_c=21.99, pending_kw=(7.0, 8.0))) is None
    assert delay.plan(**_setup(heat_cap_kw=[0.0] * 8, reference_heat_kw=[0.0] * 8)) is None


@pytest.mark.parametrize("changes", [
    {"price": [1.0, 1.0]},
    {"outdoor_c": [3.0]},
    {"price": [float("nan")] * 8},
    {"step_h": 0.0},
    {"first_step_h": 1.5},
    {"first_step_h": .001},
    {"delay_h": .2},
    {"ua_w_k": True},
    {"capacity_kwh_k": 0.0},
    {"band_c": (-1.0, 22.0)},
    {"band_c": (20.0, 19.0)},
    {"target_c": 25.0},
    {"room_c": 18.0},
    {"pending_kw": (-1.0, 1.0)},
    {"pending_kw": (2.0, 1.0)},
    {"outdoor_c": [float("inf")] * 8},
    {"cop": [0.0] * 8},
    {"heat_cap_kw": [-1.0] * 8},
    {"gains_kw": [-1.0] * 8},
    {"reference_heat_kw": [10.0] * 8},
])
def test_invalid_or_incomplete_state_keeps_the_existing_planner(changes: dict[str, Any]):
    assert delay.plan(**_setup(**changes)) is None


def test_terminal_tail_uses_remaining_heat_not_just_last_room_sample():
    phy = delay.Physics(1.0, 2.0, .2, 6.0)
    cold = delay.Slot(.20, 2.0, 4.0, 8.0, .2, 3.0)
    assert delay._tail_safe(delay.State(21.9, 2.0), phy, cold, 22.0)
    assert not delay._tail_safe(delay.State(21.9, 6.0), phy, cold, 22.0)
    sunny = delay.Slot(.2, 18.0, 4.0, 8.0, 2.0, 3.0)
    assert not delay._tail_safe(delay.State(21.9, 3.0), phy, sunny, 22.0)


def test_comparable_but_subthreshold_cost_change_keeps_legacy_advice(monkeypatch):
    monkeypatch.setattr(delay, "MIN_COST_GAIN", 1.0)
    assert delay.plan(**_setup()) is None


def test_candidate_is_replayed_through_the_projection_guard(monkeypatch):
    project = delay._project
    calls = 0

    def replay(*args):
        nonlocal calls
        calls += 1
        bounds, ok, low, high = project(*args)
        return bounds, ok and calls == 1, low, high

    monkeypatch.setattr(delay, "_project", replay)
    assert delay.plan(**_setup()) is None
    assert calls == 2


@pytest.mark.parametrize("hours", [23, 24, 25])
def test_full_local_day_can_hold_warm_through_price_peak(hours):
    # The planner sees real elapsed slots, not a hardcoded 24-hour day.
    cheap = hours // 2
    src = _setup(
        price=[.01] * cheap + [.8] * (hours - cheap),
        outdoor_c=[3.0] * hours, cop=[4.0] * hours, heat_cap_kw=[8.0] * hours,
        gains_kw=[.2] * hours, reference_heat_kw=[3.0] * hours,
    )
    result = delay.plan(**src)
    assert result is not None and result["reference_feasible"]
    assert result["modeled_saving"] > .8
    assert len(result["heat_kw"]) == hours
    assert min(result["room_low_c"]) >= src["band_c"][0] - 1e-8
    assert max(result["room_high_c"]) <= src["band_c"][1] + 1e-8
