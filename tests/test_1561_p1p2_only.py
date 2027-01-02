"""An installation with only a P1/P2 bridge, and perhaps Onecta, can use native control (#1561).

Values from the live test on an EPRA12EAV3, 23 December 2026. The heat pump
answered every change on the bus within two seconds, without ESPAltherma.
"""
from __future__ import annotations

import sqlite3
import time
from dataclasses import replace
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml import native_space
from custom_components.daikin_cycle_ml import native_p1p2_receipts as receipts
from tests.test_1462_p1p2_gateway import crc8, mqtt_frame
from custom_components.daikin_cycle_ml import native_self_check as check
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.native_fleet import SLOW, State
from custom_components.daikin_cycle_ml.native_observation import key_for, source
from custom_components.daikin_cycle_ml.native_observation import observe as days
from custom_components.daikin_cycle_ml.native_p1p2 import resolve
from custom_components.daikin_cycle_ml.native_profiles import PRICE, ROOM, SUN, identity
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import observe, route_reason
from custom_components.daikin_cycle_ml.native_unit import Follow, same_source, setpoint
from custom_components.daikin_cycle_ml.native_witness import WITNESS
from tests import loop_clock
from tests import test_652_planner_card as card
from tests.test_1006_planner_control import CONTROL
from tests.test_1086_live_provider import blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1461_p1p2_review import site
from tests.test_1463_route_fallback import item as feature
from tests.test_1463_route_fallback import review
from tests.test_1474_control import blocked_case
from tests.test_1535_room_stop import chosen, room

WHOLE = {"unit_of_measurement": "°C"}


def bridge_only(hass, name="fixture"):
    """The heat pump data comes from the bridge: several devices, no ESPAltherma."""
    s = site(hass)
    er.async_get(hass).async_remove(s.source)
    hass.states.async_remove(s.source)
    uid = f"P1P2MQTT_{name}_"
    lwt, mode, dhw = (s.device(f"{name}_{group}") for group in ("LWT", "Mode", "DHW"))
    s.water = s.role(lwt, "sensor", uid + "S1_LWT_Setpoint_1", "water_setpoint", "31.0", **WHOLE)
    s.valve = s.role(mode, "binary_sensor", uid + "S1_Valve_Zone_Main_1", "valve", "on")
    s.shc = s.role(mode, "binary_sensor", uid + "S1_SHC_Tank_1", "shc", "off")
    s.switch = s.role(mode, "switch", uid + "S0_Altherma_On_0", "altherma_on", "on")
    s.boost = s.role(dhw, "switch", uid + "S0_DHW_Boost_0", "boost", "off")
    s.flow = s.role(s.device(name + "_Sensors"), "sensor", uid + "T1_Flow_1", "flow", "26.1")
    hass.config_entries.async_update_entry(s.entry, data=dict(
        source_type="p1p2", p1p2_map={"lw_setpoint": s.water, "flow": s.flow}, model="epra12eav3"))
    s.coordinator.data.source_entity_ids = (s.water, s.flow, s.valve)
    s.space = dict(backend="p1p2", operation="space_heating", target=s.switch, feedback=s.valve)
    return s


