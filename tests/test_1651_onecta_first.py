"""#1651: without P1/P2, the only Onecta unit is connected by itself, ESPAltherma v2 is its backup."""
from __future__ import annotations

import time
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml import native_autoconnect
from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml import native_self_check as check
from custom_components.daikin_cycle_ml.native_profiles import ORDER, SUN, priority
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import Route, observe
from custom_components.daikin_cycle_ml.native_unit import Follow, is_esp_setpoint, setpoint
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1561_auto_and_model import other_source, runtime, saved
from tests.test_1561_p1p2_only import bridge_only


GATEWAY = "60555ce9-f7e3-417e-90d0-c7626f7a8aee"


def onecta(hass, gateway=GATEWAY):
    """One Daikin heat pump as Daikin Onecta 6.2 registers it (taken from a live EPRA12EAV3):
    the unit with its main-zone entities, the tank as a child device of the unit."""
    config, unit = _device(hass, "daikin_onecta", gateway)
    devices = dr.async_get(hass)
    tank = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("daikin_onecta", f"{gateway}_domesticHotWaterTank")},
                                       via_device=("daikin_onecta", gateway))
    zone = f"{gateway}_climateControlMainZone"
    climate = _role(hass, (config, unit), "climate", f"{zone}_leavingWaterOffset", "leaving_water_offset", state="heat")
    return (config, unit), climate, tank


def esp_only(hass, s):
    """ESPAltherma 2.0 readings with their own unique IDs ("<prefix>_<label key>"), and no P1/P2 bridge."""
    registry = er.async_get(hass)
    for row in list(registry.entities.values()):
        if row.unique_id.startswith("P1P2MQTT_"):
            registry.async_remove(row.entity_id)
    esp = s.device("ESPAltherma", "ESP32")
    s.setpoint = s.role(esp, "sensor", "espaltherma_lw_setpoint_main", "espaltherma_lw_setpoint_main", "31.0",
                        unit_of_measurement="°C")
    s.powerful = s.role(esp, "binary_sensor", "espaltherma_powerful_dhw_operation_onoff",
                        "espaltherma_powerful_dhw_operation_onoff", "off")
    return s


def test_onecta_comes_first_and_espaltherma_is_its_backup():
    assert ORDER.default == "p1p2,onecta,espaltherma_v2"
    assert priority({})[1:] == ["onecta", "espaltherma_v2"]


async def site(hass, monkeypatch):
    """One heat pump with Onecta and ESPAltherma, no P1/P2: DCM reads ESPAltherma."""
    s = esp_only(hass, await other_source(hass, monkeypatch, "31.0"))
    (config, s.unit), s.climate, s.tank_device = onecta(hass)
    zone = f"{GATEWAY}_climateControlMainZone"
    s.offset = _role(hass, (config, s.unit), "number", f"{zone}_leavingWaterOffset", "leaving_water_offset",
                     state="0", min=-10, max=10, step=1)
    _role(hass, (config, s.unit), "sensor", f"{zone}_setpointMode", "setpointmode", state="weather_dependent")
    s.tank = _role(hass, (config, s.tank_device), "water_heater", f"{GATEWAY}_domesticHotWaterTank", None,
                   state="heat_pump", operation_list=["off", "heat_pump", "performance"], supported_features=2)
    s.route = Route("onecta", "offset", (s.offset,), (s.setpoint,), "", "b", True)
    return s


async def test_the_only_onecta_unit_is_connected_by_itself(hass, monkeypatch):
    s = await site(hass, monkeypatch)
    assert native_autoconnect.onecta_unit(hass) == s.unit.id
    assert s.unit.id in native_autoconnect.known_devices(hass, s.entry, {})
    assert await native_autoconnect.connect(runtime(hass, s))
    links = await saved(hass, s.entry)
    # Heating on/off, the water offset and hot water: each with ESPAltherma's reading of the unit.
    expected = {"onecta-space_heating": (s.climate, s.bit), "onecta-heating_offset": (s.offset, s.setpoint),
                "onecta-hot_water_boost": (s.tank, s.powerful)}
    assert {key: (links[key]["target"], links[key]["feedback"]) for key in expected} == expected
    assert all(links[key]["auto"] for key in expected)


