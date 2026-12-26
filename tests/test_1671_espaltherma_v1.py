"""#1671: ESPAltherma 1.x (one sensor, every value an attribute) confirms what Onecta changes.

The fixture is the sensor of a live install with ESPAltherma 1.x and Daikin Onecta."""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml import dhw_target
from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml import native_autoconnect
from custom_components.daikin_cycle_ml import native_controllers as nc
from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml import native_schedule as ns
from custom_components.daikin_cycle_ml import native_self_check as check
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import Route, observe
from tests.test_1334_adapter_isolation import _role
from tests.test_1463_route_fallback import review
from tests.test_1474_options import options
from tests.test_1535_room_stop import chosen, room
from tests.test_1561_auto_and_model import runtime, saved
from tests.test_1561_p1p2_only import bridge_only
from tests.test_1651_onecta_first import GATEWAY, models, onecta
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


async def review_heating(hass, s):
    await review(hass, s, dict(backend="onecta", operation="space_heating", target=s.climate, feedback=s.esp))


async def test_heating_and_hot_water_are_suggested_until_reviewed(hass):
    s = v1_home(hass)
    assert await native_autoconnect.connect(runtime(hass, s))
    links = await saved(hass, s.entry)
    assert {key: (link["target"], link["feedback"]) for key, link in links.items()} == {
        "onecta-space_heating": (s.climate, s.esp), "onecta-hot_water_boost": (s.tank, s.esp)}
    assert all(link["status"] == "review_required" for link in links.values())
    with pytest.raises(Blocked):
        chosen(hass, s, room(s))
    assert np.reviewed_alternate(hass, s.entry, "onecta", "hot_water_boost") is None
    await review_heating(hass, s)
    assert all(link["status"] == "needs_commissioning" for link in (await saved(hass, s.entry)).values())
    assert np.reviewed_alternate(hass, s.entry, "onecta", "hot_water_boost") is not None
    route = chosen(hass, s, room(s))
    assert (route.backend, route.role, route.sensors) == ("onecta", "climate", (s.esp,))
    assert check.confirms(NS(name=ROOM, standalone=True, hass=hass, owner=NS(field=NS(sources={}, pins={}))), route)


async def test_a_connection_survives_a_restart(hass):
    s = v1_home(hass)
    await native_autoconnect.connect(runtime(hass, s))
    # A proposal survives a reload but cannot become a reviewed route by itself.
    hass.data.pop(np.KEY)
    await np.load_reviews(hass)
    assert np.reviewed_alternate(hass, s.entry, "onecta", "space_heating") is None
    await review_heating(hass, s)
    link = (await saved(hass, s.entry))["onecta-space_heating"]
    hass.data.pop(np.KEY)
    await np.load_reviews(hass)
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
    # a model with only the mode never confirms: the mode says what the unit heats
    for broken in ({SPACE: "Conv 996 not avail."}, {SPACE: None, MODE: "Stop"}, {SPACE: None, MODE: "DHW"}):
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


@pytest.mark.parametrize(("language", "model_file", "web_page", "no_upgrade"), [
    ("en", "model definition file", "web page", "No upgrade is required"),
    ("nl", "modeldefinitiebestand", "webpagina", "Een upgrade is niet nodig"),
    ("fr", "fichier de définition du modèle", "page web", "Aucune mise à niveau n’est nécessaire"),
    ("it", "file di definizione del modello", "pagina web", "Non è necessario aggiornare"),
    ("de", "Modelldefinitionsdatei", "Webseite", "Ein Upgrade ist nicht erforderlich"),
    ("pl", "pliku definicji modelu", "stronie internetowej", "Aktualizacja nie jest wymagana"),
])
async def test_a_model_without_the_value_stays_on_advice(hass, language, model_file, web_page, no_upgrade):
    s = v1_home(hass)
    hass.config.language = language
    report(hass, s, **{BOOST: None, SPACE: None})
    for operation in ("hot_water_boost", "space_heating"):
        row, = np.review_candidates(hass, s.entry, "onecta-" + operation)
        assert (row["feedback"], row["selectable"], row["reason"]) == ("", False, "missing")
    assert nc.adapter_status(hass, s.entry, {}, "room", "onecta") == "route_missing_space"
    with pytest.raises(Blocked):
        chosen(hass, s, room(s))
    flow = options(hass, s.entry)
    info = (await flow.async_step_controllers())["description_placeholders"]["room"]
    page = await flow.async_step_native_pairing({"route": "onecta-space_heating"})
    assert not page["data_schema"].schema
    preview = page["description_placeholders"]["preview"]
    for guidance in (info, preview):
        for phrase in (SPACE, "1.x", model_file, "2.x", web_page, no_upgrade):
            assert phrase in guidance
    # Fresh unit feedback makes a proposal available, never automatic authority.
    report(hass, s)
    assert await native_autoconnect.connect(runtime(hass, s))
    assert (await saved(hass, s.entry))["onecta-space_heating"]["status"] == "review_required"
    with pytest.raises(Blocked):
        chosen(hass, s, room(s))
    flow = options(hass, s.entry)
    page = await flow.async_step_native_pairing({"route": "onecta-space_heating"})
    assert page["data_schema"].schema
    await review_heating(hass, s)
    assert (await saved(hass, s.entry))["onecta-space_heating"]["status"] == "needs_commissioning"
    assert chosen(hass, s, room(s)).sensors == (s.esp,)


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


