"""#1173: the selected composite source owns its availability, not computed kW."""

from __future__ import annotations

import shutil
from unittest.mock import AsyncMock

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN

from custom_components.daikin_cycle_ml.const import (
    ATTR_FLOW_SENSOR,
    SOURCE_TYPE_AUTO,
    SOURCE_TYPE_INDIVIDUAL,
    SOURCE_TYPE_MONOLITHIC,
)
from custom_components.daikin_cycle_ml.sensor import _attrs_thermal_power_live
from tests.test_678_sensor_sources import FLOW, MONOLITHIC, PREFIX
from tests.test_efficiency_native_card import _case, _run, _set
from tests.test_v2_flap_recovery_e2e import _bare, _full_attrs


@pytest.mark.parametrize("configured_source", (SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_AUTO))
@pytest.mark.parametrize("source_state", ("on", STATE_UNAVAILABLE, STATE_UNKNOWN))
async def test_selected_composite_marks_only_its_explicit_unavailability(hass, monkeypatch, configured_source, source_state):
    c = _bare(configured_source)
    c.hass = hass
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.async_check_repairs", AsyncMock())
    hass.states.async_set(
        MONOLITHIC, source_state, {**_full_attrs(), ATTR_FLOW_SENSOR: 0.0},
    )
    hass.states.async_set(
        "sensor.other_unit", STATE_UNKNOWN if source_state == "on" else "on", _full_attrs(),
    )
    snap = await c._async_update_data()

    assert snap.source_entity_ids == (MONOLITHIC,)
    assert snap.hydraulics_source_unavailable is (source_state != "on")
    attrs = _attrs_thermal_power_live(snap, c)
    assert attrs["hydraulics_source_unavailable"] is (source_state != "on")
    assert attrs["input_flow_lmin"] == 0.0  # keep raw input for other consumers


async def test_auto_individual_flow_does_not_inherit_unavailable_composite(hass, monkeypatch):
    c = _bare(SOURCE_TYPE_AUTO)
    c.hass = hass
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.async_check_repairs", AsyncMock())
    c.individual_prefix = PREFIX
    hass.states.async_set(MONOLITHIC, STATE_UNAVAILABLE, {})
    hass.states.async_set(FLOW, "15.0")
    snap = await c._async_update_data()

    assert c._source_resolution["chosen"] == SOURCE_TYPE_INDIVIDUAL
    assert snap.source_entity_ids == (FLOW,)
    attrs = _attrs_thermal_power_live(snap, c)
    assert attrs["hydraulics_source_unavailable"] is False
    assert attrs["input_flow_lmin"] == 15.0


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_card_rejects_cached_flow_only_when_the_selected_source_explicitly_fails():
    def case(flow: float, state: str, unavailable: bool) -> dict:
        value = _case(history={}, config={"target_dt": 5, "min_flow": 11})
        return _set(
            value, "thermal_power_live", state=state,
            input_flow_lmin=flow, input_dt_k=1.91,
            hydraulics_source_unavailable=unavailable,
        )

    out = _run({
        "selected_unavailable_zero": case(0, "2", True),
        "selected_unavailable_low": case(10, "2", True),
        "selected_unavailable_for_estimate": case(15, "2", True),
        "computed_kw_unknown_raw_flow_known": case(10, "unknown", False),
        "raw_zero_available": case(0, "2", False),
    })["cases"]
    for name in ("selected_unavailable_zero", "selected_unavailable_low", "selected_unavailable_for_estimate"):
        assert out[name]["v"]["hydraulics"] == ["info", "h_no_sensor"], name
        assert out[name]["v"]["water"] == ["info", "w_no_data"], name
        assert out[name]["live"]["flow"] is not None, name
        assert all('data-dx="no_flow"' not in tab for tab in out[name]["html"].values()), name
    assert out["computed_kw_unknown_raw_flow_known"]["v"]["hydraulics"] == ["bad", "h_below_min"]
    assert out["raw_zero_available"]["v"]["hydraulics"] == ["bad", "h_no_flow"]
