"""#1923: Room start/stop ends the short runs of the unit itself, and can be warm at a chosen time."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util import dt as dt_util

from custom_components.daikin_cycle_ml import native_room_night as night
from custom_components.daikin_cycle_ml import native_room_plan
from custom_components.daikin_cycle_ml.engine import control_tracker, room_night
from custom_components.daikin_cycle_ml.engine import room_pause as rp
from custom_components.daikin_cycle_ml.engine.native_heat_plan import pause_stop, room_advice, room_release, room_target, stop_review
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import window
from tests.test_1535_room_stop import FRAME, home, room

ZONE = ZoneInfo("Europe/Brussels")
# Cools 1 K in 80 min and warms up 1 K in 40 min, so a run after a stop lasts less than an hour.
QUICK = rp.Learned(pauses=((160.0, tuple(8.0 * n for n in range(1, 21))),) * 3, runs=((60.0, tuple(4.0 * n for n in range(1, 16))),) * 3)
SLOW = rp.Learned(runs=((120.0, tuple(6.0 * n for n in range(1, 21))),) * 3)       # 1 K an hour
SET = {"night_hours": "22:00-07:00", "night_setpoint": 20.5, "night_ready": True, "hysteresis": 0.5, "setpoint": 21.5,
       "follow_room_setpoint": True, "only_above_turnover": True, "turnover_fallback": 6}


@pytest.fixture
def brussels():
    before = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(ZONE)
    yield
    dt_util.set_default_time_zone(before)


def test_a_short_run_afterwards_does_not_keep_the_units_own_short_runs_going(hass):
    item = room(home(hass), setpoint=20.5, hysteresis=0.5, min_off_minutes=45, min_on_minutes=60)
    prefs = dict(item.inputs)
    warm = replace(FRAME, room_c=21.1, outdoor_c=10, running=False, paused=True, learned=QUICK)
    assert stop_review(warm, prefs)["wait"] == "run"
    assert pause_stop(warm, prefs)                                          # the old code waited here
    assert room_advice(replace(warm, entry=item.entry, running=True, paused=False, elapsed_minutes=90), (item,), warm.observed) == "keep_native"
    assert not pause_stop(replace(warm, room_c=21.0), prefs) and not pause_stop(replace(warm, outdoor_c=6), prefs)
    cold_soon = QUICK._replace(pauses=((60.0, tuple(2.0 * n for n in range(1, 21))),) * 3)
    assert not pause_stop(replace(warm, learned=cold_soon), prefs)          # too short a rest still waits


@pytest.mark.parametrize(("running", "paused", "veto"), [(False, True, ""), (True, False, "predicted_comfort_recovery")])
def test_a_room_that_cools_in_a_pause_of_the_unit_still_stops(hass, running, paused, veto):
    item, now = room(home(hass), setpoint=20.5, hysteresis=0.5), 1_000_000.0
    model = dict(model="measured_heat_arrival", reference_feasible=True, modeled_saving=0.1, starts=[now - 1800, now + 1800],
                 ends=[now + 1800, now + 5400], room_low_c=[20.6, 20.4], room_high_c=[20.9, 20.7], heat_kw=[0, 0])
    from custom_components.daikin_cycle_ml.native_actions import Conditions

    c = Conditions(replace(FRAME, room_c=21.4, running=running, paused=paused), "onecta", "climate", ("climate.x",), ("heat",),
                   stop_only=True, day={"now": now, "delayed_heat_advice": model})
    coordinator = NS(dhw_usage=None)
    assert window(item, c, {}, None, now, 100, coordinator).veto == veto
    soon = replace(c, day={**c.day, "actions": [{"kind": "dhw_reheat", "start": now + 600, "end": now + 4200}]})
    assert window(item, soon, {}, None, now, 100, coordinator).veto == "scheduled_reheat_overlap"


def test_how_early_the_warm_up_starts():
    lead = lambda room_c, minute=240, learned=SLOW, target=21.5, **values: room_night.lead(   # noqa: E731
        {**SET, **values}, target, room_c, minute, learned)
    assert (lead(20.5), lead(21.0), lead(21.6)) == (60, 30, 0)              # a mild night starts later
    assert lead(19.0, minute=720) == 60 == lead(None) == lead(True)          # by day: from the night target
    assert lead(15.0, night_hours="22:00-06:00", target=26) == room_night.LONG_MIN
    assert lead(15.0, night_hours="03:00-05:00") == 119                      # never before the night
    assert lead(20.5, day_targets="06:00=22,22:00=18") == 90                 # the target of that time
    assert lead(20.5, learned=rp.Learned()) is None is lead(20.5, target=None) and lead(20.5, night_hours="off") is None
    assert [room_night.since(SET, m, 60) for m in (1320, 359, 360, 419)] == [0, 479, None, None]
    assert room_night.clock("00:30", 45) == "23:45"


async def test_the_option_is_only_stored_when_on(hass):
    s = home(hass)
    assert room(s) == room(s, night_ready=False) and "night_ready" not in dict(room(s).inputs)
    assert dict(room(s, night_ready=True).inputs)["night_ready"] is True
    with pytest.raises(Blocked, match="invalid_preferences"):
        room(s, night_ready=1)


@pytest.mark.usefixtures("brussels")
def test_a_warm_up_that_began_keeps_its_time(monkeypatch):
    rows = {ROOM: {"values": dict(SET), "effective": "act"}}
    tracker = NS(state=control_tracker.new_state(), coordinator=NS(dhw_tank=NS(room=NS(learned=SLOW))))
    tracker.note = tracker.state.__setitem__
    monkeypatch.setattr(night, "observe", lambda *_: (("off",), 0))
    runtime = NS(tracker=tracker, hass=None, live=NS(routes={ROOM: object()}))

    def at(text, room_c, outdoor=10):
        stamp = datetime.fromisoformat("2026-12-" + text).replace(tzinfo=ZONE).timestamp()
        monkeypatch.setattr(night.time, "time", lambda: stamp)
        found = night.update(runtime, rows, {ROOM: "act"}, {"room_setpoint_c": 21.5, "room_setpoint_source": "entity",
                                                            "outdoor_c": outdoor, "room_c": room_c})
        frame = replace(FRAME, target_c=21.5, room_c=room_c, outdoor_c=outdoor, minute=night.local_minute(stamp), learned=SLOW)
        frame = replace(frame, night_lead=night.frame_lead(tracker, SET, frame, stamp))
        assert frame.night_lead == tracker.coordinator.room_night_lead
        return found["phase"], found["until"], found["lead_min"], room_target(frame, SET)

    assert at("25T04:00", 20.8) == ("night", "06:18", 42, 20.5)
    assert at("25T05:59", 20.5) == ("night", "06:00", 60, 20.5) and night.READY_KEY not in tracker.state
    assert at("25T06:00", 20.5) == ("day", "06:00", 60, 21.5)
    tracker.state = control_tracker.normalize(tracker.state)                # a restart
    tracker.note = tracker.state.__setitem__
    assert at("25T06:20", 21.3) == ("day", "06:00", 60, 21.5)               # 12 minutes would do now: no way back to the night
    assert at("25T07:00", 21.5)[0] == "day"
    assert at("26T03:00", 21.0) == ("night", "06:30", 30, 20.5)             # the next night counts again
    assert at("26T04:00", 21.0, outdoor=5) == ("cold", "06:30", 30, 21.5)
    assert tracker.coordinator.room_night["ready"] == "07:00" and tracker.coordinator.room_night["advice"] is None
    tracker.coordinator.dhw_tank = None
    assert at("26T04:00", 21.0)[1:3] == ("07:00", None)                     # nothing learned: the chosen time


@pytest.mark.usefixtures("brussels")
def test_a_thermostat_with_its_own_night_target_still_warms_up_in_time(monkeypatch):
    rows = {ROOM: {"values": dict(SET), "effective": "act"}}
    tracker = NS(state=control_tracker.new_state(), coordinator=NS(dhw_tank=NS(room=NS(learned=SLOW._replace(pauses=QUICK.pauses)))))
    tracker.note = tracker.state.__setitem__
    monkeypatch.setattr(night, "observe", lambda *_: (("off",), 0))
    runtime = NS(tracker=tracker, hass=None, live=NS(routes={ROOM: object()}))

    def at(text, room_c, target):
        stamp = datetime.fromisoformat("2026-12-" + text).replace(tzinfo=ZONE).timestamp()
        monkeypatch.setattr(night.time, "time", lambda: stamp)
        found = night.update(runtime, rows, {ROOM: "act"}, {"room_setpoint_c": target, "room_setpoint_source": "entity",
                                                            "outdoor_c": 10, "room_c": room_c})
        assert night.frame_lead(tracker, rows[ROOM]["values"], NS(target_c=target, room_c=room_c), stamp) == found["lead_min"]
        return found["phase"], found["until"]

    assert at("24T23:00", 21.0, 20.5) == ("night", "07:00")                 # started at night: no day seen yet
    assert at("25T21:00", 21.5, 21.5)[0] == "day" and tracker.state.get("room_day_c", 21.5) == 21.5
    tracker.state = control_tracker.normalize(tracker.state)                # a restart
    tracker.note = tracker.state.__setitem__
    assert at("26T04:00", 20.5, 20.5) == ("night", "06:00")                 # the old code: 07:00, no warm-up needed
    assert tracker.coordinator.room_night["advice"]["day_c"] == 21.5
    assert at("26T06:00", 20.5, 20.5) == ("day", "06:00")                   # the rooms of the other system can follow now
    assert at("26T12:00", 21.0, 21.0) and tracker.state[night.DAY_KEY] == 21.0   # really lower by day: that counts
    rows[ROOM]["values"]["follow_room_setpoint"] = False
    assert at("27T04:00", 20.5, 18) == ("night", "06:00")                   # an own target needs no memory
    assert night.DAY_KEY not in control_tracker.normalize({**tracker.state, night.DAY_KEY: 90})


def test_heating_comes_back_for_the_warm_up():
    prefs = {**SET, "min_off_minutes": 45, "frost_guard": 2}
    cool = replace(FRAME, target_c=21.5, room_c=20.6, outdoor_c=10, minute=365, running=False)
    assert room_release(cool, prefs, 9999) == "" and room_release(replace(cool, night_lead=60), prefs, 9999) == "demand"


def test_the_saving_counts_the_shorter_night():
    learned = SLOW._replace(pauses=QUICK.pauses)
    found = [room_night.advice(SET, 21.5, learned, ua_kw_k=0.2, cop=4, earlier=n)["saved_kwh"] for n in (0, 120)]
    assert found[0] > found[1] > 0


def test_the_own_plan_warms_up_in_time():
    assert room_night.READY.name in native_room_plan.RULES