def fixed_home(hass):
    """The same install as its Onecta diagnostics show it: a fixed water temperature, a tank target
    that Onecta may not set, and the models ERLA11DAV3 and EBVH11S23DJ6V."""
    s = v1_home(hass)
    hass.config_entries.async_update_entry(s.entry, data=dict(source_sensor=s.esp, model="erla11dav3"))
    registry = er.async_get(hass)
    row = registry.async_get(s.tank)
    unit = (hass.config_entries.async_get_entry(row.config_entry_id), s.unit)
    models(hass, unit, indoor="EBVH11S23DJ6V", outdoor="ERLA11DAV3")
    s.mode = _role(hass, unit, "sensor", f"{GATEWAY}_climateControlMainZone_setpointMode", "setpointmode", state="fixed")
    hass.states.async_set(s.tank, "heat_pump", dict(
        min_temp=30.0, max_temp=60.0, temperature=50.0, target_temp_step=1.0, supported_features=10,
        operation_list=["off", "heat_pump", "performance"]))
    s.select = _role(hass, (unit[0], NS(id=row.device_id)), "select", f"{row.unique_id}_schedule", None, state="User defined")
    _role(hass, unit, "button", "account_refresh", None, state="unknown")
    for name in ("get_schedule_data", "set_schedule_data"):
        hass.services.async_register("daikin_onecta", name, lambda _call: None)
    return s


async def test_only_the_tank_target_is_missing_and_the_rest_works(hass):
    s = fixed_home(hass)
    row, = np.review_candidates(hass, s.entry, "onecta-hot_water_schedule")
    assert (row["selectable"], row["reason"]) == (False, "waiting")         # DCM has not read the schedule yet
    raw = {s.tank: {"schedules": {"heating": {"scheduleHeatingMode1": {"actions": {}}}}}}
    hass.data.setdefault(ns.KEY, {})[s.tank] = ns.Cloud(NS(schedule_raw=raw))
    assert await native_autoconnect.connect(runtime(hass, s))
    links = await saved(hass, s.entry)
    assert {key: link["feedback"] for key, link in links.items()} == {
        "onecta-space_heating": s.esp, "onecta-hot_water_schedule": s.select, "onecta-hot_water_boost": s.esp}
    assert all(link["status"] == "review_required" for link in links.values())
    await review_heating(hass, s)
    assert all(link["status"] == "needs_commissioning" for link in (await saved(hass, s.entry)).values())
    assert chosen(hass, s, room(s)).backend == "onecta"

    coordinator = NS(entry=s.entry, control=None)
    seen = dhw_target.facts(hass, coordinator, target_c=50.5, source="espaltherma", tank=None)
    assert (seen["target_c"], seen["entity"], seen["reason"]) == (50.5, None, "no_control")
    hass.states.async_set(s.tank, "heat_pump", {**hass.states.get(s.tank).attributes, "supported_features": 11})
    assert dhw_target.facts(hass, coordinator, target_c=50.5, source="espaltherma", tank=None)["entity"] == s.tank


async def test_onecta_names_the_tank(hass):
    """Without the volume there is no reserve, and Smart hot water never starts."""
    s = fixed_home(hass)
    coordinator = NS(hass=hass, entry=s.entry, options={}, energy_setup={})
    assert du.known_tank_litres(coordinator) == 230
    coordinator.options = {"energy_tank": 200}                              # the user's own value comes first
    assert du.known_tank_litres(coordinator) == 200
    coordinator.options = {}
    hass.config_entries.async_update_entry(s.entry, data={**s.entry.data, "model": "epra12eav3"})
    assert du.known_tank_litres(coordinator) is None                        # Onecta shows another heat pump


async def test_the_tank_of_another_heat_pump_does_not_count(hass):
    s = fixed_home(hass)
    coordinator = NS(hass=hass, entry=s.entry, options={}, energy_setup={}, source_type="monolithic", source_entity=s.esp)
    report(hass, s, **{"Unit model": "EBVH11S18DJ6V"})                      # DCM's own source reads a 180 L unit
    assert du.known_tank_litres(coordinator) is None
    coordinator.options = {"energy_tank": 180}
    assert du.known_tank_litres(coordinator) == 180
    coordinator.options = {}
    report(hass, s, **{"Unit model": "EBVH11S23DJ6V"})
    assert du.known_tank_litres(coordinator) == 230

    devices = dr.async_get(hass)
    tank_entry = er.async_get(hass).async_get(s.tank)
    indoor, = [d for d in dr.async_entries_for_config_entry(devices, tank_entry.config_entry_id)
               if ("daikin_onecta", f"{GATEWAY}_indoorUnitHydro") in d.identifiers]
    devices.async_update_device(indoor.id, new_identifiers={("daikin_onecta", "gateway-b_indoorUnitHydro")})
    assert du.known_tank_litres(coordinator) is None                        # the indoor unit hangs on another gateway


@pytest.mark.parametrize("language", ["en", "nl", "fr", "it", "de", "pl"])
async def test_a_fixed_water_temperature_is_explained(hass, language):
    s = fixed_home(hass)
    hass.config.language = language
    await native_autoconnect.connect(runtime(hass, s))
    folder = Path(nc.__file__).parent / "translations"
    text = json.loads((folder / f"{language}.json").read_text(encoding="utf-8"))["common"]
    info = (await options(hass, s.entry).async_step_controllers())["description_placeholders"]
    assert info["heating"] == "- " + text["controller_fixed"]
    assert text["route_review"] in info["room"] and text["route_review"] in info["water"]
    await review_heating(hass, s)
    info = (await options(hass, s.entry).async_step_controllers())["description_placeholders"]
    assert info["heating"] == "- " + text["controller_fixed"]
    assert text["controller_connected"] in info["room"] and text["controller_connected"] in info["water"]
    hass.states.async_set(s.mode, "weather_dependent")
    info = (await options(hass, s.entry).async_step_controllers())["description_placeholders"]
    assert info["heating"] == "- " + text["controller_none"]