@pytest.mark.parametrize("stem", ["HC", "House_West"])
async def test_independent_discovery_names(hass, stem):
    s = bridge_only(hass, "bridge0")
    registry = er.async_get(hass)
    for entity in (s.target, s.readback):
        uid = registry.async_get(entity).unique_id
        registry.async_update_entity(entity, new_unique_id=uid.replace("fixture", "bridge0"))
    for group, entities in (("Mode", (s.switch, s.valve, s.shc)), ("DHW", (s.boost,)),
                            ("LWT", (s.water, s.target, s.readback))):
        device = s.device(f"{stem}_{group}")
        for entity in entities:
            registry.async_update_entity(entity, device_id=device.id)
    registry.async_remove(s.budget)
    budget = s.role(s.device(f"{stem}_Bridge"), "number", "P1P2MQTT_bridge0_S8_Write_Budget_8", "budget", "98")
    for route, expected in (("space_heating", s.valve), ("heating_offset", s.readback)):
        row, = np.review_candidates(hass, s.entry, "p1p2-" + route)
        assert row["selectable"] and row["feedback"] == expected, row
    assert setpoint(hass, s.readback) == s.water
    row, = np.review_candidates(hass, s.entry, "p1p2-hot_water_boost")
    assert row["selectable"] and row["feedback"] == s.shc, row
    registry.async_update_entity(s.boost, device_id=s.device("other_DHW").id)
    with pytest.raises(Blocked, match="independent_feedback_required"):
        np.feedback_for(hass, "p1p2", "hot_water_boost", s.boost)
    origin = identity(hass, s.water)
    assert same_source(hass, identity(hass, s.valve), (origin[5], origin[4]))
    registry.async_update_entity(budget, device_id=s.device("other_Bridge").id)
    row, = np.review_candidates(hass, s.entry, "p1p2-heating_offset")
    assert not row["selectable"]
    cloud = _role(hass, _device(hass, "daikin_onecta", "cloud"), "climate",
                  "gw_climateControlMainZone_leavingWaterOffset", "leaving_water_offset", state="heat")
    with pytest.raises(Blocked, match="independent_feedback_required"):
        np.feedback_for(hass, "onecta", "space_heating", cloud)
    registry.async_update_entity(s.valve, device_id=s.device("other_Mode").id)
    with pytest.raises(Blocked, match="independent_feedback_required"):
        np.feedback_for(hass, "p1p2", "space_heating", s.switch)
    registry.async_update_entity(s.valve, device_id=s.device("invalid_Mode", "unrelated").id)
    with pytest.raises(Blocked, match="independent_feedback_required"):
        np.feedback_for(hass, "p1p2", "space_heating", s.switch)


@pytest.mark.parametrize("wrong", ["malformed", "ambiguous", "other_group", "no_bridge_model", "other_bus", "other_bus_sensor",
                                   "other_mqtt_entry"])
async def test_a_source_without_a_clear_bridge_pairs_nothing(hass, wrong):
    s = bridge_only(hass)
    registry, devices = er.async_get(hass), dr.async_get(hass)
    routes = ("heating_offset", "space_heating", "hot_water_boost")

    def selectable():
        return [row["selectable"] for route in routes for row in np.review_candidates(hass, s.entry, "p1p2-" + route)]

    assert selectable() == [True] * 3
    owner = registry.async_get(s.water).config_entry_id
    if wrong == "malformed":
        registry.async_update_entity(s.water, device_id=s.device("unrelated").id)
    elif wrong == "ambiguous":
        both = devices.async_get_or_create(config_entry_id=owner, model="P1P2MQTT_bridge",
                                           identifiers={("mqtt", "HC_LWT"), ("mqtt", "House_LWT")})
        registry.async_update_entity(s.water, device_id=both.id)
    elif wrong == "other_group":
        registry.async_update_entity(s.water, device_id=s.device("fixture_Sensors").id)
    elif wrong == "no_bridge_model":
        registry.async_update_entity(s.water, device_id=s.device("unrelated_LWT", "ESP32").id)
    elif wrong == "other_bus":
        registry.async_update_entity(s.water, device_id=s.device("other_LWT").id,
                                     new_unique_id="P1P2MQTT_other_S1_LWT_Setpoint_1")
    else:
        if wrong == "other_bus_sensor":     # the same device also has a sensor of the right bus
            source = s.role(s.device("fixture_LWT"), "sensor", "P1P2MQTT_other_S1_LWT_Setpoint_2", "second", "31.0", **WHOLE)
        else:
            broker = MockConfigEntry(domain="mqtt")
            broker.add_to_hass(hass)
            device = devices.async_get_or_create(config_entry_id=broker.entry_id, model="P1P2MQTT_bridge",
                                                 identifiers={("mqtt", "fixture_LWT")})
            source = registry.async_get_or_create("sensor", "mqtt", "P1P2MQTT_fixture_T1_LWT_Setpoint_1",
                                                  config_entry=broker, device_id=device.id).entity_id
        hass.config_entries.async_update_entry(s.entry, data={**s.entry.data, "p1p2_map": {"lw_setpoint": source}})
    assert selectable() == [False] * 3
    with pytest.raises(Blocked, match="bridge_mapping"):
        resolve(hass, s.entry, s.target, s.readback)


