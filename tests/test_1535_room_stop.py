"""#1535: Room start/stop on leaving-water units, through Onecta or P1/P2.

Live install, December 2026: switching the Onecta leaving-water climate shows on
the P1/P2 bus after 2 s and in ESPAltherma's space-heating bit within 65 s. That
bit is only sent when it changes, while the ESP32 keeps sending other values.
"""
from dataclasses import replace
import time
from types import SimpleNamespace as NS

import pytest
from tests import loop_clock
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import native_controllers as nc
from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml import native_profiles as profiles
from custom_components.daikin_cycle_ml import native_observation
from custom_components.daikin_cycle_ml.engine.native_heat_plan import Frame, room_advice, room_release
from custom_components.daikin_cycle_ml.native_actions import Conditions, plan, supported
from custom_components.daikin_cycle_ml.native_fleet import BLIND_S
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from custom_components.daikin_cycle_ml.native_routes import bind, frame_for, observe, route_options
from tests.test_1086_device_reports import wire
from tests.test_1086_fleet import make
from tests.test_1086_live_provider import blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1461_p1p2_review import site
from tests.test_1463_route_fallback import review
from tests.test_1474_options import options

BIT = "espaltherma_space_heating_operation_onoff"


def home(hass, *, onecta=True, bridge=True):
    """ESPAltherma as the source, with the Onecta and bridge controls of the live install."""
    s = site(hass)
    esp = s.device("ESPAltherma", "ESP32")
    s.bit = s.role(esp, "binary_sensor", BIT, BIT, "on")
    s.flow = s.role(esp, "sensor", "espaltherma_flow", "flow", "14.2")
    if onecta:
        s.cloud = _device(hass, "daikin_onecta", "cloud")
        s.climate = _role(hass, s.cloud, "climate", "gw_climateControlMainZone_leavingWaterOffset",
                          "leaving_water_offset", state="heat")
        s.onecta = dict(backend="onecta", operation="space_heating", target=s.climate, feedback=s.bit)
    if bridge:
        s.switch = s.role(s.device("fixture_Mode"), "switch", "P1P2MQTT_fixture_S0_Altherma_On_0", "altherma_on", "on")
        s.p1p2 = dict(backend="p1p2", operation="space_heating", target=s.switch, feedback=s.bit)
    return s


def room(s, **values):
    source = profiles.Source(s.entry.entry_id, s.cycle.entity_id, "scope", None)
    setting = profiles.defaults(ROOM, source)
    setting.update(mode="act", values={**setting["values"], "follow_room_setpoint": False, **values})
    item = profiles.materialize(ROOM, source, setting)
    return replace(item, instance="native." + ROOM, zone="main",
                   inputs=tuple((k, "act" if k == "run_mode" else v) for k, v in item.inputs))


def chosen(hass, s, item, **kw):
    return bind(hass, s.entry, s.cycle, item, "scope", s.coordinator, set(), **kw)


async def test_leaving_water_unit_has_a_route_after_review(hass):
    s = home(hass)
    item = room(s)
    with pytest.raises(Blocked, match="missing_target"):      # was ambiguous_target with nothing to choose from
        chosen(hass, s, item)
    await review(hass, s, s.onecta)
    route = chosen(hass, s, item)
    assert (route.backend, route.role, route.targets, route.sensors, route.reviewed) == (
        "onecta", "climate", (s.climate,), (s.bit,), True)
    assert observe(hass, route, time.time())[0] == ("heat",)
    rows = route_options(hass, s.entry, s.cycle, item, "scope", s.coordinator, set(), pinned=False)
    assert {(r["backend"], r["reason"]) for r in rows if r["operation"] != "primary"} == {
        ("onecta", ""), ("p1p2", "review_required")}


