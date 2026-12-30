"""#1952: a morning that was too late or too early moves the start of the next warm-up, and the Planner shows it."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml import native_room_night as night
from custom_components.daikin_cycle_ml.engine import control_tracker, room_night
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from tests.test_1923_smarter_room import SET, SLOW, ZONE, brussels  # noqa: F401  # pylint: disable=unused-import


@pytest.fixture
def home(monkeypatch, brussels):  # noqa: F811  # pylint: disable=redefined-outer-name,unused-argument
    """A room that needs 60 minutes for 1 K, with a night until 07:00."""
    tracker = NS(state=control_tracker.new_state(), coordinator=NS(dhw_tank=NS(room=NS(learned=SLOW))))
    tracker.note = lambda key, value: tracker.state.__setitem__(key, value)
    monkeypatch.setattr(night, "observe", lambda *_: (("off",), 0))
    rows = {ROOM: {"values": {**SET, "follow_room_setpoint": False, "setpoint": 21.5}, "effective": "act"}}
    runtime = NS(tracker=tracker, hass=None, live=NS(routes={ROOM: object()}))

    def at(text, room_c, mode="heating", acts="act", outdoor=10, **auto):
        stamp = datetime.fromisoformat("2026-12-" + text).replace(tzinfo=ZONE).timestamp()
        monkeypatch.setattr(night.time, "time", lambda: stamp)
        return night.update(runtime, rows, {ROOM: acts}, {
            "outdoor_c": outdoor, "room_c": room_c, "running": True, "mode": mode, "heating": mode == "heating", **auto})

    def morning(day, warm, start="06:00", **extra):
        """From just before the warm-up until ``warm``, every five minutes. Returns the last answer."""
        hour, minute = map(int, start.split(":"))
        first, found = hour * 60 + minute, None
        last = int(warm[:2]) * 60 + int(warm[3:])
        for now in range(first - 5, last + 1):
            if (now - first) % 5 == 0 or now == last:
                found = at(f"{day}T{now // 60:02d}:{now % 60:02d}", 21.5 if now == last else 20.5, **extra)
        return found

    return NS(at=at, morning=morning, tracker=tracker, shift=lambda: night.warm_shift(tracker))


def test_a_late_morning_starts_the_next_one_earlier(home):
    assert home.morning("25", "07:20")["last"] == {"goal": "07:00", "warm": "07:20"}
    assert home.shift() == 20
    home.tracker.state = control_tracker.normalize(home.tracker.state)              # a restart
    assert home.at("26T03:00", 20.5)["until"] == "05:40"                            # the old code: 06:00
    assert home.at("26T03:05", 21.5)["lead_min"] == 0                               # still warm: no warm-up to move
    assert home.morning("26", "06:50", start="05:40")["last"] == {"goal": "07:00", "warm": "06:50"} and home.shift() == 20
    home.morning("27", "06:15", start="05:40")                                      # much too early: slowly later
    assert home.shift() == 10


def test_never_warm_within_two_hours(home):
    found = {}
    for now in range(355, 541, 5):
        found = home.at(f"25T{now // 60:02d}:{now % 60:02d}", 20.5)
    assert found["last"] == {"goal": "07:00", "warm": None} and home.shift() == 30
    assert home.at("26T09:30", 21.5)["last"] is None                                # a day later it is old news


@pytest.mark.parametrize("extra", [{"mode": "dhw"}, {"mode": "off"}])
def test_hot_water_or_no_heating_teaches_nothing(home, extra):
    assert home.morning("25", "07:30", **extra)["last"]["warm"] == "07:30" and home.shift() == 0


def test_only_a_warm_up_that_dcm_saw_and_steered(home):
    home.morning("25", "07:30", acts="advise")
    assert night.WARM_KEY not in home.tracker.state
    home.morning("26", "07:30", outdoor=2)                                          # cold: heating runs on at night
    assert night.WARM_KEY not in home.tracker.state
    home.at("27T06:55", 21.4)
    assert home.at("27T06:56", 21.45)["phase"] == "day" and night.WARM_KEY not in home.tracker.state   # as good as warm
    home.at("28T05:55", 20.5)
    home.at("28T06:00", 20.5)
    assert home.tracker.state[night.WARM_KEY]["goal"] == 21.5
    home.at("28T06:05", None)
    assert home.tracker.state[night.WARM_KEY]["goal"] == 21.5                       # one missing value is no problem
    home.at("28T06:40", 21.5)
    assert home.tracker.state[night.WARM_KEY] == {"shift": 0}                       # 40 minutes unseen


def test_limits():
    assert [room_night.shifted(0, late) for late in (5, 6, 120, -20, -21)] == [0, 6, 30, 0, -10]
    assert (room_night.shifted(80, 30), room_night.shifted(-85, -60)) == (90, -90)
    lead = lambda shift: room_night.lead(SET, 21.5, 21.0, 240, SLOW, shift=shift)   # noqa: E731
    assert (lead(0), lead(10), lead(90), lead(-90)) == (30, 40, 60, 15)
    assert control_tracker.normalize({"room_warm": {"due": 1.0, "late": "x", "shift": float("nan"), "z": 1}})["room_warm"] == {"due": 1.0}
