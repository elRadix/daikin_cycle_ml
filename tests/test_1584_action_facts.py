"""#1584: each function reports the measurements that matter for it."""
from __future__ import annotations

from datetime import UTC
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from custom_components.daikin_cycle_ml import native_action_log as action_log
from custom_components.daikin_cycle_ml.engine import native_action_facts as af
from custom_components.daikin_cycle_ml.engine.native_notification_format import render_notification
from custom_components.daikin_cycle_ml.native_profiles import HOT, PRICE, ROOM, SUN
from tests.test_1433_native_notification_center import NOW, _runtime
from tests.test_1584_function_logbook import MODES, _change, _status

# Prod 1, 23 December: off at 20:27, on again at 21:13
WARM = {"room_c": 21.9, "room_setpoint_c": 21.5, "outdoor_c": 9.4, "heating": True, "run_min": 128.0, "lw_setpoint_c": 28.4}
COLD = {**WARM, "room_c": 20.7, "outdoor_c": 9.9, "heating": False, "run_min": 0.0}
MOVE = {"reheat": "11:00", "start": "13:30", "cop": 4.12, "kwh": 2.9, "solar_kwh": 1.1, "saving_kwh": .3}
SOLAR = {"soc": 80, "boost": {"start": NOW, "end": NOW + 5400, "window_spare_kwh": 3.4, "boost_kwh": 2.2}}


def test_room_control_tells_the_room_the_weather_and_the_time():
    off = af.collect(ROOM, "heating_off", WARM)
    assert off == {"room_c": 21.9, "room_target_c": 21.5, "outdoor_c": 9.4, "ran_min": 128.0}
    assert af.reason(ROOM, "heating_off", off) == "room_warm"
    on = af.collect(ROOM, "heating_on", COLD, held_min=46.1)
    assert on["off_min"] == 46.1 and "ran_min" not in on and af.reason(ROOM, "heating_on", on) == "room_cold"
    # #1620: heating that came back because a reading stayed away says so
    assert af.reason(ROOM, "heating_on", {"room_c": 21.9, "room_target_c": 21.5}) == "missing_inputs"
    assert af.reason(ROOM, "heating_on", {"room_c": 21.9, "room_target_c": 21.5, "outdoor_c": 13.0}) is None
    assert af.lines("nl", on) == ["Kamer: 20,7 °C", "Gewenste kamertemperatuur: 21,5 °C", "Buiten: 9,9 °C", "Verwarming stond uit: 46 min"]
    assert "Heating had run for: 2 h 08 min" in af.lines("en", off)
    assert af.reason(ROOM, "heating_on", {**on, "room_c": 22.0}) is None        # frost, or a sensor: do not guess
    assert af.reason(ROOM, "heating_off", {}) is None and af.reason(HOT, "schedule_moved", on) is None


def test_hot_water_tells_the_tank_the_times_and_the_energy():
    got = af.collect(HOT, "schedule_moved", WARM, tank_c=48.0, move=MOVE)
    assert got == {"outdoor_c": 9.4, "tank_c": 48.0, "usual": "11:00", "moved": "13:30", "cop": 4.12, "use_kwh": 2.9,
                   "solar_kwh": 1.1, "saving_kwh": .3}
    assert "Verwachte COP: 4,1" in af.lines("nl", got) and "Je eigen tijd: 11:00" in af.lines("nl", got)
    assert af.collect(HOT, "setting_changed", {}, before="weather", after=58, tank_c=48.0) == {"tank_c": 48.0, "tank_target_c": 58.0}
    assert af.collect(HOT, "schedule_restored", {}, tank_c=55.0, move=MOVE, held_min=180) == {"tank_c": 55.0, "held_min": 180.0}