async def test_main_then_backup_and_a_pinned_route_stays(hass):
    s = home(hass)
    await review(hass, s, s.onecta)
    await review(hass, s, s.p1p2)
    onecta_first = room(s, backend_order="onecta,p1p2,espaltherma_v2")
    main = chosen(hass, s, onecta_first)
    assert main.backend == "onecta"
    assert chosen(hass, s, room(s)).backend == "onecta"      # automatic: it switches space heating only (#1653)
    bridge = chosen(hass, s, room(s, backend_order="p1p2,onecta"))
    assert (bridge.backend, bridge.role, bridge.targets, bridge.budget) == ("p1p2", "switch", (s.switch,), s.budget)
    hass.states.async_set(s.climate, "unavailable")
    assert chosen(hass, s, onecta_first).backend == chosen(hass, s, room(s)).backend == "p1p2"
    # A mandate never moves to the other controller by itself.
    assert chosen(hass, s, onecta_first, pinned=main.binding).binding == main.binding
    hass.states.async_set(s.switch, "unavailable")
    with pytest.raises(Blocked, match="target_offline"):      # the real cause, not "no control"
        chosen(hass, s, onecta_first)


async def test_the_unit_must_confirm_and_must_still_report(hass, freezer):
    s = home(hass)
    await review(hass, s, s.onecta)
    route = chosen(hass, s, room(s))
    freezer.tick(1332)                                          # age of the bit on the live install
    now = freezer.time_to_freeze.timestamp()
    with pytest.raises(Blocked, match="untrusted_feedback"):
        observe(hass, route, now)
    hass.states.async_set(s.flow, "14.6", force_update=True)     # the ESP32 is alive, so the bit is current
    now = hass.states.get(s.flow).last_reported.timestamp()
    assert observe(hass, route, now) == (("heat",), now)
    hass.states.async_set(s.climate, "off")
    with pytest.raises(Blocked, match="feedback_disagrees"):     # the cloud says off, the unit does not yet
        observe(hass, route, now)
    hass.states.async_set(s.bit, "off")
    assert observe(hass, route, now + 1)[0] == ("off",)
    for climate, attrs in (("cool", {}), ("heat_cool", {}), ("off", {"assumed_state": True})):
        hass.states.async_set(s.climate, climate, attrs)
        with pytest.raises(Blocked, match="unsupported_operation"):
            observe(hass, route, now + 1)
    hass.states.async_set(s.climate, "off")
    for value, attrs in (("unavailable", {}), ("off", {"retained": True})):
        hass.states.async_set(s.bit, value, attrs)
        with pytest.raises(Blocked, match="untrusted_feedback"):
            observe(hass, route, now + 1)


async def test_only_the_main_zone_and_the_unit_itself(hass):
    s = home(hass)
    other = _role(hass, s.cloud, "climate", "gw_climateControlSecondaryZone_leavingWaterOffset", "leaving_water_offset",
                  state="heat")
    assert [r["target"] for r in np.review_candidates(hass, s.entry, "onecta-space_heating")] == [s.climate]
    with pytest.raises(Blocked, match="unverified_main_zone"):
        np._snapshot(hass, s.entry, {**s.onecta, "target": other})
    wrong = s.role(s.device("fixture_Other"), "switch", "P1P2MQTT_fixture_S0_Altherma_On_0x", "other_on", "on")
    with pytest.raises(Blocked, match="unsupported_operation"):
        np._snapshot(hass, s.entry, {**s.p1p2, "target": wrong})
    s.registry.async_update_entity(s.switch, device_id=s.registry.async_get(wrong).device_id)
    with pytest.raises(Blocked, match="bridge_mapping"):
        np._snapshot(hass, s.entry, s.p1p2)
    s.registry.async_remove(s.bit)
    row, = np.review_candidates(hass, s.entry, "onecta-space_heating")
    assert row["reason"] == "missing" and not row["selectable"]


async def test_group_status(hass):
    s = home(hass)
    await review(hass, s, s.onecta)
    saved = await nc.connections(hass, s.entry)
    status = [nc.adapter_status(hass, s.entry, saved, "room", backend) for backend in ("onecta", "p1p2", "espaltherma_v2")]
    assert status == ["controller_connected", "controller_found", "route_no_control"]
    form = await options(hass, s.entry).async_step_controllers_room()
    assert form["step_id"] == "controllers_room" and "gekoppeld" not in form["description_placeholders"]["now"]


async def test_a_broken_connection_names_its_own_cause(hass):
    s = home(hass, bridge=False)
    await review(hass, s, s.onecta)
    s.registry.async_remove(s.bit)
    with pytest.raises(Blocked, match="inconsistent_registry"):
        chosen(hass, s, room(s))


