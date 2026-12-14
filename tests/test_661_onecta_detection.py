"""#661 / #666: the reporter's Onecta 6.2.4 install, replayed.

An ELVX12S23EJ6V on room thermostat control ([C-07]=2) with a weather-
dependent curve and the water offset as a number entity, and a Daikin air
conditioner (dx23) on the same Onecta account. Both publish a
room_temperature climate; the air conditioner comes first in the registry.
Start / stop switched the first one found (the air conditioner) and the
comfort trim refused to write on [C-07]=2 although the offset is accepted.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import blueprint_support as bs

FIX = Path(__file__).parent / "fixtures" / "onecta" / "room_thermostat_offset_with_ac.json"


def _load(hass: HomeAssistant, devices: bool) -> list[str]:
    """Register the fixture's entities as Onecta made them (climate capabilities
    as Home Assistant keeps them); with ``devices`` the air conditioner (the
    climate with fan_only) gets its own device, as on the reporter's install."""
    reg, dreg = er.async_get(hass), dr.async_get(hass)
    entry = MockConfigEntry(domain="daikin_onecta")
    entry.add_to_hass(hass)
    hp = dreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("daikin_onecta", "altherma")}).id
    ac = dreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("daikin_onecta", "dx23")}).id
    ids = []
    for i, e in enumerate(json.loads(FIX.read_text(encoding="utf-8"))["entities"]):
        attrs = e["attributes"]
        is_ac = "fan_only" in (attrs.get("hvac_modes") or ())
        caps = {"hvac_modes": attrs["hvac_modes"]} if e["domain"] == "climate" else None
        ent = reg.async_get_or_create(e["domain"], "daikin_onecta", f"o661_{i}", translation_key=e["translation_key"],
                                      suggested_object_id=f"pac_{e['translation_key'] or 'tank'}", capabilities=caps,
                                      config_entry=entry, device_id=(ac if is_ac else hp) if devices else None)
        hass.states.async_set(ent.entity_id, "unknown" if e["state"] is None else str(e["state"]), attrs)
        ids.append(ent.entity_id)
    return ids


async def _check(hass: HomeAssistant, devices: bool) -> None:
    ids = _load(hass, devices)
    ents = json.loads(FIX.read_text(encoding="utf-8"))["entities"]
    zone = next(ids[i] for i, e in enumerate(ents) if e["translation_key"] == "room_temperature" and e["state"] == "heat")
    offset = next(ids[i] for i, e in enumerate(ents) if e["domain"] == "number")
    ctl = bs.detect_controls(hass)
    assert ctl["onecta"]["room_climate"] == zone                  # the Altherma zone, not the air conditioner
    assert ctl["onecta"]["lwt_offset"] == offset
    uc = bs.unit_control(hass, ctl)
    # offset present: weather dependent (the tank's own setpointmode reads "fixed"); [C-07]=2 -> room thermostat
    assert uc == {"source": "onecta", "control_method": "room_thermostat", "setpoint_mode": "weather_dependent",
                  "trim": "room_thermostat"}


async def test_661_unlinked_controls_are_not_combined_by_capability_or_account(hass: HomeAssistant) -> None:
    ids = _load(hass, devices=False)
    assert bs.detect_controls(hass)["onecta"] == {}  # capabilities do not prove a shared device
    # Capabilities still exclude the AC when the only eligible legacy
    # control left in the registry is the heat pump's room climate.
    reg = er.async_get(hass)
    for eid in ids:
        ent = reg.async_get(eid)
        assert ent is not None
        if ent.translation_key != "room_temperature":
            reg.async_update_entity(eid, disabled_by=er.RegistryEntryDisabler.USER)
    rooms = [eid for eid in ids if hass.states.get(eid).state == "heat"
             and reg.async_get(eid).translation_key == "room_temperature"]
    assert bs.detect_controls(hass)["onecta"] == {"room_climate": rooms[0]}


async def test_661_room_climate_is_the_heat_pump_zone_by_device(hass: HomeAssistant) -> None:
    await _check(hass, devices=True)


def test_661_air_conditioner_detection() -> None:
    def ent(modes: Any) -> Any:
        return type("E", (), {"capabilities": {"hvac_modes": modes} if modes is not None else None})()
    assert bs._is_air_conditioner(ent(["off", "heat", "dry"])) and bs._is_air_conditioner(ent(["fan_only"]))
    assert not bs._is_air_conditioner(ent(["off", "heat", "cool", "heat_cool"])) and not bs._is_air_conditioner(ent(None))
