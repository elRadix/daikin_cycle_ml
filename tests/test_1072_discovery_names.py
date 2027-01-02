"""One P1/P2 bridge: exact bus name in every unique ID, one shared discovery name, one MQTT entry (#1072).

P1P2MQTT builds <device>_<bridge>_<category><source>_<name>_<source> as the unique ID and names its
discovery devices separately, for example HC_LWT and HC_Mode for bridge0.
"""
from __future__ import annotations

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml.native_p1p2 import resolve
from custom_components.daikin_cycle_ml.native_profiles import SUN
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_unit import setpoint
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1463_route_fallback import item as feature
from tests.test_1463_route_fallback import review
from tests.test_1535_room_stop import chosen, room
from tests.test_1561_p1p2_only import WHOLE, bridge_only

ROUTES = ("heating_offset", "space_heating", "hot_water_boost")


def renamed(hass, stem, bus="bridge0"):
    """The bridge of bridge_only() with its bus name and its discovery name chosen separately."""
    s = bridge_only(hass)
    registry, devices = er.async_get(hass), dr.async_get(hass)
    for row in [r for r in registry.entities.values() if r.unique_id.startswith("P1P2MQTT_fixture_")]:
        (_, name), = devices.async_get(row.device_id).identifiers
        registry.async_update_entity(row.entity_id, device_id=s.device(name.replace("fixture", stem)).id,
                                     new_unique_id=row.unique_id.replace("fixture", bus))
    return s


def use(hass, s, source, **data):
    hass.config_entries.async_update_entry(s.entry, data={**s.entry.data, "p1p2_map": {"lw_setpoint": source}, **data})


def selectable(hass, s):
    return [row["selectable"] for route in ROUTES for row in np.review_candidates(hass, s.entry, "p1p2-" + route)]


def broker_device(hass, name):
    broker = MockConfigEntry(domain="mqtt")
    broker.add_to_hass(hass)
    return dict(config_entry_id=broker.entry_id, device_id=dr.async_get(hass).async_get_or_create(
        config_entry_id=broker.entry_id, model="P1P2MQTT_bridge", identifiers={("mqtt", name)}).id)


@pytest.mark.parametrize("absent", [None, "removed", "disabled"])
@pytest.mark.parametrize("stem", ["bridge0", "HC", "House_West"])
async def test_every_group_binds_to_a_route(hass, stem, absent):
    s = renamed(hass, stem)
    registry = er.async_get(hass)
    source = s.water
    if absent:                              # the fixed target of the main zone is the source instead
        source = s.role(s.device(stem + "_LWT"), "sensor", "P1P2MQTT_bridge0_S0_Abs_Heating_0", "fixed", "31.0", **WHOLE)
        if absent == "removed":
            registry.async_remove(s.water)
        else:
            registry.async_update_entity(s.water, disabled_by=er.RegistryEntryDisabler.USER)
    use(hass, s, source)
    s.coordinator.data.source_entity_ids = (source, s.flow, s.valve)
    assert selectable(hass, s) == [True] * 3
    await review(hass, s, s.pick)
    await review(hass, s, s.space)
    offset, switch = feature(s, SUN), room(s)
    assert chosen(hass, s, offset).targets == (s.target,)
    assert chosen(hass, s, switch).targets == (s.switch,)
    flow = registry.async_get(s.flow)
    for change in (dict(new_unique_id="P1P2MQTT_other_T1_Flow_1"),          # another bus on the same device
                   dict(new_unique_id="P1P2MQTT_bridge0_S1_west_T1_Flow_1"),
                   dict(device_id=s.device(stem + "_LWT").id, new_unique_id="P1P2MQTT_other_T1_Flow_1"),
                   dict(device_id=s.device("other_Sensors").id),
                   broker_device(hass, stem + "_Sensors")):
        registry.async_update_entity(s.flow, **change)
        for copy in (offset, switch):
            with pytest.raises(Blocked, match="ambiguous_source"):
                chosen(hass, s, copy)
        registry.async_update_entity(s.flow, device_id=flow.device_id, config_entry_id=flow.config_entry_id)
        if "new_unique_id" in change:
            registry.async_update_entity(s.flow, new_unique_id=flow.unique_id)
    assert chosen(hass, s, offset).targets == (s.target,)


@pytest.mark.parametrize("wrong", ["malformed", "ambiguous", "other_group", "no_bridge_model", "other_name", "other_bus",
                                   "longer_bus", "deviation", "other_mqtt_entry", "no_source_type"])
async def test_a_source_without_a_clear_bridge_pairs_nothing(hass, wrong):
    s = bridge_only(hass)
    registry = er.async_get(hass)
    assert selectable(hass, s) == [True] * 3
    if wrong == "ambiguous":
        dr.async_get(hass).async_update_device(registry.async_get(s.water).device_id, new_identifiers={
            ("mqtt", "fixture_LWT"), ("mqtt", "other_LWT")})
    elif wrong == "deviation":
        use(hass, s, s.readback)
    elif wrong == "no_source_type":         # a bridge selected as an ESPAltherma sensor
        use(hass, s, s.water, source_type="monolithic", source_sensor=s.water)
    else:
        registry.async_update_entity(s.water, **{
            "malformed": dict(device_id=s.device("unrelated").id),
            "other_group": dict(device_id=s.device("fixture_Sensors").id),
            "no_bridge_model": dict(device_id=s.device("unrelated_LWT", "ESP32").id),
            "other_name": dict(device_id=s.device("other_LWT").id),
            "other_bus": dict(new_unique_id="P1P2MQTT_other_S1_LWT_Setpoint_1"),
            "longer_bus": dict(new_unique_id="P1P2MQTT_fixture_S1_west_S1_LWT_Setpoint_1"),
            "other_mqtt_entry": broker_device(hass, "fixture_LWT"),
        }[wrong])
    assert selectable(hass, s) == [False] * 3
    with pytest.raises(Blocked, match="p1p2_offset_identity" if wrong == "ambiguous" else "bridge_mapping"):
        resolve(hass, s.entry, s.target, s.readback)


