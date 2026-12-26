"""#658: energy auto-detect from the Energy dashboard, known integrations,
Home Assistant itself and the model code.

The four setups below follow the Energy dashboard's stored shape (Home
Assistant's ``energy/data.py`` TypedDicts) and the providers' documented
price-list attributes: no solar, solar only, solar + battery + dynamic
prices, and a hybrid with gas.
"""
from __future__ import annotations

from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import energy_setup as es
from custom_components.daikin_cycle_ml.engine import energy_detect as ed
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_574_blueprint_support import _setup

NORDPOOL_ATTRS = {"raw_today": [{"start": "2026-12-12T00:00:00+01:00", "end": "2026-12-12T01:00:00+01:00",
                                 "value": 0.21},
                                {"start": "2026-12-12T01:00:00+01:00", "end": "2026-12-12T02:00:00+01:00",
                                 "value": 0.19}],
                  "raw_tomorrow": []}

NO_SOLAR = {"energy_sources": [{"type": "grid", "flow_from": [
    {"stat_energy_from": "sensor.p1_import", "stat_cost": None, "entity_energy_price": None,
     "number_energy_price": 0.31}], "flow_to": [], "cost_adjustment_day": 0}],
    "device_consumption": []}
SOLAR_ONLY = {"energy_sources": [
    {"type": "grid", "flow_from": [{"stat_energy_from": "sensor.p1_import", "stat_cost": None,
                                    "entity_energy_price": None, "number_energy_price": 0.31}],
     "flow_to": [{"stat_energy_to": "sensor.p1_export", "stat_compensation": None,
                  "entity_energy_price": None, "number_energy_price": 0.05}], "cost_adjustment_day": 0},
    {"type": "solar", "stat_energy_from": "sensor.pv_energy", "config_entry_solar_forecast": ["fc1"]}],
    "device_consumption": [{"stat_consumption": "sensor.hp_energy"}]}
FULL = {"energy_sources": [
    {"type": "grid", "stat_energy_from": "sensor.p1_import", "stat_energy_to": "sensor.p1_export",
     "stat_cost": None, "entity_energy_price": "sensor.nordpool_kwh_be", "number_energy_price": None,
     "stat_compensation": None, "entity_energy_price_export": None, "number_energy_price_export": None,
     "cost_adjustment_day": 0},
    {"type": "solar", "stat_energy_from": "sensor.pv_energy", "config_entry_solar_forecast": None},
    {"type": "battery", "stat_energy_from": "sensor.bat_out", "stat_energy_to": "sensor.bat_in",
     "capacity": 10.0}],
    "device_consumption": []}
HYBRID_GAS = {"energy_sources": [
    {"type": "grid", "flow_from": [{"stat_energy_from": "sensor.p1_import", "stat_cost": None,
                                    "entity_energy_price": "sensor.import_price", "number_energy_price": None}],
     "flow_to": [], "cost_adjustment_day": 0},
    {"type": "gas", "stat_energy_from": "sensor.gas_m3", "stat_cost": None, "entity_energy_price": None,
     "number_energy_price": 1.15}],
    "device_consumption": []}
REG = [
    {"entity_id": "sensor.nordpool_kwh_be", "platform": "nordpool", "device_id": None},
    {"entity_id": "sensor.bat_out", "platform": "solaredge", "device_id": "dev_bat"},
    {"entity_id": "sensor.bat_soc", "platform": "solaredge", "device_id": "dev_bat", "device_class": "battery"},
    {"entity_id": "sensor.p1_current_average_demand", "platform": "dsmr", "device_id": "p1"},
    {"entity_id": "weather.home", "platform": "met", "device_id": None},
]


def test_tank_volume_from_the_model_code() -> None:
    assert ed.tank_litres("ETVX16S18E6V") == 180
    assert ed.tank_litres("EHVZ08S23E6V") == 230
    assert ed.tank_litres("EKHWS200B3V3") == 200
    assert ed.tank_litres("ekhwp300b") == 300
    assert ed.tank_litres("EPRA12EAV3") is None
    assert ed.tank_litres(None) is None