async def test_an_intact_connection_reports_why_it_cannot_be_used(hass, freezer):
    s = home(hass, bridge=False)
    await review(hass, s, s.onecta)
    hass.states.async_set(s.climate, "cool")
    with pytest.raises(Blocked, match="unsupported_operation"):
        chosen(hass, s, room(s))
    # An unusable neighbour does not prove that the ESP32 still reports.
    hass.states.async_set(s.climate, "heat")
    route = chosen(hass, s, room(s))
    freezer.tick(600)
    for value, attrs in (("unavailable", {}), ("14.6", {"retained": True})):
        hass.states.async_set(s.flow, value, attrs)
        with pytest.raises(Blocked, match="untrusted_feedback"):
            observe(hass, route, freezer.time_to_freeze.timestamp())


async def test_a_used_up_write_budget_is_the_reported_cause(hass):
    s = home(hass, onecta=False)
    await review(hass, s, s.p1p2)
    assert chosen(hass, s, room(s)).backend == "p1p2"
    old = hass.states.get(s.budget)
    hass.states.async_set(s.budget, "1", old.attributes)
    with pytest.raises(Blocked, match="not_ready"):
        chosen(hass, s, room(s))


FRAME = Frame("one", "main", 1, 1, 100, 22, 8, True, 90, False, False, False, True)


@pytest.mark.parametrize("role,old,service", [
    ("climate", "heat", ("climate.set_hvac_mode", {"entity_id": "climate.x", "hvac_mode": "off"})),
    ("switch", "on", ("switch.turn_off", {"entity_id": "switch.x"})),
])
async def test_steps_of_both_controllers_never_start_what_others_stopped(hass, role, old, service):
    s = home(hass)
    item = replace(room(s), entry="one")
    c = Conditions(FRAME, "onecta" if role == "climate" else "p1p2", role, (role + ".x",), (old,), stop_only=True)
    assert supported(item, c)
    step, = plan(item, c, 100)
    assert step.service(False) == service
    assert step.service(True)[1].get("hvac_mode", "on") == old
    cold = replace(c, frame=replace(FRAME, room_c=18, running=False), readings=("off",))
    assert room_advice(cold.frame, (item,), 100) == "consider_start"
    assert plan(item, cold, 100) == ()
    # A room thermostat that DCM found itself keeps its behaviour. A switch is never picked up without a review.
    unreviewed = replace(cold, stop_only=False)
    assert bool(plan(item, unreviewed, 100)) == supported(item, unreviewed) == (role == "climate")


async def test_follow_the_configured_room_setpoint(hass):
    s = home(hass)
    source = profiles.Source(s.entry.entry_id, s.cycle.entity_id, "scope", None)
    row = profiles.present({ROOM: source}, dict(profiles={}, revision=1))[0]["profiles"][ROOM]
    assert row["values"]["follow_room_setpoint"] is True and row["fields"]["follow_room_setpoint"]["group"] == "boolean"
    assert row["values"]["backend_order"] == "p1p2,onecta,espaltherma_v2"
    fixed, follow = replace(room(s), entry="one"), replace(room(s, follow_room_setpoint=True), entry="one")
    assert "follow_room_setpoint" not in dict(fixed.inputs)       # existing profiles keep their digest
    with pytest.raises(Blocked, match="invalid_preferences"):
        room(s, follow_room_setpoint="yes")
    for target, expected in ((21.5, "consider_stop"), (22, "keep_native"), (None, "keep_native"), (45, "keep_native")):
        assert room_advice(replace(FRAME, target_c=target), (follow,), 100) == expected
        assert room_advice(replace(FRAME, target_c=target), (fixed,), 100) == "consider_stop"
    snap = NS(last_sample_ts=1, state="running", last_record=None)
    tracker = NS(coordinator=NS(data=snap), state={"changes": []})
    for origin, wanted in (("entity", 21.5), ("controller", 21.5), ("profile", None), (None, None)):
        auto = {"room_setpoint_c": 21.5, "room_setpoint_source": origin}
        cycle = NS(attributes={"automation": auto}, last_updated=hass.states.get(s.cycle.entity_id).last_updated)
        assert frame_for(tracker, cycle, follow, 1).target_c == wanted


