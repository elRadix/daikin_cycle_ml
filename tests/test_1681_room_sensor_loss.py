"""#1681: an unavailable configured room sensor must not cause a false cold room."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.blueprint_support import live_flags
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _snap
from tests.test_574_blueprints import HASS, ROOM, _run, _setup, _stop, _vals
from tests.test_662_room_start_stop import _attrs, _controllers


@HASS
@pytest.mark.parametrize(
    "reading,configured,explicit,outdoor,should_start",
    [
        ("unavailable", True, False, 10.0, False),
        ("unknown", True, False, 10.0, False),
        ("unavailable", True, True, 10.0, False),
        ("22.2", True, False, 10.0, False),
        ("20.0", True, False, 10.0, True),
        ("unavailable", True, False, 1.0, True),  # frost protection remains independent
        ("unavailable", True, False, 7.0, True),  # below turnover, independent of room
        ("unavailable", False, False, 10.0, True),  # deliberate unit reading
    ],
)
async def test_configured_sensor_gap(
    hass: HomeAssistant, tmp_path: Any, freezer: Any, reading: str,
    configured: bool, explicit: bool, outdoor: float, should_start: bool,
) -> None:
    entity = "sensor.indoor_room"
    hass.states.async_set(entity, reading, {"unit_of_measurement": "°C"})
    hass.states.async_set("climate.hp_room", "off")
    _controllers(hass, {"stop": 1.0, "start": 0.0})
    coord = SimpleNamespace(hass=hass, indoor_temp_entity=entity if configured else None,
                            options={"ref_indoor_c": 21.5}, _heat_loss={"turnover_c": 8.0})
    live = live_flags(_snap(attrs={"Indoor ambient temp. (R1T)": 20.0,
                                  "Outdoor air temp.(R1T)": outdoor, "Defrost Operation": "OFF"},
                            state="idle", cycle_start_ts=0), coord)
    attrs = _attrs(**live)
    inputs: dict[str, Any] = {"setpoint": 21.5, "hysteresis": 0.5, "min_off_minutes": 45, "house_settings": False}
    if explicit:
        inputs["room_sensor"] = entity
    calls = await _setup(hass, tmp_path, ROOM, inputs, attrs)
    freezer.tick(3600)
    await _run(hass)
    got = _vals(calls["climate.set_hvac_mode"], "hvac_mode")
    await _stop(hass)
    assert (set(got) == {"heat"}) if should_start else not got