def test_no_solar() -> None:
    res = ed.detect(NO_SOLAR, [], model="EPRA12EAV3")
    ln = res["lines"]
    assert ln["solar"]["status"] == "missing" and ln["grid"]["imports"] == ["sensor.p1_import"]
    assert ln["import_price"] == {"status": "found", "from": "energy_dashboard", "number": 0.31, "kind": "fixed"}
    assert ln["export_price"]["status"] == "not_used"            # no export, no solar
    assert ln["battery"]["status"] == "not_used" and ln["gas"]["status"] == "not_used"
    assert ln["weather"]["status"] == "missing" and ln["tank"]["status"] == "missing"
    assert set(res["missing"]) == {"solar", "weather", "tank"}


def test_solar_only() -> None:
    res = ed.detect(SOLAR_ONLY, REG[3:], model="ETVX16S18E6V", heat_pump_entities=["sensor.hp_energy"])
    ln = res["lines"]
    assert ln["solar"] == {"status": "found", "from": "energy_dashboard", "entities": ["sensor.pv_energy"],
                           "forecast_entries": ["fc1"]}
    assert ln["export_price"] == {"status": "found", "from": "energy_dashboard", "kind": "fixed", "number": 0.05}
    assert ln["p1_peak"]["entity"] == "sensor.p1_current_average_demand"
    assert ln["weather"]["entity"] == "weather.home"
    assert ln["tank"] == {"status": "found", "from": "model_code", "litres": 180, "estimated": True}
    assert ln["heat_pump_meter"]["entity"] == "sensor.hp_energy"
    assert res["missing"] == []


def test_solar_battery_dynamic_prices() -> None:
    res = ed.detect(FULL, REG)
    ln = res["lines"]
    assert ln["import_price"] == {"status": "found", "from": "energy_dashboard",
                                  "entity": "sensor.nordpool_kwh_be", "kind": "dynamic", "provider": "Nord Pool"}
    assert ln["battery"] == {"status": "found", "from": "energy_dashboard", "meters": ["sensor.bat_in", "sensor.bat_out"],
                             "soc": "sensor.bat_soc", "capacity_kwh": 10.0, "soc_from": "device",
                             "ins": ["sensor.bat_in"], "outs": ["sensor.bat_out"]}       # #641: kept apart
    assert ln["export_price"]["status"] == "missing"             # exports, no price: ask
    assert "forecast_entries" not in ln["solar"]
    # A preview must not nominate a billing source when the dashboard has none
    res = ed.detect(NO_SOLAR | {"energy_sources": [{"type": "grid", "flow_from": [], "flow_to": [],
                                                    "cost_adjustment_day": 0}]}, REG)
    assert res["lines"]["import_price"]["status"] == "missing"
    assert res["lines"]["grid"]["status"] == "missing"


def test_hybrid_with_gas_and_overrides() -> None:
    res = ed.detect(HYBRID_GAS, [])
    ln = res["lines"]
    assert ln["gas"] == {"status": "found", "from": "energy_dashboard", "meter": "sensor.gas_m3",
                         "price": {"number": 1.15}}
    assert ln["import_price"] == {"status": "found", "from": "energy_dashboard", "entity": "sensor.import_price",
                                  "kind": "entity"}
    ov = {"energy_tank": 230, "energy_weather": "weather.knmi", "energy_not_used": ["solar"], "energy_gas": ""}
    ln = ed.detect(HYBRID_GAS, [], overrides=ov)["lines"]
    assert ln["tank"] == {"status": "override", "from": "user", "litres": 230}
    assert ln["weather"] == {"status": "override", "from": "user", "entity": "weather.knmi"}
    assert ln["solar"] == {"status": "not_used", "from": "user"}
    assert ln["gas"]["status"] == "found"
    assert ed.detect(None, [])["found"] == 0