@pytest.mark.parametrize("absent", [True, False])
async def test_a_source_other_than_the_water_answer_still_pairs(hass, absent):
    s = bridge_only(hass)
    registry = er.async_get(hass)
    source = s.role(s.device("fixture_LWT"), "sensor", "P1P2MQTT_fixture_S1_LWT_Setpoint_2", "second", "31.0", **WHOLE)
    hass.config_entries.async_update_entry(s.entry, data={**s.entry.data, "p1p2_map": {"lw_setpoint": source}})
    if absent:
        registry.async_remove(s.water)
    else:
        registry.async_update_entity(s.water, disabled_by=er.RegistryEntryDisabler.USER)
    for route in ("heating_offset", "space_heating", "hot_water_boost"):
        row, = np.review_candidates(hass, s.entry, "p1p2-" + route)
        assert row["selectable"], row
    origin = identity(hass, source)
    assert same_source(hass, identity(hass, s.valve), (origin[5], origin[4]))


async def test_room_start_stop_needs_no_espaltherma(hass):
    s = bridge_only(hass)
    assert np.feedback_for(hass, "p1p2", "space_heating", s.switch) == s.valve
    row, = np.review_candidates(hass, s.entry, "p1p2-space_heating")
    assert row["selectable"] and row["feedback"] == s.valve
    await review(hass, s, s.space)
    route = chosen(hass, s, room(s))
    assert (route.backend, route.role, route.sensors) == ("p1p2", "switch", (s.valve,))
    adapter = NS(name=ROOM, standalone=True, hass=hass, owner=NS(field=NS(sources={}, pins={})))
    assert check.confirms(adapter, route)
    # 11:11:21 the switch, 11:11:23 the heat pump.
    hass.states.async_set(s.switch, "off")
    with pytest.raises(Blocked, match="feedback_disagrees"):
        observe(hass, route, time.time())
    hass.states.async_set(s.valve, "off")
    assert observe(hass, route, time.time())[0] == ("off",)
    hass.states.async_set(s.switch, "on")                     # a closed valve alone does not mean "heating off"
    with pytest.raises(Blocked, match="feedback_disagrees"):
        observe(hass, route, time.time())


async def test_onecta_is_confirmed_by_the_bridge(hass):
    s = bridge_only(hass)
    cloud = _device(hass, "daikin_onecta", "cloud")
    climate = _role(hass, cloud, "climate", "gw_climateControlMainZone_leavingWaterOffset", "leaving_water_offset",
                    state="heat")
    tank = _role(hass, cloud, "water_heater", "gw_tank", None, state="heat_pump",
                 operation_list=["heat_pump", "performance"], supported_features=2)
    await review(hass, s, dict(backend="onecta", operation="space_heating", target=climate, feedback=s.valve))
    assert chosen(hass, s, room(s, backend_order="onecta,p1p2,espaltherma_v2")).backend == "onecta"
    assert np.feedback_for(hass, "onecta", "hot_water_boost", tank) == s.shc
    assert np.feedback_for(hass, "p1p2", "hot_water_boost", s.boost) == s.shc
    await review(hass, s, dict(backend="p1p2", operation="hot_water_boost", target=s.boost, feedback=s.shc))
    # ESPAltherma stays the first choice, so a saved connection does not change.
    esp = s.device("ESPAltherma", "ESP32")
    bit = s.role(esp, "binary_sensor", "espaltherma_space_heating_operation_onoff", "space_bit", "on")
    powerful = s.role(esp, "binary_sensor", "espaltherma_powerful_dhw_operation_onoff", "powerful", "off")
    assert np.feedback_for(hass, "onecta", "space_heating", climate) == bit
    assert np.feedback_for(hass, "p1p2", "hot_water_boost", s.boost) == powerful


async def test_a_second_bridge_never_answers(hass):
    s = bridge_only(hass)
    other = s.device("other_Mode")
    second = s.role(other, "binary_sensor", "P1P2MQTT_other_S1_Valve_Zone_Main_1", "other_valve", "on")
    assert np.feedback_for(hass, "p1p2", "space_heating", s.switch) == s.valve
    cloud = _role(hass, _device(hass, "daikin_onecta", "cloud"), "climate",
                  "gw_climateControlMainZone_leavingWaterOffset", "leaving_water_offset", state="heat")
    with pytest.raises(Blocked, match="independent_feedback_required"):       # DCM does not guess
        np.feedback_for(hass, "onecta", "space_heating", cloud)
    origin = identity(hass, s.water)
    scope = origin[5], origin[4]
    assert all(same_source(hass, identity(hass, e), scope) for e in (s.water, s.flow, s.valve))
    assert not same_source(hass, identity(hass, second), scope)
    assert not same_source(hass, None, scope)
    esp = s.role(s.device("ESPAltherma", "ESP32"), "sensor", "espaltherma", "telemetry", "online")
    assert not same_source(hass, identity(hass, esp), scope)
    assert not same_source(hass, origin, identity(hass, esp)[:3:-1])          # only a bridge has groups


