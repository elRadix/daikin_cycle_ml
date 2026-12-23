"""#1551: a cold tank kept Room start/stop from switching heating off.

Live install, 2026-12-23: tank 18.3 °C, next reheat at 11:00, so the function
could not have stopped heating for the rest of the night."""
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml.engine.native_heat_plan import Frame
from custom_components.daikin_cycle_ml.native_actions import Conditions
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from custom_components.daikin_cycle_ml.native_routes import window
from tests.test_1086_closeout import forecast

NOW = 2000


def _veto(running, *, day=None, follow=True, target=21.5, water=None):
    item = NS(feature=ROOM, inputs=tuple(dict(
        setpoint=21, hysteresis=0.3, min_on_minutes=60, follow_room_setpoint=follow).items()))
    frame = Frame("one", "main", 1, 1, NOW, 22.0, 6.3, running, 120, False, False, False, True, target)
    state = Conditions(frame, "onecta", "climate", ("climate.daikin",), ("heat",), day=day or {})
    coordinator = NS(dhw_usage={"comfort_plan": {"tank_sample_ts": NOW, "status": "low", **(water or {})}})
    return window(item, state, {}, None, NOW, 100, coordinator).veto


def test_a_cold_tank_blocks_a_start_but_not_a_stop():
    assert _veto(running=True) == ""
    assert _veto(running=False) == "protect_tank_reserve"
    assert _veto(running=True, water={"scheduled_reheat": {"start_ts": NOW + 60}}) == "scheduled_reheat_overlap"


@pytest.mark.parametrize(("follow", "target", "expected"), [
    (True, 21.5, "predicted_comfort_recovery"),      # falls to 21.7: below 21.5 + 0.3
    (False, 21.5, ""), (True, None, ""),             # still above the fixed 21.0 + 0.3
])
def test_the_forecast_uses_the_followed_setpoint(follow, target, expected):
    day = forecast(NOW)
    day["delayed_heat_advice"].update(room_low_c=[21.5, 21.5], room_high_c=[21.9, 21.7])
    # A fresh tank, so that only the forecast can answer.
    assert _veto(True, day=day, water={"status": "enough"}, follow=follow, target=target) == expected