def test_price_adapters() -> None:
    rows = ed.hourly_prices("nordpool", NORDPOOL_ATTRS)
    assert [p for _t, p in rows] == [0.21, 0.19] and rows[1][0] - rows[0][0] == 3600
    zp = {"forecast": [{"datetime": "2026-12-12T10:00:00.000000Z", "electricity_price": 2750000},
                       {"datetime": "bad", "electricity_price": 1}, "x", {"datetime": 1}]}
    assert [p for _t, p in ed.hourly_prices("zonneplan_one", zp)] == [0.275]   # 1e-7 EUR units
    generic = {"data": [{"start_time": 1_800_000_000_000, "price": "0.3"}, {"start": None, "value": "x"}],
               "other": 5}
    assert ed.hourly_prices("unknown", generic) == [(1_800_000_000.0, 0.3)]
    assert ed._ts(1_800_000_000) == 1_800_000_000.0 and ed._ts(object()) is None
    from datetime import UTC, datetime
    assert ed._ts(datetime(2026, 1, 1, tzinfo=UTC)) == datetime(2026, 1, 1, tzinfo=UTC).timestamp()
    assert ed.battery_soc(REG, ["sensor.nothing"]) is None


# ---------- Home Assistant ----------

async def test_scan_on_a_real_setup(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    from homeassistant.components.energy.data import async_get_manager
    entry = await _setup(hass)
    coord = entry.runtime_data
    res = coord.energy_setup
    assert res["energy_dashboard"] is False and res["lines"]["solar"]["status"] == "missing"
    assert res["home"]["time_zone"] == hass.config.time_zone
    MockConfigEntry(domain="forecast_solar", entry_id="fc1").add_to_hass(hass)
    reg = er.async_get(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("np", "1")})
    reg.async_get_or_create("sensor", "nordpool", "np1", suggested_object_id="nordpool_kwh_be", device_id=dev.id)
    hass.states.async_set("sensor.nordpool_kwh_be", "0.2", NORDPOOL_ATTRS)
    manager = await async_get_manager(hass)
    await manager.async_update(SOLAR_ONLY)                        # the dashboard changed: re-scanned
    await hass.async_block_till_done()
    res = coord.energy_setup
    assert res["energy_dashboard"] is True and res["lines"]["solar"]["status"] == "found"
    assert res["lines"]["solar"]["forecast"] == ["forecast_solar"]
    from custom_components.daikin_cycle_ml.diagnostics import async_get_config_entry_diagnostics
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["energy_setup"]["lines"]["grid"]["status"] == "found"
    # after unload the listener does nothing
    assert await hass.config_entries.async_unload(entry.entry_id)
    coord.energy_setup = None
    await manager.async_update(NO_SOLAR)
    await hass.async_block_till_done()
    assert coord.energy_setup is None