async def test_two_onecta_units_leave_the_choice_to_the_user(hass, monkeypatch):
    s = await site(hass, monkeypatch)
    onecta(hass, "second-gateway")
    assert native_autoconnect.onecta_unit(hass) is None
    await native_autoconnect.connect(runtime(hass, s))
    assert not any(key.startswith("onecta-") for key in await saved(hass, s.entry))


async def test_a_control_outside_the_unit_leaves_the_choice_to_the_user(hass):
    onecta(hass)
    _role(hass, _device(hass, "daikin_onecta", "elsewhere"), "water_heater", "elsewhere_domesticHotWaterTank", None,
          state="heat_pump")
    assert native_autoconnect.onecta_unit(hass) is None


async def test_a_unit_with_only_a_tank_counts(hass):
    config, device = _device(hass, "daikin_onecta", "water_only")
    _role(hass, (config, device), "water_heater", "water_only_domesticHotWaterTank", None, state="heat_pump")
    assert native_autoconnect.onecta_unit(hass) == device.id


async def test_without_onecta_nothing_changes(hass):
    assert native_autoconnect.onecta_unit(hass) is None


async def test_without_its_own_source_dcm_knows_no_device(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import blueprint_support

    onecta(hass)
    monkeypatch.setattr(blueprint_support, "installation_source_identity", lambda hass, entry: None)
    assert native_autoconnect.known_devices(hass, object(), {}) == set()


# Without P1/P2, ESPAltherma's own water setpoint confirms an Onecta offset.

async def test_espaltherma_confirms_the_onecta_offset(hass, monkeypatch):
    s = await site(hass, monkeypatch)
    assert np.feedback_for(hass, "onecta", "heating_offset", s.offset) == s.setpoint
    # The reading is the water setpoint: the value reported is the offset that was set.
    assert observe(hass, s.route, time.time())[0] == (0.0,)
    hass.states.async_set(s.offset, "1", {"min": -10, "max": 10, "step": 1})
    assert observe(hass, s.route, time.time())[0] == (1.0,)
    hass.states.async_set(s.setpoint, "unknown", {"unit_of_measurement": "°C"})
    with pytest.raises(Blocked):
        observe(hass, s.route, time.time())
    with pytest.raises(Blocked):                                  # only after a review
        observe(hass, replace(s.route, reviewed=False), time.time())


async def test_the_water_setpoint_has_to_move_with_the_offset(hass, monkeypatch):
    s = await site(hass, monkeypatch)
    adapter = NS(name=SUN, standalone=True, hass=hass, owner=NS(field=NS(sources={}, pins={})))
    assert check.confirms(adapter, s.route)
    assert not check.confirms(adapter, replace(s.route, backend="p1p2"))
    follow, now = Follow(), time.time()
    assert follow.check(hass, SUN, s.setpoint, 0.0, now)[1:] == (0.0, 31.0)
    hass.states.async_set(s.setpoint, "32.0", {"unit_of_measurement": "°C"})
    assert follow.check(hass, SUN, s.setpoint, 1.0, time.time())[1:] == (1.0, 32.0)
    with pytest.raises(Blocked, match="unit_not_following"):        # +1 again, the water stays
        follow.check(hass, SUN, s.setpoint, 2.0, time.time())


def test_only_the_main_zone_setpoint_of_espaltherma_counts(hass):
    config, device = _device(hass, "mqtt", "esp")
    names = ("espaltherma_lw_setpoint_main", "espaltherma_lw_setpoint_add", "espaltherma_leaving_water_temp")
    readings = [_role(hass, (config, device), "sensor", name, None, state="30") for name in names]
    target = _role(hass, (config, device), "number", "espaltherma_lwt_target", None, state="30")
    rows = er.async_get(hass)
    assert [is_esp_setpoint(hass, rows.async_get(e)) for e in (*readings, target)] == [True, False, False, False]
    assert setpoint(hass, readings[0]) == readings[0] and setpoint(hass, readings[1]) == ""


async def test_the_only_espaltherma_belongs_to_the_heat_pump(hass):
    s = bridge_only(hass)                                   # DCM reads a P1/P2 bridge here
    esp = s.device("ESPAltherma", "ESP32")
    s.role(esp, "number", "espaltherma_dhw_target", "espaltherma_hot_water_target", "48")
    assert native_autoconnect.esp_unit(hass) == esp.id
    assert esp.id in native_autoconnect.known_devices(hass, s.entry, {})
    # A second ESP32: the user chooses.
    s.role(s.device("second", "ESP32"), "sensor", "espaltherma_lw_setpoint_main", "second_setpoint", "30")
    assert native_autoconnect.esp_unit(hass) is None
    assert esp.id not in native_autoconnect.known_devices(hass, s.entry, {})


# Onecta reports the outdoor and indoor model, ESPAltherma the indoor model: they have to agree.
# The models of the live unit: gateway BRP069A78, indoor ETVX12S23EJ6V, outdoor EPRA12EAV3.

def models(hass, unit, indoor="ETVX12S23EJ6V", outdoor="EPRA12EAV3"):
    config, device = unit
    devices = dr.async_get(hass)
    devices.async_update_device(device.id, model="BRP069A78")
    for part, model in (("indoorUnitHydro", indoor), ("outdoorUnit", outdoor)):
        devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("daikin_onecta", f"{GATEWAY}_{part}")},
                                    via_device=("daikin_onecta", GATEWAY), model=model)


