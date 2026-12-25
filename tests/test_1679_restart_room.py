"""#1679, seen on a real installation: off at 22.71 °C, a restart, and heating was on again at 22.2 °C.

The unit reports a fixed 20.0 °C for the room. Until the user's own sensor was back, DCM used that value."""
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.blueprint_support import live_flags
from custom_components.daikin_cycle_ml.engine.native_heat_plan import Frame, room_release
from custom_components.daikin_cycle_ml.engine.native_trim_advice import room_target
from custom_components.daikin_cycle_ml.native_routes import room_setpoint

ATTRS = {"Indoor ambient temp. (R1T)": 20, "RT setpoint": 23, "Outdoor air temp.(R1T)": 11.7}
RULES = dict(setpoint=21.5, follow_room_setpoint=True, hysteresis=.5, frost_guard=2, min_off_minutes=30,
             only_above_turnover=True, turnover_fallback=6, night_hours="off", night_setpoint=20.5)


def flags(hass, sensor="sensor.ground_floor", setpoint="input_number.room_target"):
    c = SimpleNamespace(hass=hass, indoor_temp_entity=sensor, options={"room_setpoint_entity": setpoint, "ref_indoor_c": 21})
    return live_flags(SimpleNamespace(attrs=ATTRS, state="idle", mode="dhw"), c)


def release(auto):
    frame = Frame("entry", "main", 1, 1, 1, auto["room_c"], auto["outdoor_c"], False, 0, False, False, False, True,
                  room_setpoint(auto), minute=1230)
    return room_release(frame, RULES, 56 * 60)


@pytest.mark.parametrize("missing", ["sensor.ground_floor", "input_number.room_target"])
def test_a_missing_reading_after_a_restart_is_no_cold_room(hass, missing):
    values = {"sensor.ground_floor": "22.18", "input_number.room_target": "21.5"}
    for entity, value in values.items():
        hass.states.async_set(entity, "unavailable" if entity == missing else value, {"unit_of_measurement": "°C"})
    auto = flags(hass)
    if missing != "sensor.ground_floor":
        assert room_target({"follow_room_setpoint": True}, auto) is None        # Comfort trim waits too
    assert release(auto) == "sensor"         # kept for BLIND_S, not "demand"
    hass.states.async_set(missing, values[missing], {"unit_of_measurement": "°C"})
    assert release(flags(hass)) == ""


def test_without_own_entities_the_unit_still_counts(hass):
    auto = flags(hass, None, None)
    assert auto["room_c"] == 20 and room_setpoint(auto) == 23