async def test_the_offset_through_the_bridge_is_a_route(hass):
    s = bridge_only(hass)
    copy = feature(s, SUN)
    with pytest.raises(Blocked, match="review_required|ambiguous_target|missing_target"):
        chosen(hass, s, copy)
    await review(hass, s, s.pick)
    route = chosen(hass, s, copy)
    assert (route.backend, route.role, route.targets) == ("p1p2", "offset", (s.target,))
    assert route_reason(hass, route, copy) == "p1p2_receipt_unavailable"
    adapter = NS(name=SUN, standalone=True, hass=hass, owner=NS(field=NS(sources={}, pins={})))
    assert not check.confirms(adapter, route)
    assert route.receipt_binding
    # Without the heat pump's own value the bridge would vouch for itself.
    assert not check.confirms(adapter, replace(route, receipt_binding="raw"))
    er.async_get(hass).async_update_entity(s.water, disabled_by=er.RegistryEntryDisabler.USER)
    assert not setpoint(hass, s.readback) and not check.confirms(adapter, route)


async def test_a_hybrid_without_a_zone_valve(hass):
    """#309: EVLQ08CV3 + EHYHBX08AV3. Its bridge has the switch and Climate_Active_Q4, not Valve_Zone_Main."""
    s = bridge_only(hass)
    registry = er.async_get(hass)
    active = s.role(s.device("fixture_Unknown"), "binary_sensor", "P1P2MQTT_fixture_S1_Climate_Active_Q4_1", "active_q4", "on")

    def feedback():
        return np.feedback_for(hass, "p1p2", "space_heating", s.switch)

    def read():
        return native_space.heating(hass, registry.async_get(active), hass.states.get(active), time.time())

    assert feedback() == s.valve                                    # a unit with a valve keeps it
    registry.async_remove(s.valve)
    hass.states.async_remove(s.valve)
    hass.config_entries.async_update_entry(s.entry, data=dict(s.entry.data, model="evlq08cv3"))
    assert feedback() == active
    assert native_space.is_reading(registry.async_get(active)) and read() == "on"
    hass.states.async_set(active, "off")
    with pytest.raises(Blocked, match="feedback_disagrees"):        # off is not "stopped" while the switch is on
        read()
    hass.states.async_set(s.switch, "off")
    assert read() == "off"
    # Another heat pump's bit never answers this switch.
    registry.async_update_entity(active, new_unique_id="P1P2MQTT_other_S1_Climate_Active_Q4_1")
    with pytest.raises(Blocked, match="independent_feedback_required"):
        feedback()


@pytest.mark.parametrize("name", [SUN, PRICE])
async def test_the_water_setpoint_alone_never_confirms_an_offset(hass, name):
    s = bridge_only(hass)
    follow = Follow()
    for offset, water in ((0, 31), (1, 32), (0, 31), (-1, 30), (0, 31)):
        hass.states.async_set(s.water, str(water), WHOLE)
        with pytest.raises(Blocked, match="independent_feedback_required"):
            follow.check(hass, name, s.readback, offset, time.time())


@pytest.mark.parametrize("shown,sent", [(1.0, True), (0.0, False), (3.0, False), (None, False)])
async def test_rescue_reads_the_offset_of_the_bridge(hass, monkeypatch, shown, sent):
    change = dict(entity="climate.x", before=0.0, after=1.0, operation="climate.set_temperature",
                  attribute="temperature")
    state = State("b", phase="standalone", changes=[change], count=1, last=SLOW)
    runtime = NS(hass=hass, journal=None, entry=NS(entry_id="one"), supervised={SUN: 0}, current=lambda: True)
    monkeypatch.setattr(check, "_held", lambda *_: ("raw", state))
    registered = _role(hass, _device(hass, "mqtt", "rescue-fixture"), "climate", "x")
    assert registered == "climate.x"
    pin = list(check.identity(hass, registered))
    monkeypatch.setattr(check, "_pinned", lambda *_: [pin])
    monkeypatch.setattr(check, "_returning", lambda *_: None)
    hass.states.async_set("climate.x", "heat", {"temperature": shown})
    calls = async_mock_service(hass, "climate", "set_temperature")
    assert await check.rescue(runtime, "unit_not_following", SUN) is sent
    assert [c.data["temperature"] for c in calls] == ([0.0] if sent else [])


