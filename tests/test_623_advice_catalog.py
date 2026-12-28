"""#623: the advice catalogue, run through the real card (HVAC review).

Every combination of weather (frost, mild, warm), room (cold, comfortable,
warm, judged on its last hour) and leaving water (on its target, short at
the compressor's top speed, short at part speed, one reading only, above
its target) goes through the Efficiency card's parts on the real-integration
fixture. The rules an installer would check:

- a warm room gets a cooler curve, never a warmer one;
- a cold room gets a warmer curve only when the water reaches its target;
  short at top speed is a capacity limit, short at part speed is the unit
  holding back (its own room setpoint / modulation), one reading below the
  target is a warm-up to wait for; none of these says "raise the curve";
- a comfortable room with the water short at top speed: the target is
  higher than the house needs (lag_ok), not a fault;
- the water far above its target: the minimum output is too high for the
  demand (a note, #1875), the room is warm and the curve goes down, or the
  room is cold anyway and the heat does not reach it (no_reach: valves,
  flow, air, sensor place; never a warmer curve);
- the advice of the Curve tab never contradicts the headline.

docs/ADVICE.md lists the same catalogue for people.
"""
from __future__ import annotations

import pytest

from tests.test_42_efficiency_diagnosis import _head, _lw
from tests.test_efficiency_native_card import _case, _run, _set, _settled

TARGET = 34.0           # the fixture's water target (heating_curve_advice.huidige_setpoint)
ROOMS = {"cold": 19.3, "ok": 20.5, "warm": 22.0}                  # setpoint 20.5
WEATHER = {"frost": -5.0, "mild": 5.0, "warm": 12.0}
COP = {"frost": 3.4, "mild": 4.3, "warm": 5.2}                     # plausible at W34 (datasheet range)
WATER = {                                                           # (lwt, rps, settled hour)
    "on_target": (34.0, 60.0, True),
    "short_top": (31.5, 72.0, True),
    "short_part": (31.5, 35.0, True),
    "one_reading": (31.5, 72.0, False),
    "far_above": (37.5, 25.0, True),
}


def _one(weather: str, room: str, water: str) -> dict:
    lwt, rps, settled = WATER[water]
    live = {"lwt_c": lwt, "input_rps": rps, "outdoor_c": WEATHER[weather], "room_c": ROOMS[room],
            "input_cop": COP[weather], "input_power_w": round(5020 / COP[weather])}   # 5.02 kW of heat
    # top speed known; a day without backup heater (the fixture had 3 min)
    case = _set(_set(_case(), "hp_specs", rps_max=74), "runtime_buh_today", "0")
    if settled:
        return _settled(case, **live)
    # the room still had its hour; the water only this reading
    c = _settled(case, room_c=ROOMS[room], outdoor_c=WEATHER[weather], input_cop=COP[weather],
                 input_power_w=round(5020 / COP[weather]))
    return _set({**c, "history": {k: v for k, v in c["history"].items() if "thermal" not in k}},
                "thermal_power_live", **live)


@pytest.fixture(scope="module")
def cat() -> dict:
    cases = {f"{w}|{r}|{x}": _one(w, r, x) for w in WEATHER for r in ROOMS for x in WATER}
    return _run(cases)["cases"]


def _ids(r: dict) -> list[str]:
    import re
    return re.findall(r'data-dx="(\w+)"', r["html"]["advice"])


@pytest.mark.parametrize("weather", list(WEATHER))
def test_warm_room_never_gets_a_warmer_curve(cat, weather):
    for water in WATER:
        r = cat[f"{weather}|warm|{water}"]
        assert not any(k.startswith("lw_raise_") for k in _lw(r)), water
        assert "curve_low" not in _ids(r) and "capacity" not in _ids(r), water
        if water != "short_top":
            assert _head(r) == "curve_high", (water, _ids(r))


