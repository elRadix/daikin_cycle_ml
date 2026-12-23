"""Controllers that send a value only when it changes (#1545). Identities as on a live install."""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest
from homeassistant.core import Context
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_liveness as nl
from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml.native_provider import Blocked, Provider
from custom_components.daikin_cycle_ml.native_routes import Route, fresh, observe, route_budget
from tests.test_1535_room_stop import home

OLD = 528     # seconds since the restart on the live install


@pytest.fixture
def house(hass, freezer):
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    other = MockConfigEntry(domain="mqtt", title="second broker")
    other.add_to_hass(hass)

    def add(uid, state, device="espaltherma-mqtt-discovery", domain="sensor", entry=mqtt, model=None, platform="mqtt"):
        model = model or ("P1P2MQTT_bridge" if device.startswith("bridge") else "ETVX12S23EJ6V")
        dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mqtt", device)}, model=model)
        entity = er.async_get(hass).async_get_or_create(domain, platform, uid, config_entry=entry, device_id=dev.id).entity_id
        hass.states.async_set(entity, state)
        return entity

    def now(entity, value=None):
        """Seconds since the value was last known true, after a new report of the given entity."""
        if value is not None:
            hass.states.async_set(entity, value, force_update=True)

    return NS(add=add, say=now, other=other, tick=freezer.tick, ok=lambda e: ok(hass, e))


def ok(hass, entity):
    try:
        fresh(hass, entity, time.time())
    except Blocked:
        return False
    return True


async def test_a_value_holds_while_the_heat_pump_is_heard(hass, house):
    bit = house.add("espaltherma_space_heating_operation_onoff", "on", domain="binary_sensor")
    water, wifi = house.add("espaltherma_leaving_water", "29.6"), house.add("espaltherma_wifirssi", "-43")
    assert house.ok(bit)
    house.tick(OLD)
    assert not house.ok(bit)
    # The module is alive, but this does not show that it hears the heat pump.
    for uid in ("espaltherma_uptime", "espaltherma_freemem", "espaltherma_ip", "espaltherma_m5vin", "espaltherma_stats_cop_today"):
        house.add(uid, "1")
    house.say(wifi, "-44")
    assert not house.ok(bit)
    house.say(water, "29.7")
    assert house.ok(bit)
    assert nl.current(hass, bit, time.time())[1] == hass.states.get(water).last_reported.timestamp()
    house.tick(nl.ALIVE_S + 1)
    assert not house.ok(bit)
    # A recent report of its own is always used as it is.
    house.say(water, "29.8")
    house.tick(5)
    house.say(bit, "on")
    assert nl.current(hass, bit, time.time())[1] == hass.states.get(bit).last_reported.timestamp()


async def test_one_bridge_is_one_controller(hass, house):
    boost = house.add("P1P2MQTT_bridge0_S0_DHW_Boost_0", "off", "bridge0_DHW", "switch")
    budget = house.add("P1P2MQTT_bridge0_S8_Write_Budget_8", "100", "bridge0_Bridge", "number")
    flow, volt = house.add("flow", "17.4", "bridge0_Sensors"), house.add("v_interface", "15.3", "bridge0_Bridge")
    foreign = [house.add("f1", "1", "bridge1_Sensors"), house.add("f2", "1", "bridge0_2_Sensors"),
               house.add("f3", "1", "bridge0_Mode", entry=house.other),
               house.add("f4", "1", "bridge0_LWT", model="something else")]
    house.tick(OLD)
    for entity in foreign:
        house.say(entity, "2")
    assert not house.ok(boost) and not house.ok(budget)
    house.say(volt, "15.4")
    # The bridge knows its own budget. That does not make a heat pump value current.
    assert house.ok(budget) and not house.ok(boost)
    route = Route("p1p2", "switch", (boost,), (boost,), budget, "", True)
    assert route_budget(hass, route, time.time()) == "100"
    house.say(flow, "17.5")
    assert house.ok(boost)


async def test_onecta_holds_until_a_poll_was_missed(hass, house):
    mode = house.add("setpoint_mode", "weatherDependent", "cloud", platform="daikin_onecta")
    house.add("other", "1", "cloud", platform="daikin_onecta")
    house.tick(3541)                 # the night interval of a live install: 23:31, 00:30, 01:29
    assert house.ok(mode)
    # A write waits for the next poll: the app may hold a newer change.
    site = object.__new__(Provider)
    site.hass = hass
    assert not site.reporting(hass.states.get(mode))
    house.say(mode, "weatherDependent")
    assert site.reporting(hass.states.get(mode))
    house.tick(nl.POLLED_S + 1)
    assert not house.ok(mode)


async def test_untrusted_values_never_count(hass, house):
    bit, water = house.add("bit", "on"), house.add("water", "30")
    house.tick(OLD)
    for value, attrs in (("unavailable", {}), ("unknown", {}), ("31", {"retained": True}), ("31", {"restored": True})):
        hass.states.async_set(water, value, attrs, force_update=True)
        assert not house.ok(bit)
    hass.states.async_set(water, "31", force_update=True)
    assert house.ok(bit)
    for value, attrs, context in (("unavailable", {}, None), ("on", {"assumed_state": True}, None),
                                  ("off", {}, Context(user_id="someone")), ("on", {}, Context(parent_id="automation"))):
        hass.states.async_set(bit, value, attrs, force_update=True, context=context)
        assert not house.ok(bit)
    assert not house.ok("sensor.missing")
    # Without a device there is nothing to compare with.
    hass.states.async_set("sensor.loose", "1")
    house.tick(OLD)
    house.say(water, "32")
    assert not house.ok("sensor.loose")


async def test_a_reviewed_bridge_stays_usable_between_changes(hass, freezer):
    s = home(hass)
    pair = np._snapshot(hass, s.entry, s.p1p2)
    route = Route("p1p2", "switch", (s.switch,), (s.bit,), pair["budget"], pair["binding"], True)
    freezer.tick(OLD)
    with pytest.raises(Blocked, match="untrusted_feedback"):
        observe(hass, route, time.time())
    hass.states.async_set(s.flow, "14.3", force_update=True)
    assert observe(hass, route, time.time())[0] == ("on",)
    np._snapshot(hass, s.entry, s.p1p2)
