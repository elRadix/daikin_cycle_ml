"""#1614: which temperature the tank is heated to, who decides that, and which control may change it."""
from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import dhw_target, native_p1p2
from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import dhw_comfort as comfort
from custom_components.daikin_cycle_ml.native_profiles import HOT

TANK = "sensor.espaltherma_dhw_tank_temp_r5t"
OWN = dict(min=45, max=60, step=1, unit_of_measurement="°C", effective=53, ceiling=61, curve_low=60, saved=-1,
           curve_orig_hi=-1, curve_orig_lo=-1, restoring=False, ram_only=False, held=-1)


@pytest.fixture
def heat_pump(hass: Any) -> Any:
    from homeassistant.helpers import device_registry as dr
    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mqtt", "esp")}).id

    def add(domain: str, name: str, state: str = "", owner: str | None = device, **attrs: Any) -> str:
        entity = registry.async_get_or_create(domain, "mqtt", name, suggested_object_id=name, device_id=owner,
                                              config_entry=entry).entity_id
        hass.states.async_set(entity, state, attrs)
        return entity

    add("sensor", TANK.split(".")[1], "45")
    coordinator = NS(entry=MockConfigEntry(domain="daikin_cycle_ml"), control=None)

    def facts(target: float | None = 58.0, source: str | None = "espaltherma", onecta: str | None = None, tank: str | None = TANK) -> Any:
        return dhw_target.facts(hass, coordinator, target_c=target, source=source, tank=tank, onecta=onecta)

    return NS(add=add, facts=facts, coordinator=coordinator, hass=hass)


def test_the_units_own_curve(heat_pump: Any) -> None:
    number = heat_pump.add("number", "espaltherma_hot_water_target", "58", **OWN)
    assert heat_pump.facts() == dict(target_c=58.0, route="espaltherma", entity=number, by="curve", curve=[58.0, 60.0],
                                     restore=None, reason=None, min=45, max=60, step=1, saved=True)
    heat_pump.add("number", "espaltherma_hot_water_target", "58", **{**OWN, "curve_low": None})
    assert heat_pump.facts()["curve"] is None


def test_a_target_set_by_hand_can_go_back(heat_pump: Any) -> None:
    heat_pump.add("number", "espaltherma_hot_water_target", "55", **{**OWN, "curve_orig_hi": 58, "curve_orig_lo": 60, "ram_only": True})
    got = heat_pump.facts(55.0)
    assert (got["by"], got["restore"], got["saved"]) == ("set", None, False)
    button = heat_pump.add("button", "espaltherma_hot_water_target_restore", "unknown")
    assert heat_pump.facts(55.0)["restore"] == button
    heat_pump.add("number", "espaltherma_hot_water_target", "55", **{**OWN, "restoring": True})
    assert heat_pump.facts(55.0)["reason"] == "restoring"


@pytest.mark.parametrize(("action", "smart"), [
    (None, False), ({"via": "onecta", "returning": False, "confirmed_at": 1.0}, False),
    ({"via": "espaltherma_v2", "returning": False, "confirmed_at": None}, True),
    ({"via": "espaltherma_v2", "returning": True, "confirmed_at": None}, True),
    ({"via": "espaltherma_v2", "returning": True, "confirmed_at": 2.0}, False),
])
def test_smart_hot_water_keeps_its_own_target(heat_pump: Any, action: Any, smart: bool) -> None:
    heat_pump.add("number", "espaltherma_hot_water_target", "58", **OWN)
    heat_pump.coordinator.control = NS(native=NS(notifications=NS(actions={HOT: action} if action else {})))
    assert (heat_pump.facts()["reason"] == "smart") is smart


def test_without_a_control_the_target_is_only_shown(heat_pump: Any) -> None:
    got = heat_pump.facts()
    assert got["target_c"] == 58 and got["entity"] is None and got["reason"] == "no_control"
    assert heat_pump.facts(52.0, "observed") is None and heat_pump.facts(None, None) is None     # a guess is no target
    heat_pump.add("number", "espaltherma_hot_water_target", "unavailable")
    assert heat_pump.facts()["entity"] is None
    heat_pump.add("number", "espaltherma_hot_water_target", "130", **{**OWN, "unit_of_measurement": "°F"})
    assert heat_pump.facts()["entity"] is None


def test_two_heat_pumps_are_never_mixed(heat_pump: Any) -> None:
    mine = heat_pump.add("number", "espaltherma_hot_water_target", "58", **OWN)
    heat_pump.add("number", "other_hot_water_target", "50", None, **OWN)
    assert heat_pump.facts()["entity"] == mine
    assert heat_pump.facts(tank=None)["entity"] is None


def test_onecta_and_p1p2_without_espaltherma(heat_pump: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    hass = heat_pump.hass
    tank = "water_heater.altherma"
    hass.states.async_set(tank, "performance", dict(min_temp=-127, max_temp=127, temperature=58))
    assert heat_pump.facts(onecta=tank)["entity"] is None          # weather dependent: the unit decides
    hass.states.async_set(tank, "heat_pump", dict(min_temp=30, max_temp=60, temperature=52, target_temp_step=.5))
    got = heat_pump.facts(None, None, onecta=tank)
    assert (got["entity"], got["target_c"], got["by"], got["step"]) == (tank, 52, "set", 1)
    bridge = heat_pump.add("climate", "P1P2MQTT_bridge0_S0_DHW_Setpoint_0", "heat", None, min_temp=30, max_temp=60, temperature=50)
    curve = [True]
    monkeypatch.setattr(native_p1p2, "tank_on_curve", lambda *_: curve[0])
    assert heat_pump.facts(onecta=tank)["route"] == "onecta"
    curve[0] = False
    assert heat_pump.facts(onecta=tank)["entity"] == bridge


@pytest.mark.parametrize(("layout", "reading", "expected"), [
    (True, {"temp_c": 46.3, "reported_ts": 990.0}, 46.3), (False, {"temp_c": 46.3, "reported_ts": 990.0}, None),
    (True, {"temp_c": 46.3, "reported_ts": 1000.0 - comfort.FRESH_S - 1}, None), (True, {"temp_c": 46.3, "reported_ts": None}, None),
    (True, None, None),
])
def test_the_upper_probe_counts_only_when_its_place_is_known(monkeypatch: pytest.MonkeyPatch, layout: bool, reading: Any, expected: Any) -> None:
    monkeypatch.setattr(du, "documented_layout", lambda *_: layout)
    monkeypatch.setattr(du, "companion", lambda *_: reading)
    usage = du.DhwUsage(None, NS())             # type: ignore[arg-type]
    assert usage._upper_probe(1000.0, TANK) == expected and usage._upper_probe(1000.0, None) is None
