"""Freshness from the actual source, not a recently polled unrelated entity."""
import time

import pytest

from custom_components.daikin_cycle_ml.coordinator import latest_source_report
from custom_components.daikin_cycle_ml.const import (
    ATTR_INLET_WATER_R4T, ATTR_INV_FREQUENCY_RPS, ATTR_LW_SETPOINT, V2_STATS_HEAT_KEY, V2_STATS_KEY, V2_STATS_KEY_TYPO,
)
from custom_components.daikin_cycle_ml.engine.espaltherma_v2.slug import make_json_key
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_697_cop_sample_regressions import ATTRS, _coord, _snap
from tests.test_v2_flap_recovery_e2e import _bare, _full_attrs


@pytest.mark.parametrize(("split_age", "mono_age", "paired", "mono_state", "chosen", "power"), [
    (600, 0, True, "on", "monolithic", False),
    (-1, 0, True, "on", "monolithic", False),
    (600, 0, False, "on", "individual", False),
    (600, 0, True, "unavailable", "individual", False),
    (0, 3600, True, "on", "individual", False),
    (0, 0, True, "on", "individual", True),
])
async def test_auto_freshness(hass, split_age, mono_age, paired, mono_state, chosen, power):
    c = _bare()
    c.hass = hass
    c._same_telemetry_device = lambda _: paired
    now = float(int(time.time()))
    attrs = {**_full_attrs(), ATTR_INV_FREQUENCY_RPS: 26}
    for label, value in attrs.items():
        hass.states.async_set(
            c.individual_prefix + make_json_key(label), str(value), timestamp=now - split_age,
        )
    hass.states.async_set(c.source_entity, mono_state, {
        **attrs, V2_STATS_HEAT_KEY: 6.0, V2_STATS_KEY: 1.0, V2_STATS_KEY_TYPO: 1.0,
        "Stats: Defrosts today": 4,
    }, timestamp=now - mono_age)
    choice = c._resolve_auto_source(now)
    assert choice.chosen == chosen
    if chosen == "individual":
        assert (V2_STATS_HEAT_KEY in choice.ind_attrs) is power
        assert (V2_STATS_KEY in choice.ind_attrs) is power
        assert (V2_STATS_KEY_TYPO in choice.ind_attrs) is power
        if paired:
            assert choice.ind_attrs["Stats: Defrosts today"] == 4


@pytest.mark.parametrize(("mono_age", "mono_state", "split_age", "missing", "paired", "chosen"), [
    (600, "on", 0, ATTR_LW_SETPOINT, True, "individual"),
    (-1, "on", 0, ATTR_LW_SETPOINT, True, "individual"),
    (0, "unavailable", 0, ATTR_LW_SETPOINT, True, "individual"),
    (600, "on", 0, ATTR_LW_SETPOINT, False, "monolithic"),
    (600, "on", 600, ATTR_LW_SETPOINT, True, "monolithic"),
    (600, "on", 0, ATTR_INLET_WATER_R4T, True, "monolithic"),
    (0, "on", 0, ATTR_LW_SETPOINT, True, "monolithic"),
])
async def test_auto_stale_composite_does_not_win_on_coverage(
    hass, mono_age, mono_state, split_age, missing, paired, chosen,
):
    c = _bare()
    c.hass = hass
    c._same_telemetry_device = lambda _: paired
    now = float(int(time.time()))
    attrs = {**_full_attrs(), ATTR_INV_FREQUENCY_RPS: 26}
    assert missing in attrs
    for label, value in attrs.items():
        if label != missing:
            hass.states.async_set(
                c.individual_prefix + make_json_key(label), str(value), timestamp=now - split_age,
            )
    hass.states.async_set(c.source_entity, mono_state, {
        **attrs, V2_STATS_HEAT_KEY: 6.0,
    }, timestamp=now - mono_age)
    choice = c._resolve_auto_source(now)
    assert choice.chosen == chosen
    if chosen == "individual":
        assert missing not in choice.ind_attrs
        assert V2_STATS_HEAT_KEY not in choice.ind_attrs


async def test_external_cop_uses_its_own_report_for_history_and_cycle(hass):
    db = CycleDB(":memory:")
    try:
        await db.async_initialize()
        c = _coord(db)
        c.hass = hass
        c.cop_sensor_entity = "sensor.test_cop"
        c.indoor_temp_entity = None
        c._read_power_w = lambda: 1000.0
        c._cycle_lwt_sum = c._cycle_lwt_count = 0
        c._cycle_cop_w_sum = c._cycle_cop_sq_w_sum = c._cycle_cop_weight_sum = c._cycle_cop_count = 0
        start = float(int(time.time())) - 2000
        for i, (age, count) in enumerate(((3600, 0), (-1, 0), (0, 1), (0, 2))):
            now = start + i * 301
            hass.states.async_set(c.cop_sensor_entity, "3", timestamp=now - age)
            report = latest_source_report(hass.states, (c.cop_sensor_entity,))
            snap = _snap(now, cop=3, cop_source="cop_sensor", cop_sensor_report_ts=report)
            await c._maybe_collect_cop_sample(now, snap)
            c._accumulate_cycle_samples(ATTRS, snap=snap)
            assert await db.async_count_cop_samples() == c._cycle_cop_count == count
        assert c._cycle_lwt_count == 4
    finally:
        await db.async_close()
