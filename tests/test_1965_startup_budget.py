"""Startup scheduling and continuity checks for #1965."""
from datetime import timedelta

import pytest
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components import daikin_cycle_ml as dcm
from tests import loop_clock
from tests.test_1965_tick_continuity import AT, ENTITY, METER, _meter
from tests.test_v2_ha_lifecycle_e2e import _set_mono_state


@pytest.mark.parametrize("delay", [0.0, 15.0, 51.1, 81.1])
async def test_first_poll_budget(hass, monkeypatch, freezer, delay):
    """The first listener used to add another full interval after a slow setup."""
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    freezer.move_to(AT)
    _set_mono_state(hass)
    _meter(hass)
    entry = MockConfigEntry(
        domain=dcm.DOMAIN,
        data={"model": "epra12eav3", "source_type": "monolithic", "source_sensor": ENTITY},
        options={"power_sensor_entity": METER},
        version=1,
    )
    entry.add_to_hass(hass)
    original = dcm._async_finish_entry_setup
    schedule = DataUpdateCoordinator._schedule_refresh
    intervals = []

    async def delayed(*args):
        freezer.tick(timedelta(seconds=delay))
        await original(*args)

    def capture(coordinator):
        if isinstance(coordinator, dcm.DaikinCycleMLCoordinator):
            intervals.append(coordinator.update_interval.total_seconds())
        return schedule(coordinator)

    monkeypatch.setattr(dcm, "_async_finish_entry_setup", delayed)
    monkeypatch.setattr(DataUpdateCoordinator, "_schedule_refresh", capture)
    assert await hass.config_entries.async_setup(entry.entry_id)
    try:
        coord = entry.runtime_data
        assert intervals[0] == pytest.approx(max(5.0, 30.0 - delay), abs=0.1)
        assert coord.update_interval == timedelta(seconds=30)
        freezer.tick(timedelta(seconds=intervals[0]))
        _meter(hass)
        _set_mono_state(hass)
        await coord.async_refresh()
        assert intervals[-1] == 30
        assert coord._startup_ms["first_poll_delay"] == round(intervals[0] * 1000)
        assert coord._startup_ms["first_listener"] >= coord._startup_ms["first_refresh_done"]
        assert coord._startup_ms["refresh_2"] >= coord._startup_ms["setup_done"]
        assert coord._startup_reports["accumulator_2"] == hass.states.get(ENTITY).last_reported.timestamp()
        assert coord.last_update_success
        assert not coord.data.errors
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)
