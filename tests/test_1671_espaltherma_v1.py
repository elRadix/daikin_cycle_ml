"""#1671: ESPAltherma 1.x (one sensor, every value an attribute) confirms what Onecta changes.

The fixture is the sensor of a live install with ESPAltherma 1.x and Daikin Onecta."""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml import native_autoconnect
from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml import native_self_check as check
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import Route, observe
from tests.test_1535_room_stop import chosen, room
from tests.test_1561_auto_and_model import runtime, saved
from tests.test_1561_p1p2_only import bridge_only
from tests.test_1651_onecta_first import GATEWAY, _role, onecta
from tests.test_651_dhw_tank import _coord, _setup

V1 = json.loads((Path(__file__).parent / "fixtures" / "espaltherma_v1_combined.json").read_text())
SPACE, MODE, BOOST = "Space heating Operation ON/OFF", "I/U operation mode", "Powerful DHW Operation. ON/OFF"


def v1_home(hass):
    """ESPAltherma 1.x as DCM's combined source, one Onecta unit, no P1/P2 bridge."""
    s = bridge_only(hass)
    registry = er.async_get(hass)
    for row in list(registry.entities.values()):
        if row.unique_id.startswith("P1P2MQTT_"):
            registry.async_remove(row.entity_id)
    s.esp = s.role(s.device("ESPAltherma", "ESP32"), "sensor", "espaltherma", "althermasensors", "Online", **V1)
    hass.config_entries.async_update_entry(s.entry, data=dict(source_sensor=s.esp, model="epra12eav3"))
    s.coordinator.data.source_entity_ids = (s.esp,)
    (config, s.unit), s.climate, tank = onecta(hass)
    s.tank = _role(hass, (config, tank), "water_heater", f"{GATEWAY}_domesticHotWaterTank", None,
                   state="heat_pump", operation_list=["off", "heat_pump", "performance"], supported_features=2)
    return s


def report(hass, s, **values):
    attrs = {**V1, **values}
    hass.states.async_set(s.esp, "Online", {k: v for k, v in attrs.items() if v is not None})


async def test_heating_and_hot_water_are_connected_by_themselves(hass):
    s = v1_home(hass)
    assert await native_autoconnect.connect(runtime(hass, s))
    links = await saved(hass, s.entry)
    assert {key: (link["target"], link["feedback"]) for key, link in links.items()} == {
        "onecta-space_heating": (s.climate, s.esp), "onecta-hot_water_boost": (s.tank, s.esp)}
    route = chosen(hass, s, room(s))
    assert (route.backend, route.role, route.sensors) == ("onecta", "climate", (s.esp,))
    assert check.confirms(NS(name=ROOM, standalone=True, hass=hass, owner=NS(field=NS(sources={}, pins={}))), route)


async def test_a_connection_survives_a_restart(hass):
    s = v1_home(hass)
    await native_autoconnect.connect(runtime(hass, s))
    link = (await saved(hass, s.entry))["onecta-space_heating"]
    hass.states.async_set(s.esp, "Online")                  # the retained state comes before the first values
    assert np._snapshot(hass, s.entry, link, live=False)["binding"] == link["binding"]
    with pytest.raises(Blocked):
        chosen(hass, s, room(s))
    report(hass, s)
    assert chosen(hass, s, room(s)).sensors == (s.esp,)


async def test_heating_has_stopped_only_when_the_unit_says_so(hass):
    s = v1_home(hass)
    route = Route("onecta", "climate", (s.climate,), (s.esp,), "", "b", True)

    def seen():
        return observe(hass, route, time.time())[0]

    assert seen() == ("heat",)
    hass.states.async_set(s.climate, "off")                 # Onecta says off, the heat pump does not yet
    with pytest.raises(Blocked, match="feedback_disagrees"):
        seen()
    report(hass, s, **{SPACE: "OFF"})                       # the unit mode still says heating
    with pytest.raises(Blocked, match="feedback_disagrees"):
        seen()
    report(hass, s, **{SPACE: "OFF", MODE: "DHW"})
    assert seen() == ("off",)
    report(hass, s, **{SPACE: None, MODE: "Stop"})          # a model with only the mode
    assert seen() == ("off",)
    for broken in ({SPACE: "Conv 996 not avail."}, {SPACE: None, MODE: "Cooling"}):
        report(hass, s, **broken)
        with pytest.raises(Blocked, match="invalid_readback"):
            seen()
    hass.states.async_set(s.esp, "unavailable", V1)
    with pytest.raises(Blocked, match="untrusted_feedback"):
        seen()


async def test_the_hot_water_boost_is_read_from_the_unit(hass):
    s = v1_home(hass)
    route = Route("onecta", "performance", (s.tank,), (s.esp,), "", "b", True)
    assert observe(hass, route, time.time())[0] == ("heat_pump",)
    report(hass, s, **{BOOST: "ON"})
    with pytest.raises(Blocked, match="feedback_disagrees"):
        observe(hass, route, time.time())
    hass.states.async_set(s.tank, "performance", hass.states.get(s.tank).attributes)
    assert observe(hass, route, time.time())[0] == ("performance",)


async def test_a_p1p2_boost_is_never_judged_by_the_combined_sensor(hass):
    s = bridge_only(hass)
    s.role(s.device("ESPAltherma", "ESP32"), "sensor", "espaltherma", "althermasensors", "Online", **V1)
    assert np.feedback_for(hass, "p1p2", "hot_water_boost", s.boost) == s.shc
    s.registry.async_remove(s.shc)
    with pytest.raises(Blocked, match="independent_feedback_required"):
        np.feedback_for(hass, "p1p2", "hot_water_boost", s.boost)


async def test_a_model_without_the_value_stays_on_advice(hass):
    s = v1_home(hass)
    report(hass, s, **{BOOST: None})
    row, = np.review_candidates(hass, s.entry, "onecta-hot_water_boost")
    assert (row["feedback"], row["selectable"], row["reason"]) == ("", False, "missing")


async def test_the_separate_sensors_of_2_0_come_first(hass):
    s = v1_home(hass)
    bit = s.role(s.device("ESPAltherma", "ESP32"), "binary_sensor", np.SPACE_BIT, np.SPACE_BIT, "on")
    assert np.feedback_for(hass, "onecta", "space_heating", s.climate) == bit


async def test_a_restart_does_not_lower_the_hot_water_meter(hass):
    entry = await _setup(hass)
    monitor = _coord(entry).dhw_tank
    day = du.dt_util.start_of_local_day().timestamp()
    await monitor.async_sample()
    monitor._counter = (day, 9.92)
    await monitor.async_sample()
    again = du.DhwUsage(hass, monitor.coordinator)
    await again.async_setup()
    assert again._count(day, {"kwh_drawn": 8.39}) == 9.92
    assert again._count(day + 86400, {"kwh_drawn": 0.1}) == 0.1