@pytest.mark.parametrize("weather", list(WEATHER))
def test_cold_room_raise_only_when_the_water_reaches_its_target(cat, weather):
    expect = {"on_target": "curve_low", "short_top": "capacity", "short_part": "held_cold",
              "one_reading": "warming",
              # water far above its target and still a cold room: the heat does
              # not reach the room (valves, flow, air, sensor), not the curve
              "far_above": "no_reach"}
    for water, dx in expect.items():
        r = cat[f"{weather}|cold|{water}"]
        assert dx in _ids(r), (water, _ids(r))
        raise_ = any(k.startswith("lw_raise_") for k in _lw(r))
        assert raise_ == (water == "on_target"), (water, _lw(r))
        # the reason fits the water: short / held back, on its way, above its target
        why = {"short_top": "lw_no_raise", "short_part": "lw_no_raise", "one_reading": "lw_no_raise_wait",
               "far_above": "lw_no_raise_reach"}
        if water == "far_above":
            # the tracker says why (no low demand, no "a lower curve helps")
            assert r["v"]["tracker"][1] == "trk_far_above_cold" and "lw_min_output" not in _lw(r), weather
        if water in why:
            assert why[water] in _lw(r) and not set(why.values()) - {why[water]} & set(_lw(r)), (water, _lw(r))


@pytest.mark.parametrize("weather", list(WEATHER))
def test_comfortable_room(cat, weather):
    assert _head(cat[f"{weather}|ok|on_target"]) in (None, "ok")       # all good
    # short at top speed with a comfortable room: the target is higher than needed
    assert "lag_ok" in _ids(cat[f"{weather}|ok|short_top"])
    # part speed or one reading: nothing to act on
    for water in ("short_part", "one_reading"):
        ids = _ids(cat[f"{weather}|ok|{water}"])
        assert not {"lag_ok", "capacity", "buh_lag", "curve_low", "curve_high"} & set(ids), (water, ids)
    # far above the target at the lowest speeds: the demand is below the minimum output
    # (#1875: a limit of the unit, so a note in the tabs and no diagnosis)
    assert cat[f"{weather}|ok|far_above"]["v"]["tracker"] == ["info", "trk_far_above"]
    assert _head(cat[f"{weather}|ok|far_above"]) in (None, "ok")


def test_every_case_is_coherent_and_rendered(cat):
    for key, r in cat.items():
        lw, head = _lw(r), _head(r)
        if any(k.startswith("lw_raise_") for k in lw):
            assert head == "curve_low", key
        if any(k.startswith("lw_lower_") for k in lw):
            assert head == "curve_high", key
        assert not ({"curve_low", "curve_high"} <= set(_ids(r))), key
        for tab in ("advice", "curve", "live"):
            assert "undefined" not in r["html"][tab] and "NaN" not in r["html"][tab], (key, tab)


def test_card_room_entity_is_judged_on_its_own_hour():
    """A room sensor set on the card: its own last hour, not the integration's
    room (another sensor) and not one reading. Comfortable for an hour (22.4),
    one cold reading just now (19.0): still comfortable. Without its history
    (not loaded yet) the card has only the reading."""
    from datetime import datetime
    base = _settled(_case(), room_c=22.0, room_setpoint_c=22.0)
    now = datetime.fromisoformat(base["now"]).timestamp()
    sid = "sensor.living_t"
    sensor = {"entity_id": sid, "state": "19.0", "attributes": {},
              "last_updated": datetime.fromtimestamp(now - 60).astimezone().isoformat()}
    hour = [{"s": "22.4", "lu": now - 3600 + i * 300} for i in range(12)]
    with_hist = {**base, "states": {**base["states"], sid: sensor}, "config": {"room_entity": sid},
                 "history": {**base["history"], sid: hour}}
    no_hist = {**with_hist, "history": base["history"]}
    out = _run({"hist": with_hist, "none": no_hist})["cases"]
    h = out["hist"]["live"]
    assert h["room"] == 19.0 and 22.0 < h["room1h"] < 22.4          # time-weighted: the cold minute counts 60 s
    assert out["hist"]["v"]["comfort"][1] == "r_ok"
    assert out["none"]["live"]["room1h"] is None and out["none"]["v"]["comfort"][1] == "r_cold"