async def test_solar_forecast_platform(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    from homeassistant.components.energy import websocket_api
    from homeassistant.exceptions import HomeAssistantError
    MockConfigEntry(domain="forecast_solar", entry_id="fc1").add_to_hass(hass)
    MockConfigEntry(domain="solcast", entry_id="fc2").add_to_hass(hass)
    MockConfigEntry(domain="other", entry_id="fc3").add_to_hass(hass)

    async def fs(hass: HomeAssistant, eid: str) -> dict[str, Any]:
        return {"wh_hours": {"2026-12-12T11:00:00+00:00": 300, "2026-12-12T10:00:00+00:00": 100}}

    async def sc(hass: HomeAssistant, eid: str) -> dict[str, Any]:
        raise HomeAssistantError("down")

    async def platforms(hass: HomeAssistant) -> dict[str, Any]:
        return {"forecast_solar": fs, "solcast": sc}

    monkeypatch.setattr(websocket_api, "async_get_energy_platforms", platforms)
    out = await es.async_solar_forecast(hass, ["fc1", "fc2", "fc3", "gone"])
    assert out == {"2026-12-12T10:00:00+00:00": 100.0, "2026-12-12T11:00:00+00:00": 300.0}


def test_summary_lines() -> None:
    res = ed.detect(FULL, REG, overrides={"energy_tank": 200})
    text = ed.summary(res)
    assert "✓ import_price: sensor.nordpool_kwh_be (Nord Pool)" in text
    assert "✓ grid: sensor.p1_import" in text and "✓ tank: 200" in text
    assert "! export_price" in text and "– gas" in text
    assert ed.summary(None) == "-"


async def test_configure_energy_step(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow

    entry = await _setup(hass)
    # other suites replace OptionsFlow.config_entry on the class: pin it (AGENTS.md v87.0)
    monkeypatch.setattr(DaikinCycleMLOptionsFlow, "config_entry", property(lambda self: entry), raising=False)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    res = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "energy"})
    assert res["step_id"] == "energy" and "! solar" in res["description_placeholders"]["found"]
    # #1707: no fixed tariff must not append a literal escape or a blank line.
    found = res["description_placeholders"]["found"]
    assert found == ed.summary(entry.runtime_data.energy_setup)
    assert found.splitlines()[-1] == "– heat_pump_meter"
    res = await hass.config_entries.options.async_configure(res["flow_id"], {
        "energy_tank": 180, "energy_weather": "weather.home", "energy_not_used": ["gas"]})
    assert res["type"] == "create_entry"
    opts = entry.options
    assert opts["energy_tank"] == 180 and opts["energy_not_used"] == ["gas"] and opts["energy_solar"] is None
    assert opts["solar_share"] == "proportional"                     # #641: the honest default
    assert opts["battery_target_soc"] == 100 and opts["battery_target_hour"] is None   # #641: full, as early as possible
    assert opts["price_factor"] == 1.0 and opts["price_adder"] == 0.0     # #643: the sensor is the price you pay
    assert opts["plan_preheat_k"] == 1.0 and opts["plan_coast_k"] == 0.5   # #672: today's house plan band
    await es.async_refresh(hass, entry.runtime_data)      # the reload after saving (mocked in tests) scans again
    assert entry.runtime_data.energy_setup["lines"]["tank"]["status"] == "override"


async def test_setup_goes_on_when_the_scan_fails(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    from homeassistant.exceptions import HomeAssistantError

    async def boom(hass: HomeAssistant, coordinator: Any) -> Any:
        raise HomeAssistantError("energy store unreadable")

    monkeypatch.setattr(es, "async_setup_energy", boom)
    entry = await _setup(hass)
    assert entry.runtime_data.energy_setup is None


def test_odd_preferences() -> None:
    prefs = {"energy_sources": [{"type": "water", "stat_energy_from": "sensor.water"},
                                {"type": "solar", "stat_energy_from": None},
                                {"type": "battery", "stat_energy_from": "sensor.bat_out", "stat_energy_to": None}]}
    reg = [{"entity_id": "sensor.bat_out", "device_id": "d"},
           {"entity_id": "sensor.bat_power", "device_id": "d", "device_class": "power"},
           {"entity_id": "binary_sensor.bat_low", "device_id": "d", "device_class": "battery"}]
    ln = ed.detect(prefs, reg)["lines"]
    assert ln["solar"]["status"] == "missing"
    assert ln["battery"]["meters"] == ["sensor.bat_out"] and "soc" not in ln["battery"]
    assert ed.p1_peak([{"entity_id": "sensor.p1_voltage", "platform": "dsmr"}]) is None


async def test_scan_skips_missing_states_and_entries(hass: HomeAssistant) -> None:
    from homeassistant.components.energy.data import async_get_manager
    entry = await _setup(hass)
    er.async_get(hass).async_get_or_create("sensor", "tibber", "t1", suggested_object_id="tibber_price")
    manager = await async_get_manager(hass)
    await manager.async_update({"energy_sources": [
        {"type": "solar", "stat_energy_from": "sensor.pv", "config_entry_solar_forecast": ["gone"]}],
        "device_consumption": []})
    await hass.async_block_till_done()
    res = entry.runtime_data.energy_setup
    assert res["lines"]["solar"]["status"] == "found" and "forecast" not in res["lines"]["solar"]
    assert res["lines"]["import_price"]["status"] == "missing"   # no state: no price list