PREFS = dict(setpoint=21, hysteresis=.3, min_off_minutes=45, only_above_turnover=True, turnover_fallback=6, frost_guard=2)


@pytest.mark.parametrize("values,held,prefs,reason", [
    ({}, 9999, {}, ""),
    ({"room_c": 20.6}, 2699, {}, ""),
    ({"room_c": 20.6}, 2700, {}, "demand"),
    ({"outdoor_c": 5.5}, 2700, {}, "demand"),
    ({"outdoor_c": 5.5}, 2700, {"only_above_turnover": False}, ""),
    ({"outdoor_c": 2}, 0, {"only_above_turnover": False}, "frost"),
    ({"room_c": None}, 2700, {}, "sensor"),
    ({"outdoor_c": float("nan")}, 2700, {}, "sensor"),
    ({"room_c": None}, 60, {}, ""),
    ({}, 2700, {"follow_room_setpoint": True}, "sensor"),
])
def test_when_a_stop_ends(values, held, prefs, reason):
    # Hot water, defrost and a manual change make the frame unfit for new steps, not for this one.
    frame = replace(FRAME, running=True, protections_clear=False, manual=True, **values)
    assert room_release(frame, {**PREFS, **prefs}, held) == reason


@pytest.mark.parametrize("mode", ["act", "ask"])
@pytest.mark.parametrize("values,wait", [({"outdoor_c": 1.0}, 0), ({"room_c": None}, 2700)])
async def test_a_held_stop_ends_by_itself(hass, tmp_path, mode, values, wait):
    """Failed on the old code: below the frost guard or without a room value it held for ever."""
    s = await make(hass, tmp_path, ROOM, mode=mode)
    await s.start()
    result = await s.run()
    if mode == "ask":
        result = await s.run(approved=result[4:], approved_at=s.now)
    assert result == "sending"
    s.observe()
    assert await s.run() == "confirmed"
    assert await s.run() == "holding"
    s.now += wait
    c = s.live.conditions
    frame = replace(c.frame, observed=s.now, running=False, protections_clear=False, **values)
    s.live = replace(s.live, conditions=replace(c, frame=frame), permitted=False)
    if "room_c" in values:          # #1620: one missing reading is no broken sensor, ten minutes without it is
        assert await s.run() == "holding"
        s.now += BLIND_S
        s.live = replace(s.live, conditions=replace(c, frame=replace(frame, observed=s.now)))
    assert await s.run() == "returning"
    assert s.calls[-1] == ("climate.set_hvac_mode", {"entity_id": "climate.hp", "hvac_mode": "heat"})


@pytest.mark.parametrize("missing", [{"outdoor_c": None}, {"room_c": None}])
async def test_a_stop_survives_a_restart(hass, tmp_path, missing):
    """#1620, seen on a real installation: off for 67 minutes, a restart, and heating was on again at 21.9 °C.

    Right after the start the outdoor temperature was not there yet."""
    s = await make(hass, tmp_path, ROOM)
    await s.start()
    assert await s.run() == "sending"
    s.observe()
    assert await s.run() == "confirmed"
    s.now += 67 * 60
    c = s.live.conditions
    sent = len(s.calls)

    async def scan(after: float, **values):
        s.now += after
        frame = replace(c.frame, observed=s.now, running=False, **values)
        s.live = replace(s.live, conditions=replace(c, frame=frame))
        return await s.run()

    assert await scan(0, **missing) == "holding"
    assert await scan(BLIND_S - 60, **missing) == "holding"
    assert await scan(60) == "holding"                          # the reading is back: start counting again
    assert await scan(60, **missing) == "holding"
    assert await scan(BLIND_S - 60, **missing) == "holding"
    assert len(s.calls) == sent
    assert await scan(60, **missing) == "returning"


