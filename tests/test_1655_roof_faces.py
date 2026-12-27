"""One solar meter with a forecast per roof face (#1655), and three services for the same panels (#1472)."""
from datetime import UTC, datetime
from types import SimpleNamespace as NS

import pytest
from homeassistant.components.energy import websocket_api

from custom_components.daikin_cycle_ml import energy_setup, plan_builder
from custom_components.daikin_cycle_ml.engine import energy_detect as ed
from tests.test_652_plan_builder import NOON
from tests.test_782_energy_setup_regressions import _prefs
from tests.test_901_pv_forecast_cache import _iso

H = 3600.0
EAST, WEST = {"azimuth": 90, "declination": 35}, {"azimuth": 270, "declination": 35}


def entry(options, domain="forecast_solar", planes=()):
    return NS(domain=domain, disabled_by=None, modified_at=datetime(2026, 12, 1, tzinfo=UTC), data={"latitude": 53.1, "longitude": 6.0}, options=options, subentries={str(i): NS(data=row) for i, row in enumerate(planes)})


def home(entries):
    return NS(config_entries=NS(async_get_entry=entries.get))


def ambiguous(groups, entries):
    prefs = _prefs(*groups)
    return ed.from_preferences(prefs, energy_setup._faces(home(entries), prefs))["forecast_scope_ambiguous"]


HOUSES = {"house_e": entry(EAST), "house_w": entry(WEST), "garage_e": entry(EAST), "garage_w": entry(WEST)}
TWO_INVERTERS = (("house_e", "house_w"), ("garage_e", "garage_w"))


async def test_two_inverters_with_an_east_and_a_west_roof_are_added(monkeypatch):
    watts = dict(house_e=900, house_w=300, garage_e=200, garage_w=100)

    async def provider(_, eid):
        return {"wh_hours": {_iso(NOON): watts[eid], _iso(NOON + H): watts[eid]}}

    async def platforms(_):
        return {"forecast_solar": provider}

    monkeypatch.setattr(websocket_api, "async_get_energy_platforms", platforms)
    hass, prefs = home(HOUSES), _prefs(*TWO_INVERTERS)
    found = ed.detect(prefs, [], faces=energy_setup._faces(hass, prefs))
    assert found["lines"]["solar"].get("forecast_scope_ambiguous") is None
    assert (await plan_builder.solar(hass, NS(energy_setup=found)))[NOON] == 1500


def test_planes_kept_as_subentries_count_as_well():
    entries = {"a": entry({}, planes=(EAST, WEST)), "b": entry({}, planes=({"azimuth": 180, "declination": 20},))}
    assert not ambiguous((("a", "b"),), entries)
    entries["b"] = entry({}, planes=(WEST,))
    assert ambiguous((("a", "b"),), entries)


@pytest.mark.parametrize(("groups", "entries"), [
    # Three services that each forecast the same panels (#1472).
    ((("a", "b", "c"),), {"a": entry(EAST), "b": entry(WEST, "open_meteo_solar_forecast"), "c": entry({}, "solcast_solar")}),
    ((("a", "b"),), {"a": entry(EAST), "b": entry({**EAST, "modules_power": 4000})}),     # the same face twice
    ((("a", "b"),), {"a": entry({**EAST, "azimuth": 0}), "b": entry({**EAST, "azimuth": 360})}),
    ((("a", "b"),), {"a": entry(EAST), "b": entry({"azimuth": "west", "declination": 35})}),     # direction unknown
    ((("a", "b"),), {"a": entry(EAST)}),                                                   # a removed forecast
    ((("a", "b"), ("b",)), {"a": entry(EAST), "b": entry(WEST)}),                          # one forecast for two meters
    ((("a", "b"), ()), {"a": entry(EAST), "b": entry(WEST)}),                              # a meter without a forecast
])
def test_forecasts_that_can_overlap_or_miss_panels_are_not_added(groups, entries):
    assert ambiguous(groups, entries)


async def test_the_real_forecast_solar_entries_are_read(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    rows = [MockConfigEntry(domain="forecast_solar", options=options) for options in (EAST, WEST)]
    for row in rows:
        row.add_to_hass(hass)
    ids = tuple(row.entry_id for row in rows)
    faces = energy_setup._faces(hass, _prefs(ids))
    assert faces == {ids[0]: ("forecast_solar", {(90.0, 35.0)}), ids[1]: ("forecast_solar", {(270.0, 35.0)})}


def test_the_energy_screen_shows_every_meter():
    prefs = _prefs(*TWO_INVERTERS)
    prefs["energy_sources"].append({"type": "grid", "flow_from": [
        {"stat_energy_from": "sensor.tariff_1"}, {"stat_energy_from": "sensor.tariff_2"}], "flow_to": []})
    text = ed.summary(ed.detect(prefs, []))
    assert "✓ solar: sensor.pv_0, sensor.pv_1\n" in text and "✓ grid: sensor.tariff_1, sensor.tariff_2\n" in text