async def test_without_a_p1p2_source_only_the_canonical_name_pairs(hass):
    s = bridge_only(hass)
    esp = s.role(s.device("ESPAltherma", "ESP32"), "sensor", "espaltherma", "telemetry", "online")
    use(hass, s, None, source_type="monolithic", source_sensor=esp)
    assert selectable(hass, s) == [True] * 3
    registry = er.async_get(hass)
    for entity in (s.target, s.readback):
        registry.async_update_entity(entity, device_id=s.device("HC_LWT").id)
    registry.async_update_entity(s.budget, device_id=s.device("HC_Bridge").id)
    with pytest.raises(Blocked, match="bridge_mapping"):
        resolve(hass, s.entry, s.target, s.readback)


@pytest.mark.parametrize("bit", ["valve", "active", "boost"])
async def test_an_answer_needs_the_exact_bus_and_mqtt_entry(hass, bit):
    s = bridge_only(hass)
    registry = er.async_get(hass)
    operation, target, answer = "space_heating", s.switch, s.valve
    if bit == "active":
        registry.async_remove(s.valve)
        answer = s.role(s.device("fixture_Unknown"), "binary_sensor", "P1P2MQTT_fixture_S1_Climate_Active_Q4_1", "q4", "on")
    elif bit == "boost":
        operation, target, answer = "hot_water_boost", s.boost, s.shc

    def feedback():
        return np.feedback_for(hass, "p1p2", operation, target)

    assert feedback() == answer
    uid = registry.async_get(target).unique_id
    registry.async_update_entity(target, new_unique_id=uid.replace("fixture", "fixture_S0_west"))
    with pytest.raises(Blocked, match="independent_feedback_required"):
        feedback()
    registry.async_update_entity(target, new_unique_id=uid)
    assert feedback() == answer
    (_, name), = dr.async_get(hass).async_get(registry.async_get(answer).device_id).identifiers
    registry.async_update_entity(answer, **broker_device(hass, name))
    with pytest.raises(Blocked, match="independent_feedback_required"):
        feedback()


async def test_the_water_answer_is_on_the_device_of_the_offset(hass):
    s = bridge_only(hass)
    assert setpoint(hass, s.readback) == s.water
    er.async_get(hass).async_update_entity(s.water, device_id=s.device("other_LWT").id)
    assert setpoint(hass, s.readback) == ""


@pytest.mark.parametrize("stem", ["bridge0", "HC"])
async def test_onecta_is_confirmed_on_the_bus_of_the_source_only(hass, stem):
    s = renamed(hass, stem)
    cloud = _device(hass, "daikin_onecta", "cloud")
    offset = _role(hass, cloud, "number", "gw_offset", "leaving_water_offset", state="0", min=-10, max=10, step=1)
    _role(hass, cloud, "sensor", "gw_mode", "setpointmode", state="weather_dependent")
    climate = _role(hass, cloud, "climate", "gw_climateControlMainZone_leavingWaterOffset", "leaving_water_offset", state="heat")
    s.role(s.device("other_LWT"), "sensor", "P1P2MQTT_other_S0_Deviation_Heating_0", "other_offset", "0", **WHOLE)
    s.role(s.device("other_Mode"), "binary_sensor", "P1P2MQTT_other_S1_Valve_Zone_Main_1", "other_valve", "on")
    registry = er.async_get(hass)
    own = {"heating_offset": (offset, s.readback), "space_heating": (climate, s.valve)}
    for operation, (target, reading) in own.items():
        row, = np.review_candidates(hass, s.entry, "onecta-" + operation)
        assert (row["target"], row["feedback"], row["selectable"]) == (target, reading, True), row
    for operation, (_, reading) in own.items():        # the other bridge never takes over
        registry.async_remove(reading)
        row, = np.review_candidates(hass, s.entry, "onecta-" + operation)
        assert (row["feedback"], row["selectable"]) == ("", False), row


async def test_onecta_without_a_p1p2_source_keeps_the_canonical_name(hass):
    s = renamed(hass, "HC")
    esp = s.role(s.device("ESPAltherma", "ESP32"), "sensor", "espaltherma", "telemetry", "online")
    use(hass, s, None, source_type="monolithic", source_sensor=esp)
    offset = _role(hass, _device(hass, "daikin_onecta", "cloud"), "number", "gw_offset", "leaving_water_offset", state="0")
    with pytest.raises(Blocked, match="independent_feedback_required"):
        np.feedback_for(hass, "onecta", "heating_offset", offset, entry_id=s.entry.entry_id)
    er.async_get(hass).async_update_entity(s.readback, device_id=s.device("bridge0_LWT").id)
    assert np.feedback_for(hass, "onecta", "heating_offset", offset, entry_id=s.entry.entry_id) == s.readback
