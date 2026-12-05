"""#596: an optional room setpoint entity for leaving-water control.

prod-1 controls on leaving water without a Daikin room thermostat: the
controller still reports an "RT setpoint" of 20 °C (and the home profile's
reference indoor temperature is 20 °C), so the advice judged the room
against 20 °C while the user wants 21.5 °C. The room setpoint entity (a
thermostat's target, an input_number, a number or a sensor) wins over both."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import sensor as sensor_mod
from custom_components.daikin_cycle_ml.coordinator import room_setpoint_from_entity
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup as _setup_entry


def test_resolver_reads_every_kind(hass: HomeAssistant) -> None:
    hass.states.async_set("climate.living", "heat", {"temperature": 21.5, "current_temperature": 22.0})
    hass.states.async_set("input_number.room_sp", "21.0")
    hass.states.async_set("number.room_sp", "20.5")
    hass.states.async_set("sensor.room_sp", "unavailable")
    hass.states.async_set("input_number.silly", "80")
    hass.states.async_set("climate.off", "off", {})
    assert room_setpoint_from_entity(hass, "climate.living") == 21.5           # the target, not the room
    assert room_setpoint_from_entity(hass, "input_number.room_sp") == 21.0
    assert room_setpoint_from_entity(hass, "number.room_sp") == 20.5
    assert room_setpoint_from_entity(hass, "sensor.room_sp") is None
    assert room_setpoint_from_entity(hass, "input_number.silly") is None       # outside 5-35 °C
    assert room_setpoint_from_entity(hass, "climate.off") is None               # no target
    assert room_setpoint_from_entity(hass, "sensor.missing") is None
    assert room_setpoint_from_entity(hass, None) is None and room_setpoint_from_entity(None, "x.y") is None
    hass.states.async_set("sensor.nan", "nan")
    assert room_setpoint_from_entity(hass, "sensor.nan") is None


async def test_it_wins_over_the_controller_and_the_reference(hass: HomeAssistant) -> None:
    entry = await _setup_entry(hass, {"compressor_rps_threshold": 3, "ref_indoor_c": 20.0})
    c = entry.runtime_data
    before = bs.live_flags(c.data, c)["room_setpoint_c"]
    assert before is not None and before != 21.5                               # RT setpoint or the reference
    hass.states.async_set("input_number.room_sp", "21.5")
    c.options = {**c.options, "room_setpoint_entity": "input_number.room_sp"}
    assert bs.live_flags(c.data, c)["room_setpoint_c"] == 21.5
    assert sensor_mod._live_temps(c.data, c)["room_setpoint_c"] == 21.5        # the cards read it here
    assert c._lwt_trim_inputs(0.0)["target_c"] == 21.5                         # forecast trim target
    hass.states.async_set("input_number.room_sp", "unavailable")
    assert bs.live_flags(c.data, c)["room_setpoint_c"] == before               # falls back


def test_sensor_attr_untouched_without_it() -> None:
    c = SimpleNamespace(indoor_temp_entity=None, hass=None, options={})
    s = SimpleNamespace(attrs={"RT setpoint": 20.0})
    assert sensor_mod._live_temps(s, c)["room_setpoint_c"] == 20.0


async def test_curve_advice_uses_it(hass: HomeAssistant) -> None:
    """The heating-curve advice judges the room against the user's setpoint."""
    from unittest.mock import AsyncMock, MagicMock, patch
    from custom_components.daikin_cycle_ml.engine import cop_analyzer as coord_mod
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
    hass.states.async_set("climate.living", "heat", {"temperature": 21.5})
    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.hass = hass
    c.db = MagicMock()
    c.db.async_fetch_cop_samples = AsyncMock(return_value=[
        {"cop": 3.0, "lwt": 32.0, "outdoor": 7.0, "flow_lmin": 12.0, "power_stable": 1}])
    c.options = {"room_setpoint_entity": "climate.living"}
    c._stooklijn_cache, c._stooklijn_cache_ts, c._cop_today_cache = {}, 0.0, {}
    c.data = SimpleNamespace(attrs={"RT setpoint": 20.0, "Indoor ambient temp. (R1T)": 22.0})
    seen: dict[str, Any] = {}
    real = coord_mod.analyze_stooklijn

    def spy(*a: Any, **k: Any) -> Any:
        seen.update(k)
        return real(*a, **k)

    with patch.object(coord_mod, "analyze_stooklijn", spy):
        await c._maybe_refresh_stooklijn(5000.0)
    assert seen["rt_setpoint"] == 21.5                                          # not the controller's 20
