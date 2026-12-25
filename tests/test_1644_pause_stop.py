"""#1644: Room start/stop never stopped heating while the heat pump cycled by itself.

Live install, 25 December 2026, 11.8 °C outside: the compressor ran from 02:27 to 03:04
(37 min, the minimum run is 60), the water reached 36.7 °C with 27.8 °C asked, and the
next run began at 03:30. Heating stayed on, and the unit named no mode meanwhile.
"""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml.engine import room_pause as rp
from custom_components.daikin_cycle_ml.native_actions import Conditions, plan
from custom_components.daikin_cycle_ml.native_routes import frame_for, window
from tests.test_1535_room_stop import home, room
from tests.test_1606_room_pause import HOME

ENDED = 1_798_164_264.0                 # 03:04
NOW = ENDED + 480
NIGHT = {"setpoint": 20.5, "hysteresis": 0.5, "min_on_minutes": 60, "min_off_minutes": 30}


@pytest.fixture
def step(hass):
    s = home(hass)

    def run(*, auto=None, snap=None, readings=("heat",), role="climate", stop_only=True, water=None, learned=None, state=None, **values):
        item = replace(room(s, **{**NIGHT, **values}), entry="one")
        facts = {"outdoor_c": 11.8, "room_c": 21.35, "running": False, "mode": "unknown", "heating": False, "defrost": False,
                 "run_min": 0, "safe_to_adjust": False, "curve_learning": False, **(auto or {})}
        live = NS(**{"state": "idle", "last_record": {"end_ts": ENDED, "mode": "heating"}, "last_sample_ts": NOW, "last_success_ts": NOW,
                     **(snap or {})})
        usage = NS(room=NS(learned=learned or rp.Learned()))
        coordinator = NS(data=live, dhw_tank=usage, dhw_usage={"comfort_plan": {"tank_sample_ts": NOW, "status": "low", **(water or {})}})
        cycle = NS(attributes={"automation": facts}, last_updated=NS(timestamp=lambda: NOW))
        frame = frame_for(NS(coordinator=coordinator, state={"changes": [], **(state or {})}), cycle, item, NOW)
        c = Conditions(frame, "onecta" if role == "climate" else "p1p2", role, (role + ".x",), readings, stop_only=stop_only)
        c = window(item, c, facts, None, NOW, 100, coordinator)
        return c.veto or [change.after for change in plan(item, c, NOW)]

    return run


def test_the_pause_of_the_unit_ends_heating_in_a_warm_room(step):
    assert step() == ["off"]                                              # the old code said protect_tank_reserve
    assert step(water={"status": "enough"}) == ["off"]                     # and nothing at all here
    assert step(auto={"mode": "heating"}) == ["off"]
    assert step(role="switch", readings=("on",)) == ["off"]


@pytest.mark.parametrize("change", [
    dict(auto={"room_c": 21.0}),                                            # not over 20.5 + 0.5
    dict(auto={"outdoor_c": 5.9}),                                          # turnover limit 6
    dict(auto={"outdoor_c": 1.9}, only_above_turnover=False),               # frost limit 2
    dict(auto={"room_c": None}), dict(auto={"defrost": True}), dict(auto={"curve_learning": True}), dict(auto={"mode": "dhw"}),
    dict(snap={"last_record": {"end_ts": ENDED, "mode": "dhw"}}), dict(snap={"last_record": None}),
    dict(snap={"last_success_ts": NOW - 121}), dict(snap={"state": "running"}),
    dict(state={"held": ["x"]}), dict(state={"changes": [{"ts": NOW - 60}]}),
    dict(readings=("off",)),                                                # someone turned it off: nothing to do
    dict(stop_only=False),                                                  # only a connection that was reviewed
    dict(follow_room_setpoint=True),                                        # no setpoint known
])
def test_heating_stays_on(step, change):
    assert step(water={"status": "enough"}, **change) == []


def test_a_rest_that_would_be_too_short_still_waits(step):
    quick = dict(water={"status": "enough"}, setpoint=21.0, hysteresis=0.3, min_off_minutes=45, auto={"room_c": 21.4})
    assert step(**quick) == ["off"]
    assert step(**quick, learned=HOME) == []                                # this home is cold again within 45 min


def test_a_planned_reheat_goes_first(step):
    assert step(water={"scheduled_reheat": {"start_ts": NOW + 60}}) == "scheduled_reheat_overlap"
