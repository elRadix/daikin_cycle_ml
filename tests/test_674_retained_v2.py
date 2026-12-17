"""#674: retained v2 states cannot create additional measured intervals."""
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.binary_sensor import _is_source_stale
from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1, SOURCE_TYPE_AUTO, SOURCE_TYPE_INDIVIDUAL
from custom_components.daikin_cycle_ml.coordinator import _AlertDelivery


@pytest.mark.parametrize("mode", [SOURCE_TYPE_INDIVIDUAL, SOURCE_TYPE_AUTO])
async def test_retained_individual_readings_are_not_new_samples(hass, freezer, mode):
    from custom_components.daikin_cycle_ml.const import (
        ATTR_3WAY_VALVE, ATTR_COP, ATTR_DHW_TANK_TEMP, ATTR_INDOOR_AMBIENT_R1T,
        ATTR_INV_FREQUENCY_RPS, ATTR_LEAVING_WATER_BEFORE_BUH, ATTR_OUTDOOR_AIR_R1T,
        DEFAULT_INDIVIDUAL_PREFIX, V2_STATS_KEY,
    )
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
    from custom_components.daikin_cycle_ml.engine.espaltherma_v2.slug import make_json_key
    from tests.test_v2_flap_recovery_e2e import _full_attrs
    from tests.test_v2_ha_lifecycle_e2e import _make_entry, _patch_platforms, _teardown

    _patch_platforms(hass)
    entry = _make_entry(hass, "retained_v2", mode)
    c = DaikinCycleMLCoordinator(hass, entry)
    c._emit_alert = AsyncMock(return_value=_AlertDelivery(succeeded=True))
    readings = {
        **_full_attrs(), ATTR_BUH_STEP1: True, ATTR_INV_FREQUENCY_RPS: 25, ATTR_DHW_TANK_TEMP: 43.0,
        ATTR_INDOOR_AMBIENT_R1T: 21.0, ATTR_LEAVING_WATER_BEFORE_BUH: 35.0, V2_STATS_KEY: 1.2,
    }
    del readings[ATTR_COP]
    states = {}
    for label, value in readings.items():
        slug = make_json_key("R1T-Outdoor air temp." if label == ATTR_OUTDOOR_AIR_R1T else label)
        binary = isinstance(value, bool) or label == ATTR_3WAY_VALVE
        prefix = ("binary_" if binary else "") + DEFAULT_INDIVIDUAL_PREFIX
        state = ("on" if value is True else "off") if binary else str(value)
        states[label] = (prefix + slug, state)

    async def poll(*labels):
        for label in labels:
            hass.states.async_set(*states[label])
        c.data = await c._async_update_data()
        assert c.data.errors == 0
        return _is_source_stale(c.data, c)

    try:
        assert not await poll(*states)
        assert c._cycle_lwt_count == 1
        assert c.data.electrical_power_w == 1200
        for _ in range(10):
            freezer.tick(30)
            stale = await poll()
            assert c.data.electrical_power_w == (None if stale else 1200)
        assert stale and c.data.retained_individual
        assert c._cycle_lwt_count == 1
        assert c._energy_acc["heating"] == {"th": 0.0, "el": 0.0}
        assert c._buh_total_s == 0
        freezer.tick(30)
        assert not await poll(ATTR_INV_FREQUENCY_RPS)
        assert c._cycle_lwt_count == 1 and c._buh_total_s == 0
        assert c._energy_acc["heating"] == {"th": 0.0, "el": 0.0}
        freezer.tick(30)
        assert not await poll(*states)
        assert c._cycle_lwt_count == 2 and c._buh_total_s == 0
        assert c._energy_acc["heating"] == {"th": 0.0, "el": 0.0}
        # Identical values really reported again are new observations.
        freezer.tick(30)
        assert not await poll(*states)
        assert c._cycle_lwt_count == 3 and c._buh_total_s == 30
        assert c._energy_acc["heating"]["el"] == pytest.approx(0.01, abs=1e-6)
        assert c._energy_acc["heating"]["th"] == pytest.approx(0.044183, abs=1e-5)
        assert not c.data.retained_individual
        freezer.tick(30)
        assert not await poll(ATTR_INV_FREQUENCY_RPS)
        assert c.data.retained_individual
        assert c._cycle_lwt_count == 3 and c._buh_total_s == 30
        # An intermittent poll must not create an extra reading or discard
        # the interval between two complete reports within the age bound.
        freezer.tick(30)
        assert not await poll(*states)
        assert c._cycle_lwt_count == 4 and c._buh_total_s == 90
        assert c._energy_acc["heating"]["el"] == pytest.approx(0.03, abs=1e-6)
        # A long gap without intervening polls also breaks continuity.
        freezer.tick(150)
        assert not await poll(*states)
        assert c._cycle_lwt_count == 5 and c._buh_total_s == 90
        assert c.detector.to_dict()["buh_s"] == 90
        states[ATTR_BUH_STEP1] = (states[ATTR_BUH_STEP1][0], "off")
        states[ATTR_INV_FREQUENCY_RPS] = (states[ATTR_INV_FREQUENCY_RPS][0], "0")
        freezer.tick(30)
        assert not await poll(ATTR_BUH_STEP1, ATTR_INV_FREQUENCY_RPS)
        assert not c.data.retained_individual
        for eid, _ in states.values():
            hass.states.async_set(eid, "unavailable")
        freezer.tick(30)
        await poll()
        assert c._individual_reports is None
        assert c._buh_total_s == 90
        freezer.tick(30)
        assert not await poll(ATTR_OUTDOOR_AIR_R1T)
        assert c.data.retained_individual and c._buh_total_s == 90
    finally:
        await _teardown(hass, entry)
