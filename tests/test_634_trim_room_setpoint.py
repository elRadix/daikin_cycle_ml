"""#634: the comfort trim aims at the room setpoint Daikin Cycle ML knows.

prod-1 trace: Target entity empty, the trim's own target 21.5 °C, the room
thermostat at 22.0 °C. The integration's trim advice aims at 22.0 (the
room setpoint), the blueprint at 21.5: between the two the offset stepped
back and forth. From 1.5.0 the trim uses the room setpoint when it comes
from someone's choice (the Room setpoint option or the Daikin thermostat),
not from the home profile's reference temperature, unless the new
"Follow the room setpoint" input is off or a Target entity is set.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from custom_components.daikin_cycle_ml import blueprint_support as bs
from homeassistant.core import HomeAssistant
from tests.test_574_blueprints import HASS, TRIM, _automation_attrs, _run, _setup, _stop

OFFSET = "number.hp_leaving_water_offset"


async def _trim(hass: HomeAssistant, tmp_path: Path, freezer: Any, inputs: dict[str, Any],
                **auto: Any) -> dict[str, list[Any]]:
    hass.states.async_set(OFFSET, "0")
    freezer.tick(7200)
    # room 21.0 °C: on the trim's own 21 °C target, 1 K under a 22 °C setpoint
    attrs = _automation_attrs(automation={"room_c": 21.0, **auto})
    calls = await _setup(hass, tmp_path, TRIM, {"target_temp": 21, "cooldown_hours": 0.5, **inputs}, attrs)
    await _run(hass)
    return calls


@HASS
async def test_follows_the_daikin_thermostat_setpoint(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    calls = await _trim(hass, tmp_path, freezer, {}, room_setpoint_c=22.0, room_setpoint_source="controller")
    assert [c.data["value"] for c in calls["number.set_value"]] == [1]       # old code: no step (target 21)
    assert calls["daikin_cycle_ml.report_action"][0].data["target"] == 22.0
    await _stop(hass)


@HASS
async def test_follows_the_room_setpoint_option(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    calls = await _trim(hass, tmp_path, freezer, {}, room_setpoint_c=22.0, room_setpoint_source="entity")
    assert [c.data["value"] for c in calls["number.set_value"]] == [1]
    await _stop(hass)


@HASS
async def test_ignores_the_profile_reference(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    calls = await _trim(hass, tmp_path, freezer, {}, room_setpoint_c=22.0, room_setpoint_source="profile")
    assert not calls["number.set_value"]                                     # its own 21 °C target
    await _stop(hass)


@HASS
async def test_follow_off_keeps_the_own_target(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    calls = await _trim(hass, tmp_path, freezer, {"follow_room_setpoint": False},
                        room_setpoint_c=22.0, room_setpoint_source="controller")
    assert not calls["number.set_value"]
    await _stop(hass)


@HASS
async def test_target_entity_wins(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("input_number.trim_target", "21.0")
    calls = await _trim(hass, tmp_path, freezer, {"target_entity": "input_number.trim_target"},
                        room_setpoint_c=22.0, room_setpoint_source="controller")
    assert not calls["number.set_value"]
    await _stop(hass)


def test_live_flags_name_the_setpoint_source() -> None:
    c = SimpleNamespace(indoor_temp_entity=None, hass=None, options={"ref_indoor_c": 20.5},
                        _heat_loss=None, stooklijn_advies=None)
    s = SimpleNamespace(attrs={"Indoor ambient temp. (R1T)": 21.4}, state="idle", mode="", cycle_start_ts=0.0)
    assert bs.live_flags(s, c)["room_setpoint_source"] == "profile"
    s.attrs = {**s.attrs, "RT setpoint": 22.0}
    f = bs.live_flags(s, c)
    assert (f["room_setpoint_c"], f["room_setpoint_source"]) == (22.0, "controller")