@pytest.fixture
async def unit(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """The registered integration, with a P1/P2 bridge as its only connection."""
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, *_ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True)
    user, registry = hass_admin_user.id, er.async_get(hass)
    s = bridge_only(hass)
    await hass.config_entries.async_remove(s.entry.entry_id)
    s.entry, s.runtime = entry, runtime
    hass.config_entries.async_update_entry(entry, data={
        **entry.data, "source_type": "p1p2", "p1p2_map": {"lw_setpoint": s.water, "flow": s.flow}, "model": "epra12eav3"})

    def arm(live):
        """What a restart of Home Assistant builds again."""
        coordinator = s.coordinator = entry.runtime_data
        # scan() feeds the readings: the 30 s poll, due in the middle of a slow
        # run, would put the bridge's own sources in their place
        coordinator.update_interval = None
        coordinator._async_unsub_refresh()
        async def no_refresh(*_args, **_kw):
            # The test supplies coherent sample/forecast snapshots; a background
            # fetch from the synthetic devices has no real PV or weather source.
            pass
        monkeypatch.setattr(coordinator, "async_request_refresh", no_refresh)
        monkeypatch.setattr(coordinator, "async_refresh", no_refresh)
        s.runtime = live
        coordinator.source_type = "p1p2"
        coordinator._heat_loss = {"published": True}
        coordinator.indoor_temp_entity = "sensor.indoor"
        coordinator.backtest = {"history_days": 15, "blueprints": {SUN: {"days": 15}}}
        coordinator.solar_plan = {"learning": {"skill": .8}}
        coordinator.energy_setup = {"lines": {"solar": {"forecast_entries": ["pv"]}}}
    s.arm = arm
    arm(runtime)
    cycle = hass.states.get(registry.async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_{entry.entry_id}_cycle_state"))
    now = time.time()
    s.auto = dict(cycle.attributes["automation"], room_c=20, outdoor_c=8, running=True, run_min=90, defrost=False,
                  curve_learning=False, safe_to_adjust=True, solar_boost={"want": True, "boost": dict(
                      start=now - 20, end=now + 7200, extra_k=.6, heat_kwh=6, boost_kwh=1.5, window_spare_kwh=4.2)})

    async def nothing(_runtime):
        pass

    monkeypatch.setattr(receipts, "synchronize", nothing)
    monkeypatch.setattr(receipts.mqtt, "is_connected", lambda _: True)
    s.receiver = None

    def listen():
        pair = np.reviewed_p1p2(hass, entry)
        s.receiver = s.runtime.raw_p1p2 = receipts.Receiver(s.runtime, pair, "P1P2/R/P1P2MQTT/fixture", ZoneInfo("UTC"))
        hass.data.setdefault(receipts.KEY, {})[pair.binding] = s.receiver
        s.receiver.connection(True)
        s.runtime.tracker.state[receipts.PROOF] = {"pair": pair.binding, "up": 1.0, "down": 1.0}

    def bus(offset, water, actual=None):
        if s.receiver is None or water is None:
            return
        now, topic = int(time.time()), s.receiver.topic
        sign = abs(int(offset)) | (16 if offset < 0 else 0)
        tenth = round(water * 10)
        actual = offset if actual is None else actual
        answer_sign = abs(int(actual)) | (16 if actual < 0 else 0)
        raw = bytes.fromhex("400014") + bytes(8) + bytes([answer_sign]) + bytes(6) + bytes([tenth // 10, tenth % 10]) + bytes(2)
        answer = mqtt_frame(now, topic=topic)
        answer.payload = answer.payload.split(b": ")[0] + b": " + (raw + bytes([crc8(raw)])).hex().upper().encode()
        for message in (mqtt_frame(now, topic=topic, budget=100), mqtt_frame(now, topic=topic, offset=sign), answer):
            s.receiver.receive(NS(topic=topic, subscribed_topic=topic, retain=False, qos=0, payload=message.payload.decode()))

    s.listen = listen

    async def scan(offset=None, water=None, tick=2, actual=None):

        coordinator, runtime = s.coordinator, s.runtime
        coordinator.day_plan = {"now": time.time()}
        coordinator.dhw_usage = {"comfort_plan": dict(status="enough", tank_c=45, tank_sample_ts=time.time())}
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        coordinator.data.source_entity_ids = (s.water, s.flow)
        hass.states.async_set(s.flow, "26.1", force_update=True)
        hass.states.async_set(s.budget, "100", force_update=True)
        if offset is not None:
            hass.states.async_set(s.target, "heat", dict(hass.states.get(s.target).attributes, temperature=offset),
                                  force_update=True)
            hass.states.async_set(s.readback, str(offset), WHOLE, force_update=True)
        if water is not None:
            hass.states.async_set(s.water, str(water), WHOLE, force_update=True)
        for _ in range(tick):
            freezer.tick(1)
            if offset is not None:
                bus(offset, water, actual)
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        coordinator.day_plan = {"now": time.time()}
        coordinator.dhw_usage["comfort_plan"]["tank_sample_ts"] = time.time()
        hass.states.async_set(s.flow, "26.1", force_update=True)
        hass.states.async_set(s.budget, "100", force_update=True)
        if offset is not None:
            hass.states.async_set(s.target, "heat", dict(hass.states.get(s.target).attributes, temperature=offset),
                                  force_update=True)
            hass.states.async_set(s.readback, str(offset), WHOLE, force_update=True)
        if water is not None:
            hass.states.async_set(s.water, str(water), WHOLE, force_update=True)
        for _ in range(5):
            hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes, controls={"p1p2": {
                "lwt_offset": s.target, "write_budget": s.budget}}, automation=dict(s.auto)))
            runtime.schedule()
            await hass.async_block_till_done(wait_background_tasks=True)
            outcome = runtime.status["functions"][SUN]
            if outcome not in ("cycle_changed", "installation_changed", "binding_changed"):
                break
        return outcome

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)
    s.scan, s.command, s.cycle_id = scan, command, cycle.entity_id
    assert await scan(0, 31) in ("no_original", "review_required", "advisory_only"), runtime.status
    offered = await np.administer(hass, entry, user, {"action": "review", **s.pick})
    await np.administer(hass, entry, user, {"action": "confirm", **s.pick, "same_physical_pump": True,
                                            "review_token": offered["review_token"]})
    listen()
    s.calls = async_mock_service(hass, "climate", "set_temperature")
    await command("save_profile", **dict(edit(await command("read_profiles"), SUN), mode="act"))
    await scan(0, 31, tick=120)
    for n in range(29):                                      # two weeks of recorded advice
        ts = time.time() - 15 * 86400 + n * 43200
        for stamp in (ts - 1801, ts):
            await hass.async_add_executor_job(
                days, runtime.journal, source(runtime, hass.states.get(cycle.entity_id)), stamp, stamp, 1, 0, True,
                key_for(SUN, {}))
    outcome = await scan(0, 31)
    assert outcome == "awaiting_consent", (outcome, runtime.function_reviews[SUN], runtime.raw_p1p2_blocker)
    assert not s.calls                                       # nothing without the administrator
    view = await command("read_profiles")
    row = view["profiles"][SUN]
    await command("authorize_function", feature=SUN, scope=row["scope"], revision=view["revision"],
                  ticket=row["function"]["ticket"])
    await scan(0, 31)
    assert len(s.calls) == 1, runtime.status
    s.up = s.calls[0].data["temperature"]
    assert s.up > 0
    yield s
    await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_solar_boost_with_only_a_bridge(hass, unit):
    s = unit
    assert await s.scan(s.up, 31) == "unit_not_following"             # its own setting proves nothing
    said = s.runtime.status["function_feedback"][SUN]
    assert (said["state"], said["by"], said["returning"], said["rescue"]) == ("waiting", "p1p2", False, True)
    assert await s.scan(s.up, 31 + s.up) in ("confirmed", "holding")
    assert await s.scan(s.up, 31 + s.up) == "holding" and len(s.calls) == 1
    said = s.runtime.status["function_feedback"][SUN]
    assert (said["state"], said["by"]) == ("confirmed", "p1p2") and 0 < said["seconds"] < 30
    s.auto["solar_boost"] = {"want": False}
    await s.scan(s.up, 31 + s.up, tick=125)
    assert [c.data["temperature"] for c in s.calls] == [s.up, 0]
    assert await s.scan(0, 31 + s.up) == "unit_not_following"
    assert s.runtime.status["function_feedback"][SUN]["returning"] is True
    assert await s.scan(0, 31) in ("confirmed", "water_target_moving")
    assert s.runtime.status["function_feedback"] == {}                # nothing is out any more
    assert not await hass.async_add_executor_job(check._held, s.runtime.journal, SUN)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_heat_pump_that_does_not_follow_gets_the_old_offset_back(hass, unit):
    s = unit
    assert await s.scan(s.up, 31) == "unit_not_following"
    assert await s.scan(s.up, 31, tick=600) == "unit_not_following" and len(s.calls) == 1
    s.runtime.supervised[SUN] = time.time() - check.LOST_S - 1
    await s.scan(s.up, 31)
    assert [c.data["temperature"] for c in s.calls] == [s.up, 0]
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications as notes
    message = notes(hass)[f"dcm_native_{s.entry.entry_id}_offset_restored"]["message"]
    assert "sent your own setting back (0)" in message


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_the_weather_is_no_answer(hass, unit):
    """#1651: the heat pump ignores the command and the weather moves the water by the same step later."""
    s = unit
    assert await s.scan(s.up, 31) == "unit_not_following"
    # An equal weather-only target at +60 s must not be accepted.
    assert await s.scan(s.up, 31 + s.up, tick=60, actual=0) == "unit_not_following"
    for _ in range(3):
        assert await s.scan(s.up, 31 + s.up, tick=200, actual=0) == "unit_not_following"
    s.runtime.supervised[SUN] = time.time() - check.LOST_S - 1
    await s.scan(s.up, 31 + s.up)
    assert [c.data["temperature"] for c in s.calls] == [s.up, 0]
    assert await s.scan(0, 31 + s.up) == "unit_not_following"        # open until the water is back too
    assert await s.scan(0, 31, tick=60) == "unit_not_following"  # target changed independently