async def test_a_held_start_still_ends_when_the_room_is_warm(hass, tmp_path):
    """An imported thermostat function that turned heating on keeps its own rule."""
    s = await make(hass, tmp_path, ROOM)
    c = s.live.conditions
    cold = replace(c.frame, room_c=18, running=False)
    s.live = replace(s.live, conditions=replace(c, readings=("off",), frame=cold))
    await s.start()
    assert await s.run() == "sending"
    s.observe()
    assert await s.run() == "confirmed"
    s.now += 3600
    c = s.live.conditions
    s.live = replace(s.live, conditions=replace(c, frame=replace(c.frame, observed=s.now)))
    assert await s.run() == "holding"
    s.live = replace(s.live, conditions=replace(c, frame=replace(c.frame, observed=s.now, room_c=22, running=True)))
    assert await s.run() == "returning"


async def test_a_cold_room_after_hot_water_still_asks_in_ask_mode(hass, tmp_path):
    s = await make(hass, tmp_path, ROOM, mode="ask")
    await s.start()
    first = await s.run()
    await s.run(approved=first[4:], approved_at=s.now)
    s.observe()
    await s.run()
    s.now += 2700
    c = s.live.conditions
    s.live = replace(s.live, conditions=replace(c, frame=replace(c.frame, observed=s.now, room_c=20, protections_clear=False)))
    assert (await s.run()).startswith("ask:")
    assert len(s.calls) == 1




