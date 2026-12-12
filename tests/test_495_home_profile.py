"""#495 PR 5: home profile (Configure -> Home profile) and what it feeds."""
from __future__ import annotations

import json
import pathlib
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import sensor as s_mod
from custom_components.daikin_cycle_ml.const import (
    BUILD_PERIODS,
    DOMAIN,
    HEATING_SYSTEMS,
    HOME_PROFILE_KEYS,
    HOME_TYPES,
    ROOM_SOURCES,
)
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from tests.test_495_heat_loss import _house
from tests.test_508_period_reports_coordinator import _coord

BASE = pathlib.Path(__file__).parents[1] / "custom_components" / "daikin_cycle_ml"
FILES = [BASE / "strings.json", *sorted((BASE / "translations").glob("*.json"))]


@pytest.fixture(autouse=True)
def _no_reload(hass):
    with (
        patch.object(hass.config_entries, "async_reload", new=AsyncMock(return_value=True)),
        patch.object(hass.config_entries, "async_schedule_reload", new=lambda *a, **k: None),
    ):
        yield


async def test_configure_step_saves_the_profile(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": "sensor.x", "model": "epra12eav3"},
                            options={"compressor_rps_threshold": 4})
    entry.add_to_hass(hass)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert "home_profile" in r["menu_options"]
    r = await hass.config_entries.options.async_configure(r["flow_id"], user_input={"next_step_id": "home_profile"})
    assert r["type"] == "form" and r["step_id"] == "home_profile"
    # #596: the opt-in forecast trim advice sits on the same page
    assert {str(k) for k in r["data_schema"].schema} == {*HOME_PROFILE_KEYS, "lwt_trim_forecast"}
    profile = {"floor_area_m2": 210, "home_type": "detached", "build_period": "renovated",
               "heating_system": "underfloor", "screed_thickness_cm": 7, "design_temp_c": -8,
               "ref_indoor_c": 20, "calc_heat_loss_w": 8500, "outdoor_sensor_entity": "sensor.shade",
               "room_source": "combined", "lwt_trim_forecast": "advise",
               "floor_heating_area_m2": 0}                                 # #655: 0 = not set
    r = await hass.config_entries.options.async_configure(r["flow_id"], user_input=profile)
    assert r["type"] == "create_entry"
    assert entry.options["floor_area_m2"] == 210 and entry.options["compressor_rps_threshold"] == 4
    # the form opens again with the saved values
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], user_input={"next_step_id": "home_profile"})
    defaults = {str(k): k.default() for k in r["data_schema"].schema if callable(k.default)}
    # the optional outdoor sensor is shown as a suggestion, never a default
    sugg = {str(k): (k.description or {}).get("suggested_value") for k in r["data_schema"].schema}
    assert defaults == {k: v for k, v in profile.items() if k != "outdoor_sensor_entity"}
    assert sugg["outdoor_sensor_entity"] == "sensor.shade"


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_every_field_and_choice_is_translated(path):
    d = json.loads(path.read_text(encoding="utf-8"))
    step = d["options"]["step"]["home_profile"]
    assert set(step["data"]) == {*HOME_PROFILE_KEYS, "lwt_trim_forecast"} == set(step["data_description"])
    assert "home_profile" in d["options"]["step"]["init"]["menu_options"]
    for key, values in (("home_type", HOME_TYPES), ("build_period", BUILD_PERIODS),
                        ("heating_system", HEATING_SYSTEMS), ("room_source", ROOM_SOURCES),
                        ("lwt_trim_forecast", ("off", "advise", "follow"))):
        assert set(d["selector"][key]["options"]) == set(values)


def test_installer_check():
    assert hl.installer_check({"kw": 7.65}, 8500) == {"calc_w": 8500.0, "measured_w": 7650, "diff_pct": -10.0}
    assert hl.installer_check({"kw": 7.0}, 0) is None
    assert hl.installer_check(None, 8500) is None


def test_no_flow_measurement_is_named():
    days = [(a, {**d, "heat_sh_s": 0, "heat_sh_signed_kwh": None}) for a, d in _house(260.0, 220.0, 0.0)]
    assert hl.fit(days)["reason"] == "no_flow_measurement"
    assert hl.fit([])["reason"] == "too_few_days"


def test_peak_sensor_carries_the_profile_and_installer():
    c = _coord()
    c.options = {"floor_area_m2": 210, "design_temp_c": -8, "ref_indoor_c": 20, "calc_heat_loss_w": 8000,
                 "home_type": "detached", "heating_system": "underfloor"}
    c._heat_loss = hl.fit(_house(260.0, 220.0, 2000.0))
    defs = {x["key"]: x for x in s_mod.SENSOR_DEFS}
    attrs = defs["building_peak_load"]["attr_fn"](None, c)
    assert attrs["installer_calc_w"] == 8000.0
    assert attrs["installer_diff_pct"] == pytest.approx((attrs["kw"] * 1000 - 8000) / 80, abs=0.2)
    assert attrs["profile"]["home_type"] == "detached" and attrs["profile"]["build_period"] is None
    c.options = {}
    attrs = defs["building_peak_load"]["attr_fn"](None, c)
    assert attrs["installer_calc_w"] is None and attrs["design_temp_c"] == -7.0
