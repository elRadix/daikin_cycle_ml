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


def onecta(hass, name="cloud"):
    """One Daikin heat pump in Onecta: its main zone."""
    unit = _device(hass, "daikin_onecta", name)
    climate = _role(hass, unit, "climate", f"{name}_climateControlMainZone_leavingWaterOffset",
                    "leaving_water_offset", state="heat")
    return unit, climate


def test_onecta_comes_first_and_espaltherma_is_its_backup():
    assert ORDER.default == "p1p2,onecta,espaltherma_v2"
    assert priority({})[1:] == ["onecta", "espaltherma_v2"]


async def test_the_only_onecta_unit_is_connected_by_itself(hass, monkeypatch):
    s = await other_source(hass, monkeypatch, "31.0")
    (config, device), climate = onecta(hass)
    assert native_autoconnect.onecta_unit(hass) == device.id
    assert device.id in native_autoconnect.known_devices(hass, s.entry, {})
    unit = (config, device)
    tank = _role(hass, unit, "water_heater", "cloud_domesticHotWaterTank", None, state="heat_pump",
                 operation_list=["heat_pump", "performance"], supported_features=2)
    powerful = s.role(s.device("ESPAltherma", "ESP32"), "binary_sensor", "espaltherma_powerful_dhw_operation_onoff",
                      "powerful", "off")
    assert await native_autoconnect.connect(runtime(hass, s))
    links = await saved(hass, s.entry)
    # Heating on/off and hot water both have a controller, without the user choosing.
    space, boost = links["onecta-space_heating"], links["onecta-hot_water_boost"]
    assert (space["target"], space["feedback"], space["auto"]) == (climate, s.bit, True)
    assert (boost["target"], boost["feedback"], boost["auto"]) == (tank, powerful, True)


async def test_its_tank_belongs_to_the_unit(hass):
    (config, device), _ = onecta(hass)
    tank = dr.async_get(hass).async_get_or_create(config_entry_id=config.entry_id,
                                                  identifiers={("daikin_onecta", "tank")},
                                                  via_device=("daikin_onecta", "cloud"))
    _role(hass, (config, tank), "water_heater", "cloud_domesticHotWaterTank", None, state="heat_pump")
    assert native_autoconnect.onecta_unit(hass) == device.id


async def test_two_onecta_units_leave_the_choice_to_the_user(hass, monkeypatch):
    s = await other_source(hass, monkeypatch, "31.0")
    onecta(hass)
    onecta(hass, "second")
    assert native_autoconnect.onecta_unit(hass) is None
    await native_autoconnect.connect(runtime(hass, s))
    assert "onecta-space_heating" not in await saved(hass, s.entry)


async def test_a_control_outside_the_unit_leaves_the_choice_to_the_user(hass):
    onecta(hass)
    _role(hass, _device(hass, "daikin_onecta", "elsewhere"), "water_heater", "elsewhere_tank", None,
          state="heat_pump")
    assert native_autoconnect.onecta_unit(hass) is None


async def test_without_onecta_nothing_changes(hass):
    assert native_autoconnect.onecta_unit(hass) is None


async def test_a_unit_with_only_a_tank_counts(hass):
    config, device = _device(hass, "daikin_onecta", "water_only")
    _role(hass, (config, device), "water_heater", "water_only_domesticHotWaterTank", None, state="heat_pump")
    assert native_autoconnect.onecta_unit(hass) == device.id


async def test_without_its_own_source_dcm_knows_no_device(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import blueprint_support

    onecta(hass)
    monkeypatch.setattr(blueprint_support, "installation_source_identity", lambda hass, entry: None)
    assert native_autoconnect.known_devices(hass, object(), {}) == set()


# Without P1/P2, ESPAltherma's own water setpoint confirms an Onecta offset.

async def esp_and_onecta(hass, monkeypatch):
    s = await other_source(hass, monkeypatch, "31.0")
    # The fixture's P1/P2 deviation would confirm the offset first: here there is no bridge reading.
    deviation = [r.entity_id for r in er.async_get(hass).entities.values() if np.native_p1p2.is_deviation(hass, r)]
    for entity in deviation:
        er.async_get(hass).async_remove(entity)
    unit, s.climate = onecta(hass)
    s.offset = _role(hass, unit, "number", "cloud_climateControlMainZone_offset", "leaving_water_offset",
                     state="0", min=-10, max=10, step=1)
    _role(hass, unit, "sensor", "cloud_setpointMode", "setpointmode", state="weather_dependent")
    s.route = Route("onecta", "offset", (s.offset,), (s.own,), "", "b", True)
    return s


async def test_espaltherma_confirms_the_onecta_offset(hass, monkeypatch):
    s = await esp_and_onecta(hass, monkeypatch)
    assert np.feedback_for(hass, "onecta", "heating_offset", s.offset) == s.own
    assert await native_autoconnect.connect(runtime(hass, s))
    link = (await saved(hass, s.entry))["onecta-heating_offset"]
    assert (link["target"], link["feedback"]) == (s.offset, s.own)
    # The reading is the water setpoint: the value reported is the offset that was set.
    assert observe(hass, s.route, time.time())[0] == (0.0,)
    hass.states.async_set(s.offset, "1", {"min": -10, "max": 10, "step": 1})
    assert observe(hass, s.route, time.time())[0] == (1.0,)
    hass.states.async_set(s.own, "unknown", {"unit_of_measurement": "°C"})
    with pytest.raises(Blocked):
        observe(hass, s.route, time.time())
    with pytest.raises(Blocked):                                  # only after a review
        observe(hass, replace(s.route, reviewed=False), time.time())


async def test_the_water_setpoint_has_to_move_with_the_offset(hass, monkeypatch):
    s = await esp_and_onecta(hass, monkeypatch)
    adapter = NS(name=SUN, standalone=True, hass=hass, owner=NS(field=NS(sources={}, pins={})))
    assert check.confirms(adapter, s.route)
    assert not check.confirms(adapter, replace(s.route, backend="p1p2"))
    follow, now = Follow(), time.time()
    assert follow.check(hass, SUN, s.own, 0.0, now)[1:] == (0.0, 31.0)
    hass.states.async_set(s.own, "32.0", {"unit_of_measurement": "°C"})
    assert follow.check(hass, SUN, s.own, 1.0, time.time())[1:] == (1.0, 32.0)
    with pytest.raises(Blocked, match="unit_not_following"):        # +1 again, the water stays
        follow.check(hass, SUN, s.own, 2.0, time.time())


def test_only_an_espaltherma_setpoint_counts(hass):
    config, device = _device(hass, "mqtt", "esp")
    other = _role(hass, (config, device), "sensor", "espaltherma_lw_temperature", None, state="30")
    number = _role(hass, (config, device), "number", "espaltherma_lw_setpoint_target", None, state="30")
    reading = _role(hass, (config, device), "sensor", "espaltherma_lw_setpoint_main", None, state="30")
    rows = er.async_get(hass)
    assert [is_esp_setpoint(hass, rows.async_get(e)) for e in (other, number, reading)] == [False, False, True]
    assert setpoint(hass, reading) == reading and setpoint(hass, other) == ""