@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_reviewed_stop_and_frost_release_through_the_integration(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """Signed reports, administrator, stop through Onecta, confirmation by the unit, release on frost."""
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, _, _, trim, _ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True)
    coordinator, user, now = entry.runtime_data, hass_admin_user.id, time.time()
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    esp = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "esp-unit")})
    bit = er.async_get(hass).async_get_or_create("binary_sensor", "mqtt", BIT, config_entry=mqtt, device_id=esp.id,
                                                 suggested_object_id="heating").entity_id
    climate = _role(hass, _device(hass, "daikin_onecta", "cloud"), "climate",
                    "gw_climateControlMainZone_leavingWaterTemperature", "leaving_water_temperature", state="heat")
    coordinator._heat_loss = {"published": True}
    coordinator.indoor_temp_entity = "sensor.indoor"
    coordinator.backtest = {"history_days": 15, "blueprints": {ROOM: {"days": 15}}}
    coordinator.day_plan = {"now": now}
    cycle = hass.states.get(er.async_get(hass).async_get_entity_id("sensor", "daikin_cycle_ml",
                                                                   f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
    auto = dict(cycle.attributes["automation"], room_c=22, outdoor_c=12, running=True, run_min=90, defrost=False,
                curve_learning=False, safe_to_adjust=True)

    def publish(value):
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        hass.states.async_set(climate, value, force_update=True)
        hass.states.async_set(bit, {"heat": "on", "off": "off"}[value], force_update=True)
        hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes, controls={}, automation=dict(auto)))

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)

    async def scan():
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        return runtime.status["functions"][ROOM]

    try:
        publish("heat")
        pick = dict(backend="onecta", operation="space_heating", target=climate, feedback=bit)
        offered = await np.administer(hass, entry, user, {"action": "review", **pick})
        await np.administer(hass, entry, user, {"action": "confirm", **pick, "same_physical_pump": True,
                                                "review_token": offered["review_token"]})
        await command("save_profile", **dict(edit(await command("read_profiles"), ROOM), mode="act"))
        assert await scan() == "waiting_for_independent_report" or ROOM in runtime.live.routes
        assert runtime.live.routes[ROOM].reviewed and runtime.live.routes[ROOM].targets == (climate,)
        s = await wire(hass, tmp_path, NS(), ROOM, entry.entry_id)
        s.pin.update(split_hybrid=False, expires=now + 3600)
        s.save()
        sequence = 0

        async def report(value):
            nonlocal sequence
            sequence += 1
            freezer.tick(2)
            publish(value)
            await hass.async_block_till_done(wait_background_tasks=True)
            await s.call(dict(channel=await s.call(), sequence=sequence, measured=time.time(), cached=False,
                              rows=[["state", value]], exclusive=True, permitted=True, reserve=100,
                              disinfection_clear=True, settled=False, release=False, rollback=False,
                              curve_request="", last_sync=now))
            return await scan()

        await report("heat")
        assert await report("heat") == "readiness_required"
        for n in range(31):
            ts = now - 15 * 86400 + n * 43200
            for stamp in (ts - 1801, ts):
                await hass.async_add_executor_job(native_observation.observe, runtime.journal, native_observation.source(runtime, cycle), stamp,
                                                  stamp, 1, 0, True, "native.observation." + ROOM)
        assert await scan() == "awaiting_consent", runtime.function_reviews
        view = await command("read_profiles")
        row = view["profiles"][ROOM]
        calls = async_mock_service(hass, "climate", "set_hvac_mode")
        await command("authorize_function", feature=ROOM, scope=row["scope"], revision=view["revision"],
                      ticket=row["function"]["ticket"])
        assert await scan() == "waiting_readback"
        # Standalone monitoring has no confirmed recovery status. Do not infer daytime.
        assert "recovery_pending" not in runtime.status
        assert runtime.status["room_night_disabled"] is False
        assert calls[0].data == {"entity_id": climate, "hvac_mode": "off"}
        assert await report("off") == "holding"
        # Colder than the frost limit, with a warm room: heating comes back at once.
        auto.update(outdoor_c=1, running=False, safe_to_adjust=False)
        await report("off")
        await scan()
        assert len(calls) == 2 and calls[1].data["hvac_mode"] == "heat", runtime.status["functions"]
        await report("heat")
        await scan()
        assert len(calls) == 2 and not trim
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_night_disable_public_proof_fails_closed_after_late_error(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """Real saved room authority, no pending trim command, and a late review failure."""
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, _, _, trim, _ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True)
    coordinator, user, now = entry.runtime_data, hass_admin_user.id, time.time()
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    esp = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "esp-unit")})
    bit = er.async_get(hass).async_get_or_create("binary_sensor", "mqtt", BIT, config_entry=mqtt, device_id=esp.id,
                                                 suggested_object_id="heating").entity_id
    climate = _role(hass, _device(hass, "daikin_onecta", "cloud"), "climate",
                    "gw_climateControlMainZone_leavingWaterTemperature", "leaving_water_temperature", state="heat")
    coordinator._heat_loss = {"published": True}
    coordinator.indoor_temp_entity = "sensor.indoor"
    coordinator.backtest = {"history_days": 15, "blueprints": {ROOM: {"days": 15}}}
    coordinator.day_plan = {"now": now}
    cycle = hass.states.get(er.async_get(hass).async_get_entity_id("sensor", "daikin_cycle_ml",
                                                                   f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
    auto = dict(cycle.attributes["automation"], room_c=22, outdoor_c=12, running=True, run_min=90, defrost=False,
                curve_learning=False, safe_to_adjust=True)

    def publish(value):
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        hass.states.async_set(climate, value, force_update=True)
        hass.states.async_set(bit, {"heat": "on", "off": "off"}[value], force_update=True)
        hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes, controls={}, automation=dict(auto)))

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)

    async def scan():
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        return runtime.status["functions"][ROOM]

    try:
        publish("heat")
        pick = dict(backend="onecta", operation="space_heating", target=climate, feedback=bit)
        offered = await np.administer(hass, entry, user, {"action": "review", **pick})
        await np.administer(hass, entry, user, {"action": "confirm", **pick, "same_physical_pump": True,
                                                "review_token": offered["review_token"]})
        await command("save_profile", **dict(edit(await command("read_profiles"), ROOM), mode="act"))
        assert await scan() == "waiting_for_independent_report" or ROOM in runtime.live.routes
        assert runtime.live.routes[ROOM].reviewed and runtime.live.routes[ROOM].targets == (climate,)
        s = await wire(hass, tmp_path, NS(), ROOM, entry.entry_id)
        s.pin.update(split_hybrid=False, expires=now + 3600)
        s.save()
        sequence = 0

        async def report(value):
            nonlocal sequence
            sequence += 1
            freezer.tick(2)
            publish(value)
            await hass.async_block_till_done(wait_background_tasks=True)
            await s.call(dict(channel=await s.call(), sequence=sequence, measured=time.time(), cached=False,
                              rows=[["state", value]], exclusive=True, permitted=True, reserve=100,
                              disinfection_clear=True, settled=False, release=False, rollback=False,
                              curve_request="", last_sync=now))
            return await scan()

        await report("heat")
        assert await report("heat") == "readiness_required"
        for n in range(31):
            ts = now - 15 * 86400 + n * 43200
            for stamp in (ts - 1801, ts):
                await hass.async_add_executor_job(native_observation.observe, runtime.journal, native_observation.source(runtime, cycle), stamp,
                                                  stamp, 1, 0, True, "native.observation." + ROOM)
        assert await scan() == "awaiting_consent", runtime.function_reviews
        view = await command("read_profiles")
        row = view["profiles"][ROOM]
        calls = async_mock_service(hass, "climate", "set_hvac_mode")
        await command("authorize_function", feature=ROOM, scope=row["scope"], revision=view["revision"],
                      ticket=row["function"]["ticket"])
        assert await scan() == "waiting_readback"
        # Standalone monitoring has no confirmed recovery status. Do not infer daytime.
        assert "recovery_pending" not in runtime.status
        assert runtime.status["room_night_disabled"] is False
        assert calls[0].data == {"entity_id": climate, "hvac_mode": "off"}
        assert await report("off") == "holding"
        from custom_components.daikin_cycle_ml import native_standalone, sensor
        from custom_components.daikin_cycle_ml.native_journal import Record, encode

        # A dormant native trim journal can coexist with the enrolled room
        # controller. Pin that existing, idle migration record for this test;
        # do not activate trim or change equipment authority.
        fixture_summary = runtime.tracker.summary
        full_summary = type(runtime.tracker).summary.__get__(runtime.tracker)
        monkeypatch.setattr(runtime.tracker, "summary", lambda: {**full_summary(), **fixture_summary()})
        control_entity = er.async_get(hass).async_get_entity_id("sensor", "daikin_cycle_ml",
                                                               f"daikin_cycle_ml_{entry.entry_id}_control")
        assert control_entity is not None
        original = encode({"anchor": "native_trim_v1"})
        await runtime.journal.advance(Record(entry.entry_id, original), "shadow")
        monkeypatch.setattr(native_standalone, "retired", lambda *_: False)
        await scan()
        assert runtime.status["recovery_pending"] is False, runtime.status
        assert runtime.status["room_night_disabled"] is True, runtime.status

        def public():
            state = hass.states.get(control_entity)
            assert state is not None
            return state.attributes["native_control"]

        def rendered():
            return sensor._attrs_control(coordinator.data, coordinator)["native_control"]

        assert public()["room_night_disabled"] is True
        assert public()["settings_status"] == "ready"
        first_stamp = rendered()["room_night_confirmed_at"]
        assert first_stamp == time.time()
        freezer.tick(-1)
        assert rendered()["room_night_disabled"] is False
        assert rendered()["room_night_confirmed_at"] is None
        freezer.tick(1)
        assert rendered()["room_night_disabled"] is False  # no revival when the clock catches up
        assert await report("off") == "holding"
        first_stamp = rendered()["room_night_confirmed_at"]
        for malformed in (None, "old", float("inf"), True):
            runtime.status = {**runtime.status, "room_night_confirmed_at": malformed}
            assert rendered()["room_night_disabled"] is False
            await scan()
            assert rendered()["room_night_disabled"] is True
        with monkeypatch.context() as m:
            m.setattr(runtime, "current", lambda: False)
            assert rendered()["room_night_disabled"] is False
        await scan()
        first_stamp = rendered()["room_night_confirmed_at"]
        freezer.tick(2)
        publish("off")
        # An unrelated new report cannot renew the authority confirmation.
        assert rendered()["room_night_confirmed_at"] == first_stamp
        assert await report("off") == "holding"
        assert rendered()["room_night_confirmed_at"] > first_stamp

        # A globally incomplete settings review is deliberately conservative,
        # even if the actual saved ROOM profile is still authorized.
        original_update = profiles.update
        for incomplete in ("deferred", "imported"):
            async def incomplete_review(*args, **kwargs):
                view, enabled = await original_update(*args, **kwargs)
                other = view["profiles"][profiles.PRICE]
                if incomplete == "deferred":
                    other["reason"] = "binding_changed"
                else:
                    other["source"] = "imported"
                return view, enabled
            with monkeypatch.context() as m:
                m.setattr(profiles, "update", incomplete_review)
                await scan()
                assert rendered()["settings_status"] == incomplete
                assert public()["room_night_disabled"] is False
            await scan()
            assert public()["room_night_disabled"] is True

        async def late_failure(*_):
            raise OSError("synthetic late observation failure")
        with monkeypatch.context() as m:
            m.setattr(native_observation, "record", late_failure)
            await scan()
            assert rendered()["settings_status"] == "recovery"
            assert public()["room_night_disabled"] is False
            assert public()["room_night_confirmed_at"] is None
        await scan()
        assert public()["room_night_disabled"] is True

        # A newer normal cycle during inventory cannot republish the old
        # confirmation. The new scan may establish proof again.
        original_inventory = runtime.inventory
        async def newer_cycle(*args):
            result = await original_inventory(*args)
            present = hass.states.get(cycle.entity_id)
            hass.states.async_set(cycle.entity_id, present.state, dict(present.attributes, new_sample=1))
            return result
        with monkeypatch.context() as m:
            m.setattr(runtime, "inventory", newer_cycle)
            async with runtime.lock:
                invalid = await runtime.scan()
                assert invalid["room_night_disabled"] is False
                assert public()["room_night_disabled"] is False
        await scan()
        assert public()["room_night_disabled"] is True

        # Revocation in an awaited post-scan rescue must not publish the
        # already-computed successful status of the earlier generation.
        from custom_components.daikin_cycle_ml import native_trim_self
        original_rescue = native_trim_self.rescue
        async def revoke_after_review(*args):
            result = await original_rescue(*args)
            runtime.invalidate_night_disabled()
            return result
        with monkeypatch.context() as m:
            m.setattr(native_trim_self, "rescue", revoke_after_review)
            await scan()
            assert public()["room_night_disabled"] is False
        await scan()
        assert public()["room_night_disabled"] is True

        # A late source replacement invalidates the scan, not just its age.
        original_record = native_observation.record
        async def replace_source(*args):
            await original_record(*args)
            present = hass.states.get(cycle.entity_id)
            hass.states.async_set(cycle.entity_id, present.state,
                                  dict(present.attributes, configured_entry_id="another_entry"))
        with monkeypatch.context() as m:
            m.setattr(native_observation, "record", replace_source)
            async with runtime.lock:
                invalid = await runtime.scan()
                assert invalid["room_night_disabled"] is False
                assert invalid["room_night_confirmed_at"] is None
                assert public()["room_night_disabled"] is False
        publish("off")
        await scan()
        assert public()["room_night_disabled"] is True

        # A save takes effect before the queued scan can finish. No DB poll or
        # transition in the separate night binary sensor is required.
        import asyncio
        change = edit(await command("read_profiles"), ROOM)
        await scan()
        change["values"] = {**change["values"], "night_hours": "22:00-06:00"}
        entered, release = asyncio.Event(), asyncio.Event()
        original_scan = runtime.scan
        async def wait_scan():
            entered.set()
            await release.wait()
            return await original_scan()
        with monkeypatch.context() as m:
            m.setattr(runtime, "scan", wait_scan)
            try:
                from custom_components.daikin_cycle_ml.native_commission import administer
                # The websocket test helper drains all background tasks; call
                # the same production administrator entry point directly here.
                await administer(runtime, user, dict(change, mode="act", action="save_profile"))
                await asyncio.wait_for(entered.wait(), 2)
                assert public()["room_night_disabled"] is False
                assert public()["room_night_confirmed_at"] is None
            finally:
                release.set()
                await hass.async_block_till_done(wait_background_tasks=True)
        assert public()["room_night_disabled"] is False
        assert public()["room_night_confirmed_at"] is None
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
    from custom_components.daikin_cycle_ml.native_runtime import ROOM_NIGHT_PROOF_SIGNAL
    from homeassistant.helpers.dispatcher import async_dispatcher_send

    unloaded = hass.states.get(control_entity)
    assert unloaded is None or (unloaded.state == "unavailable" and "native_control" not in unloaded.attributes)
    async_dispatcher_send(hass, ROOM_NIGHT_PROOF_SIGNAL.format(entry.entry_id))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(control_entity) is unloaded  # unloaded listener cannot republish
