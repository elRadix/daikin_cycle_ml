"""Beta Energy Dashboard tariff, PV meter and forecast wiring."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.components.energy import websocket_api
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import card_setup, energy_setup, plan_builder, solar_tracker
from custom_components.daikin_cycle_ml.engine import energy_detect as ed
from tests.test_658_energy_detect import HYBRID_GAS, NO_SOLAR, REG


async def test_explicit_fixed_tariff_wins_and_reaches_planner(hass):
    c = SimpleNamespace(energy_setup=ed.detect(NO_SOLAR, REG))
    rows, kind = await plan_builder.prices(hass, c, 1796119200)
    assert c.energy_setup["lines"]["import_price"]["from"] == "energy_dashboard"
    assert kind == "fixed" and rows == [(1796119200, .31)]


def test_explicit_entity_manual_override_and_autodiscovery_order():
    assert ed.detect(HYBRID_GAS, REG)["lines"]["import_price"]["entity"] == "sensor.import_price"
    assert ed.detect(None, REG)["lines"]["import_price"]["status"] == "missing"
    override = {"energy_import_price": "sensor.actual_tariff"}
    line = ed.detect(NO_SOLAR, REG, overrides=override)["lines"]["import_price"]
    assert line["entity"] == "sensor.actual_tariff" and line["from"] == "user"


def _prefs(*groups):
    return {"energy_sources": [
        {"type": "solar", "stat_energy_from": f"sensor.pv_{i}", "config_entry_solar_forecast": list(ids)}
        for i, ids in enumerate(groups)
    ], "device_consumption": [{"stat_consumption": "sensor.hp"}]}


@pytest.mark.parametrize(("groups", "entry_ids", "call_ids", "wh"), [
    ((("home",), ("home",)), ["home"], [], []),
    ((("home",), ("annex",)), ["home", "annex"], ["home", "annex"], [2200]),
])
async def test_planner_sums_distinct_forecasts_without_guessing_shared_scope(hass, monkeypatch, groups, entry_ids, call_ids, wh):
    provider = AsyncMock(side_effect=lambda _, eid: {"wh_hours": {
        "2026-12-01T10:00:00+00:00": {"home": 1500, "annex": 700}[eid]}})
    monkeypatch.setattr(websocket_api, "async_get_energy_platforms", AsyncMock(return_value={"pv": provider}))
    for entry_id in entry_ids:
        MockConfigEntry(domain="pv", entry_id=entry_id,
                        data={"latitude": 53.1, "longitude": 6.0}).add_to_hass(hass)
    c = SimpleNamespace(energy_setup=ed.detect(_prefs(*groups), []))
    got = await plan_builder.solar(hass, c)
    assert c.energy_setup["lines"]["solar"]["forecast_entries"] == entry_ids
    assert [args[1] for args, _ in provider.await_args_list] == call_ids
    assert list(got.values()) == wh


@pytest.mark.parametrize(("groups", "opts", "meters", "forecast"), [
    ((("home",),), {}, ["sensor.pv_0"], ["home"]),
    ((), {"energy_solar": "sensor.replacement"}, ["sensor.replacement"], []),
    ((("home",),), {"energy_solar": "sensor.replacement"}, ["sensor.replacement"], ["home"]),
    ((("home",),), {"energy_solar": "sensor.replacement", "energy_not_used": ["solar"]}, [], []),
])
def test_solar_setup_and_live_tracker_use_same_override(groups, opts, meters, forecast):
    c = SimpleNamespace(energy_setup=ed.detect(_prefs(*groups), [], overrides=opts,
                                               heat_pump_entities=["sensor.hp"]))
    actual = solar_tracker.meters(None, c)
    assert actual["solar"] == meters
    assert solar_tracker.reason(actual) == (None if meters else "no_solar")
    assert c.energy_setup["lines"]["solar"].get("forecast_entries", []) == forecast
    assert card_setup.energy_check(c, "solar")["value"] == (meters[0] if meters else None)

async def test_adapter_ignores_duplicates_even_for_raw_pref_input(hass, monkeypatch):
    provider = AsyncMock(return_value={"wh_hours": {"2026-12-01T10:00:00+00:00": 1500}})
    monkeypatch.setattr(websocket_api, "async_get_energy_platforms", AsyncMock(return_value={"pv": provider}))
    MockConfigEntry(domain="pv", entry_id="home").add_to_hass(hass)
    forecasts = await energy_setup.async_solar_forecast(hass, ["home", "home"])
    assert forecasts == {"2026-12-01T10:00:00+00:00": 1500}
    assert provider.await_count == 1