def test_solar_and_price_tell_the_energy_and_the_offset():
    coord = NS(dhw_schedule={"move_plan": {"boost": MOVE}}, dhw_usage={"comfort_plan": {"tank_c": 48.0}})
    auto = {**WARM, "solar_boost": SOLAR, "price_shift": {"window": {"start": NOW, "end": NOW + 3600}}}
    changes = {SUN: _change(2.0, 0.0), PRICE: _change(23.0, 21.0), HOT: _change(None, None)}
    got = {name: row["facts"] for name, row in action_log.actions(changes, {}, {}, auto, coord).items()}
    assert got[SUN]["spare_kwh"] == 3.4 and got[SUN]["use_kwh"] == 2.2 and got[SUN]["battery_pct"] == 80
    assert (got[SUN]["before_k"], got[SUN]["after_k"]) == (0.0, 2.0) and " – " in got[SUN]["window"]
    assert "Correctie nu: +2,0 K" in af.lines("nl", got[SUN])
    assert (got[PRICE]["before_c"], got[PRICE]["after_c"]) == (21.0, 23.0) and got[PRICE]["window"] and "spare_kwh" not in got[PRICE]
    assert got[HOT]["moved"] == "13:30" and got[HOT]["tank_c"] == 48.0
    back = action_log.actions({SUN: _change(2.0, 0.0, returning=True)}, {}, {}, auto, coord)[SUN]["facts"]
    assert (back["before_k"], back["after_k"]) == (2.0, 0.0) and "spare_kwh" not in back and "window" not in back
    assert "before_k" not in af.collect(SUN, "setting_changed", {}, before="x", after=1)


def test_comfort_correction_tells_the_flow_temperature():
    got = af.collect(af.TRIM, "setting_changed", WARM, before=0, after=-1)
    assert got["flow_target_c"] == 28.4 and (got["before_k"], got["after_k"]) == (0.0, -1.0)


async def test_the_numbers_are_those_of_the_moment_of_the_command(hass, monkeypatch):
    center, _ = _runtime(hass, monkeypatch)
    center.send = MagicMock()
    center.actions = action_log.actions({ROOM: _change("off", "heat")}, {}, {ROOM: "onecta"}, WARM)
    center.observe(_status("sending"), {}, NOW)
    said = {ROOM: {"state": "confirmed", "by": "espaltherma", "seconds": 60}}
    center.actions = action_log.actions({ROOM: _change("off", "heat", confirmed=NOW + 60)}, said, {ROOM: "onecta"}, COLD)
    center.observe(_status("confirmed"), {}, NOW + 60)
    row = center.view()[0]
    assert row["facts"]["ran_min"] == 128.0 and row["facts"]["room_c"] == 21.9 and row["reason"] == "room_warm"
    center.actions = action_log.actions({ROOM: _change("off", "heat", returning=True)}, {}, {ROOM: "onecta"}, COLD)
    center.observe(_status("returning"), {}, NOW + 60 + 46 * 60)
    center.actions = {}
    center.observe(_status("confirmed"), {}, NOW + 105 + 46 * 60)
    row = center.view()[0]
    assert row["status"] == "return_confirmed" and row["facts"]["off_min"] == 46.0 and row["reason"] == "room_cold"
    assert action_log.held_minutes(center.log, ROOM, NOW + 9999) is None        # the last answer was a return
    center.observe({**MODES, "functions": {}, "phase": "held", "commissioning": {
        "configured": "act", "state": "verified", "baseline": 0, "requested": 1}}, {}, NOW + 9999)
    center.auto = WARM
    assert center.view()[0]["facts"]["after_k"] == 1.0


@pytest.mark.parametrize("language", list(af.LABELS))
def test_the_message_shows_them_in_every_language(language):
    facts = af.collect(ROOM, "heating_on", COLD, held_min=46.1)
    _, body = render_notification(model="EPRA12EAV3", observed_at=NOW, tz=UTC, category="act", feature=ROOM, status="return_confirmed",
                                  language=language, action="heating_on", via="onecta", by="espaltherma", seconds=45,
                                  reason="room_cold", facts=facts)
    assert all(line in body for line in af.lines(language, facts)) and "46 min" in body and "Onecta" in body
    assert all(af.LABELS[language].values()) and len(set(af.LABELS[language].values())) == len(af.FACTS)
