"""Recorded starting states, synthetic future scenarios. No measured savings claim."""
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine import blueprint_heat_shadow as shadow
from custom_components.daikin_cycle_ml.engine import heat_model
from custom_components.daikin_cycle_ml.engine.attribute_compat import build_compat_view
from custom_components.daikin_cycle_ml.engine.delayed_house_plan import Bounds, Physics, State
from custom_components.daikin_cycle_ml.engine.joint_heat_advice import Action, TankOption
from custom_components.daikin_cycle_ml.engine.native_heat_plan import coordinate, matched_replay, recheck
from tests.native_backend_replay import P12, V1, V2, capture
from tests.test_1086_nc4_plan import FRAME, HEAT, SOLAR, WATER
from tests.test_894_joint_heat_advice import H, TANK, W


def readings(attrs):
    view = build_compat_view(attrs)
    return (view.get("Outdoor air temp.(R1T)", view.get("R1T-Outdoor air temp.")),
            view.get("Indoor ambient temp. (R1T)"), view.get("DHW tank temp. (R5T)"))


def replay_weather(key, outdoor, room, water, *, demand=3.0):
    """Treat each archive independently. Never join data from different homes."""
    if any(type(x) not in (int, float) for x in (outdoor, room, water)):
        return "missing"
    if not (-50 <= outdoor <= 60 and 5 <= room <= 40 and 0 <= water <= 70):
        return "invalid"
    frame = replace(FRAME, entry=key, room_c=room, outdoor_c=outdoor)
    features = tuple(replace(feature, entry=key) for feature in (WATER, HEAT, SOLAR))
    assert all(feature.effective == "off" for feature in features)
    # This counterfactual assumes a 200 L cylinder and a common 55 °C target.
    # No usable energy below the 40 °C floor. Do not model a cold tank as
    # already at the floor when deciding whether a comparison is valid.
    capacity = heat_model.tank_capacity_kwh_k(200)
    reserve = max(0, water - 40) * capacity
    tank = replace(TANK, reserve_kwh=reserve, kwh_per_k=capacity, loss_kwh_per_hour=0,
                   draws=((5*H, demand),))
    cop = heat_model.cop_from_tank_temperature([55], [outdoor])[0]
    options = tuple(TankOption(i*H, 55, cop, 10, native=i == 4, supported=True) for i in (0, 1, 4))
    args = dict(now=0, tank=tank, windows=W, options=options, space=None, active_dhw=False,
                rest_s=300, min_run_s=1200)
    assert coordinate(replace(frame, defrost=True), features, **args) is None
    assert coordinate(replace(frame, learning=True), features, **args) is None
    assert coordinate(frame, features, **(args | {"now": 121})) is None
    schedule = coordinate(frame, features, **args)
    assert schedule.advice.mode == "advice"
    assert recheck(schedule, replace(frame, forecast=2), 0) is None
    assert recheck(schedule, replace(frame, manual=True), 0) is None
    if reserve < tank.buffer_kwh:
        assert schedule.advice.estimated is None or schedule.advice.estimated.reserve_shortfall_kwh > 0
        return "insufficient_reserve"
    if reserve >= demand + tank.buffer_kwh:
        assert schedule.advice.next is None
        return "sufficient_reserve"
    assert schedule.advice.next.kind == "dhw" and schedule.advice.next.start == H
    target = 15 * capacity
    original = Action("native", 4*H, 5*H, (target-reserve)/cop, 55, target, target-reserve)
    weather = tuple(shadow.Window(1, outdoor, 0, 6, room-3, room+3, True, .4, cop, True) for _ in W)
    parameters = dict(reference=(original,), physics=Physics(1, .1, .2, 10),
                      initial=Bounds(State(room, 0), State(room, 0)), weather=weather)
    # Vary only the unseen draw after planning. Earlier unmet demand invalidates both scores.
    assert matched_replay(schedule, actual_draws=((H, 3.5),), **parameters) is None
    results = matched_replay(schedule, actual_draws=((5.5*H, demand+.1),), **parameters)
    assert results is not None
    a, b = results["native"], results["joint"]
    assert a.starts == b.starts == 1 and a.total_kwh == pytest.approx(b.total_kwh)
    assert a.reserve_shortfall_kwh == b.reserve_shortfall_kwh == 0
    assert a.backup_heat_kwh is None and b.backup_heat_kwh is None
    assert b.cost <= a.cost and schedule == coordinate(frame, features, **args)
    return "matched"


def test_replay_diagnostic_corpus():
    folder = Path("tests/fixtures/diagnostics")
    counts = Counter()
    for row in json.loads((folder / "INDEX.json").read_text()):
        doc = json.loads((folder / row["file"]).read_text())
        mode = row["source_chosen"] or row["source_type"]
        attrs = doc["coordinator"]["attrs_sample"] if mode == P12 else doc["source"]["attributes"]
        counts[mode, replay_weather(row["file"], *readings(attrs))] += 1
    assert counts["individual", "matched"] == 11 and counts["monolithic", "matched"] == 6    # 3 and 36 since #1655, 4 and 37 since #1671, 5 and 39 since #1675, 6 and 40 with the second #1655 file, 41 with an install switched off by hand
    assert sum(counts.values()) == 41
    assert counts["auto", "matched"] == 1 and counts[P12, "sufficient_reserve"] == 1
    assert counts[P12, "missing"] and counts["monolithic", "missing"]


@pytest.mark.parametrize("backend", [V1, V2, P12])
def test_named_backend_samples(backend):
    data = capture(backend)
    if backend == P12:
        values = tuple(float(data["states"][f"sensor.bridge0_{key}"]["state"])
                       for key in ("sensors_temperature_outside", "sensors_temperature_room",
                                   "dhw_temperature_r5t_dhw_tank"))
    else:
        values = readings(data["attributes"])
    outcome = replay_weather(backend, *values)
    assert outcome == ("sufficient_reserve" if backend == P12 else "insufficient_reserve")
    if backend == P12:
        assert replay_weather(backend, *values, demand=3.1) == "matched"