async def reload(hass, s):
    """Home Assistant restarts: everything in memory is gone."""
    before = s.runtime
    assert await hass.config_entries.async_reload(s.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    s.arm(s.entry.runtime_data.control.native)
    assert s.runtime is not before and not s.runtime.live.follow.base
    s.listen()


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_restart_between_command_and_answer_confirms_nothing(hass, unit):
    s = unit
    await reload(hass, s)
    # A new receiver has no pre-command S1 baseline. Even a matching setpoint
    # and new offset do not reconstruct that missing proof.
    assert await s.scan(s.up, 31 + s.up) == "unit_not_following"
    assert await s.scan(s.up, 31 + s.up, tick=120) == "unit_not_following"
    assert len(s.calls) == 1
    assert await hass.async_add_executor_job(check._held, s.runtime.journal, SUN)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_command_without_a_stored_start_is_never_confirmed(hass, unit):
    s = unit
    with sqlite3.connect(s.runtime.journal.path) as db:
        assert db.execute("DELETE FROM model_state WHERE key=?", (WITNESS + SUN,)).rowcount == 1
    await reload(hass, s)
    assert await s.scan(s.up, 31) == "unit_not_following"
    assert await s.scan(s.up, 31 + s.up) == "unit_not_following" and len(s.calls) == 1


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_the_failsafe_return_needs_an_answer_too(hass, unit):
    s = unit
    assert await s.scan(s.up, 31 + s.up) in ("confirmed", "holding")
    assert await s.scan(s.up, 32 + s.up) == "holding"                  # colder outside
    hass.states.async_set(s.water, "unavailable")
    s.runtime.supervised[SUN] = time.time() - check.LOST_S - 1
    await s.scan(s.up, tick=40)
    assert [c.data["temperature"] for c in s.calls] == [s.up, 0]
    await reload(hass, s)
    assert await s.scan(0, 32 + s.up) == "unit_not_following"
    assert await s.scan(0, 32) == "unit_not_following"  # restart discarded pre-command evidence


@pytest.mark.parametrize("name", [SUN, PRICE])
async def test_an_offset_sent_back_before_the_answer(hass, name):
    s = bridge_only(hass)
    follow = Follow()
    follow.waiting = {name: {"from": [s.readback, 0.0, 31.0], "step": (0.0, 1.0), "sent": time.time(), "returning": True}}
    hass.states.async_set(s.water, "31", WHOLE)
    with pytest.raises(Blocked, match="independent_feedback_required"):
        follow.check(hass, name, s.readback, 0, time.time())


@pytest.mark.parametrize("name", [SUN, PRICE])
async def test_raw_answer_is_required_for_both_offset_functions(hass, monkeypatch, name):
    s = bridge_only(hass)
    follow, now = Follow(), time.time()
    receiver = NS(pair=NS(feedback=s.readback), answers=[receipts.Answer(now-80, 0, 31), receipts.Answer(now, 0, 31)],
                  reading=lambda _: NS(offset=NS(value=0)), step=None, still=now-80)
    monkeypatch.setattr(receipts, "registered", lambda _hass, binding: receiver if binding == "reviewed" else None)
    assert follow.check(hass, name, s.readback, 0, now, "reviewed") == (s.readback, 0, 31)
    follow.waiting[name] = {"from": [s.readback, 0., 31.], "step": (0., 1.), "sent": now, "returning": False}
    receiver.reading = lambda _: NS(offset=NS(value=1))
    receiver.answers = [receipts.Answer(now+60, 0, 32)]  # weather moved, S1 did not
    with pytest.raises(Blocked, match="unit_not_following"):
        follow.check(hass, name, s.readback, 1, now+60, "reviewed")
    receiver.answers = [receipts.Answer(now+60, 1, 32)]
    receiver.step = receipts.Step(now+59, 0, 1, now+60, 32)
    with pytest.raises(Blocked, match="unit_not_following"):  # too late to link with the command
        follow.check(hass, name, s.readback, 1, now+60, "reviewed")
    receiver.answers = [receipts.Answer(now+2, 1, 32)]
    receiver.step = receipts.Step(now+1, 0, 1, now+2, 32)
    assert follow.check(hass, name, s.readback, 1, now+2, "reviewed") == (s.readback, 1, 32)
    follow.waiting[name].update(returning=True, sent=now+100)
    receiver.reading = lambda _: NS(offset=NS(value=0))
    receiver.answers = [receipts.Answer(now+200, 0, 31)]
    receiver.step = receipts.Step(now+199, 1, 0, now+200, 31)
    assert follow.check(hass, name, s.readback, 0, now+200, "reviewed") == (s.readback, 0, 31)
    receiver.step = None
    receiver.still = now+50
    assert follow.check(hass, name, s.readback, 0, now+200, "reviewed") == (s.readback, 0, 31)


def test_the_card_says_who_confirmed_and_how_long_it_took(monkeypatch):
    now = time.time()
    monkeypatch.setattr(card, "TABS", ("control",))
    told = {
        SUN: dict(state="waiting", by="p1p2", since=int(now) - 20, returning=False, rescue=True),
        PRICE: dict(state="confirmed", by="p1p2", seconds=2),
        ROOM: dict(state="confirmed", by="espaltherma", seconds=28),
    }
    late = {SUN: dict(told[SUN], since=int(now) - 900), ROOM: dict(told[SUN], returning=True)}
    odd = {SUN: dict(state="waiting", by="secret_code", since=None), PRICE: dict(state="confirmed", seconds="x")}
    cases = {}
    for lang in card.LANGS:
        for key, value in (("told", told), ("late", late), ("odd", odd)):
            case = blocked_case("unverified_source", lang)
            case["states"][CONTROL]["attributes"]["native_control"].update(
                mode="off", phase="monitoring", function_feedback=value,
                function_modes=dict.fromkeys((SUN, PRICE, ROOM), "act"),
                functions={PRICE: "holding", ROOM: "feedback_disagrees"},
                migration_phases={SUN: "readback_pending", PRICE: "return_pending", ROOM: "return_pending"})
            cases[lang + key] = case
    screens = card._node(cases)["cases"]
    waits, lates = set(), set()

    def lines(key):
        html = screens[key]["html"]["control"]
        assert "undefined" not in html and "secret_code" not in html and "{n}" not in html
        return {name: html.split(f'data-pc-feature="{name}"')[1].split("</li>")[0].split("data-pc-feedback")[1:]
                for name in (SUN, PRICE, ROOM)}
    for lang in card.LANGS:
        rows = lines(lang + "told")
        assert "P1/P2" in rows[SUN][0] and "2 s · P1/P2" in rows[PRICE][0] and "28 s · ESPAltherma" in rows[ROOM][0]
        # A change that DCM holds needs no action from the user. A deviation does.
        assert "data-pc-next-check" not in rows[PRICE][0] + rows[SUN][0] and "data-pc-next-check" in rows[ROOM][0]
        waits.add(rows[SUN][0])
        rows = lines(lang + "late")
        assert "30" in rows[SUN][0] and "30" not in rows[ROOM][0].split("</small>")[0]
        lates.add(rows[SUN][0])
        assert not lines(lang + "odd")[PRICE]
    assert len(waits) == len(lates) == len(card.LANGS)