def reported(s, model="ETVX12S23EJ6V"):
    s.role(s.device("ESPAltherma", "ESP32"), "sensor", "espaltherma_unit_model", "espaltherma_unit_model", model)


async def test_matching_models_assign_onecta(hass, monkeypatch):
    s = await site(hass, monkeypatch)
    config = hass.config_entries.async_get_entry(er.async_get(hass).async_get(s.offset).config_entry_id)
    models(hass, (config, s.unit))
    reported(s)
    assert native_autoconnect.onecta_models(hass, s.unit.id) >= {"brp069a78", "etvx12s23ej6v", "epra12eav3"}
    assert native_autoconnect.esp_model(hass, s.device("ESPAltherma", "ESP32").id) == "etvx12s23ej6v"
    assert s.unit.id in native_autoconnect.known_devices(hass, s.entry, {})


@pytest.mark.parametrize(("chosen", "indoor", "known"), [
    ("ehvx08s23e6v", "ETVX12S23EJ6V", False),       # DCM is set to another model
    ("epra12eav3", "EHBX08EF6V", False),            # ESPAltherma reads another indoor unit
    ("custom", "unknown", True),                    # nothing to compare
    ("epra12eav3", "unknown", True),
])
async def test_a_different_model_leaves_the_choice_to_the_user(hass, monkeypatch, chosen, indoor, known):
    s = await site(hass, monkeypatch)
    config = hass.config_entries.async_get_entry(er.async_get(hass).async_get(s.offset).config_entry_id)
    models(hass, (config, s.unit))
    reported(s, indoor)
    hass.config_entries.async_update_entry(s.entry, data={**s.entry.data, "model": chosen})
    devices = native_autoconnect.known_devices(hass, s.entry, {})
    assert (s.unit.id in devices) is known
    assert s.device("ESPAltherma", "ESP32").id in devices          # DCM's own source stays


async def test_another_indoor_unit_drops_an_espaltherma_that_is_not_the_source(hass):
    s = bridge_only(hass)                                   # DCM reads a P1/P2 bridge here
    unit, _, _ = onecta(hass)
    models(hass, unit)
    reported(s, "EHBX08EF6V")
    devices = native_autoconnect.known_devices(hass, s.entry, {})
    assert unit[1].id not in devices and s.device("ESPAltherma", "ESP32").id not in devices


def test_a_removed_unit_names_no_model(hass):
    assert native_autoconnect.onecta_models(hass, "gone") == set()
