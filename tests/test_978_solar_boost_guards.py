"""Regression coverage for beta Solar Boost start guards and units."""
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from custom_components.daikin_cycle_ml.blueprint_support import live_flags
from tests import test_641_solar_boost_bp as sb
from tests.test_574_blueprints import DCM, HASS, _run, _setup, _stop


@HASS
@pytest.mark.parametrize(("normal", "explicit_unit", "wanted"), [
    (68.0, True, [69.8]),
    (71.0, False, [72.5]),
    (73.0, False, []),
])
async def test_solar_room_boost_uses_fahrenheit_delta(
    hass: HomeAssistant, tmp_path: Path, freezer: Any, normal: float, explicit_unit: bool, wanted: list[float],
) -> None:
    # Exercise one manual trigger without racing the blueprint's two-minute timer.
    freezer.move_to("2026-12-10 09:01:15+00:00")
    room_attrs: dict[str, Any] = {"temperature": normal}
    if explicit_unit:
        room_attrs["temperature_unit"] = "°F"
    hass.states.async_set(sb.ROOM, "heat", room_attrs)
    await sb._ctrl(hass)
    attrs = sb._attrs({"onecta": {"room_climate": sb.ROOM}}, sb._solar(extra_k=1.0))
    if not explicit_unit:
        hass.config.units = US_CUSTOMARY_SYSTEM
        attrs["automation"]["temperature_unit"] = live_flags(
            SimpleNamespace(), SimpleNamespace(hass=hass),
        )["temperature_unit"]
        assert attrs["automation"]["temperature_unit"] == "°F"
    calls = await _setup(hass, tmp_path, sb.BP, {"run_mode": "act", "method": "room"}, attrs)
    await _run(hass)
    assert [c.data["temperature"] for c in calls["climate.set_temperature"]] == wanted
    await _stop(hass)


@HASS
async def test_solar_periodic_restart_waits_for_grid_import_to_clear(
    hass: HomeAssistant, tmp_path: Path, freezer: Any,
) -> None:
    freezer.move_to("2026-12-10 09:01:15+00:00")
    timestamp = freezer().timestamp()
    grid = "sensor.example_grid"
    hass.states.async_set(sb.OFFSET, "0", {"min": -10, "max": 10})
    hass.states.async_set(grid, "900", {"unit_of_measurement": "W"})
    await sb._ctrl(hass, last={"release": timestamp - 3600})
    calls = await _setup(
        hass, tmp_path, sb.BP,
        {"run_mode": "act", "grid_power_sensor": grid, "stop_after_min": 5, "min_off_min": 15},
        sb._attrs({"onecta": {"lwt_offset": sb.OFFSET}}, sb._solar()),
    )
    await _run(hass)
    assert not calls["number.set_value"]
    hass.states.async_set(grid, "0.9", {"unit_of_measurement": "kW"})
    await _run(hass)
    assert not calls["number.set_value"]
    hass.states.async_set(grid, "-100", {"unit_of_measurement": "W"})
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [2.0]
    await _stop(hass)


@HASS
async def test_solar_battery_first_waits_for_soc(
    hass: HomeAssistant, tmp_path: Path, freezer: Any,
) -> None:
    freezer.move_to("2026-12-10 09:01:15+00:00")
    hass.states.async_set(sb.OFFSET, "0", {"min": -10, "max": 10})
    await sb._ctrl(hass)
    controls = {"onecta": {"lwt_offset": sb.OFFSET}}
    calls = await _setup(
        hass, tmp_path, sb.BP, {"run_mode": "act", "battery_first_soc": 60},
        sb._attrs(controls, sb._solar(soc=None)),
    )
    await _run(hass)
    assert not calls["number.set_value"]
    hass.states.async_set(DCM, "running", sb._attrs(controls, sb._solar(soc=60)))
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [2.0]
    await _stop(hass)
