"""A separate meter needs a current HA report before display or booking."""
import json
from pathlib import Path
from unittest.mock import MagicMock

from freezegun import freeze_time
import pytest

from custom_components.daikin_cycle_ml.binary_sensor import _is_buh_active
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.sensor import (
    _attrs_electrical_power_estimated,
    _attrs_runtime_buh_today_s,
)

FIXTURE = Path(__file__).parent / "fixtures/states/espaltherma_v2_etvx12s23.json"
METER = "sensor.backup_meter"
POWER = {"unit_of_measurement": "W", "device_class": "power"}


@pytest.mark.asyncio
async def test_stale_backup_meter_does_not_count_or_appear_as_current(hass):
    entry = MagicMock()
    source = json.loads(FIXTURE.read_text())
    source_id = source["entity_id"]
    entry.data = {"source_sensor": source_id, "model": "ETVX12S23EJ6V"}
    entry.options = {"buh_power_sensor_entity": METER}  # standalone backup meter
    c = DaikinCycleMLCoordinator(hass, entry)
    frame = {**source["attributes"], "BUH Step1": "OFF", "BUH Step2": "OFF"}

    async def sample():
        hass.states.async_set(source_id, "Online", frame, force_update=True)
        s = await c._async_update_data()
        assert _is_buh_active(s, c) is False
        assert s.last_success_ts == s.last_sample_ts
        return (
            _attrs_runtime_buh_today_s(s, c)["buh_energy_kwh_est"],
            _attrs_electrical_power_estimated(s, c)["buh_meter_w"],
        )

    with freeze_time("2026-12-22 12:00:00", real_asyncio=True) as clock:
        hass.states.async_set(METER, "2400", POWER)
        old_meter = hass.states.get(METER)
        old_changed, old_reported = old_meter.last_changed, old_meter.last_reported
        assert await sample() == (0.0, 2400.0)
        for i in range(1, 11):
            clock.tick(30)
            assert await sample() == (i * 0.02, 2400.0)
        clock.tick(30)
        assert await sample() == (0.20, None)

        # HA reports may get newer without changing the state value.
        hass.states.async_set(METER, "2400", POWER)
        fresh_meter = hass.states.get(METER)
        assert fresh_meter.last_changed == old_changed
        assert fresh_meter.last_reported > old_reported
        assert await sample() == (0.20, 2400.0)  # gap not backfilled
        clock.tick(30)
        assert await sample() == (0.22, 2400.0)

        clock.tick(30)
        hass.states.async_set(METER, "0", POWER)
        assert await sample() == (0.22, 0.0)  # real zero is not unknown
        clock.tick(30)
        hass.states.async_set(METER, "7200", {"unit_of_measurement": "Wh", "device_class": "energy"})
        assert await sample() == (0.22, None)
        clock.tick(30)
        assert hass.states.async_remove(METER)
        assert await sample() == (0.22, None)  # Absent HA State cannot qualify.
        clock.tick(30)
        hass.states.async_set(METER, "2400", POWER)
        assert await sample() == (0.22, 2400.0)  # no booking across invalid input

        # A missing plant source never authorizes energy across the plant gap,
        # but the independent new-enough meter is still displayable.
        clock.tick(30)
        assert hass.states.async_remove(source_id)
        s = await c._async_update_data()
        assert _attrs_electrical_power_estimated(s, c)["buh_meter_w"] == 2400.0
        assert _attrs_runtime_buh_today_s(s, c)["buh_energy_kwh_est"] == 0.22
        clock.tick(30)
        assert await sample() == (0.22, 2400.0)
        clock.tick(30)
        assert await sample() == (0.24, 2400.0)

        # Host clock moves backwards; a future HA meter report isn't fresh.
        clock.move_to("2026-12-22 12:04:59")
        assert await sample() == (0.24, None)

        # A meter configured for both roles cannot independently attest to BUH.
        clock.tick(60)
        c.power_sensor = METER
        hass.states.async_set(METER, "2400", POWER)
        assert await sample() == (0.24, None)
