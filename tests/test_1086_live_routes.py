"""Registry to HA service replay. The only rollout proof here belongs to a simulated device."""
import sqlite3
import time
from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml.native_actions import supported
from custom_components.daikin_cycle_ml.native_fleet import sweep
from custom_components.daikin_cycle_ml.native_live import Adapter, Live, Qualification
from custom_components.daikin_cycle_ml.native_profiles import CURVE, GUARD, HOT, MILD, PRICE, ROOM, SUN, transact
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import bind, frame_for, window
from custom_components.daikin_cycle_ml.native_commission import administer
from tests.test_1086_fleet import make, LEGACY_ORDER
from tests.test_beta2_dhw_move import RAW, SID, _boost
from tests.test_1086_nc1_trim_shadow import prepare, blueprint, real_reload, register, TARGET, BUDGET  # noqa: F401


class Editor:
    def __init__(self, hass):
        self.hass = hass
        self.status = "enabled"

    def state(self, instance, scope):
        return self.status

    async def edit(self, operation, archive):
        assert archive["scope"] == "scope"
        self.status = {"disable": "disabled", "enable": "enabled", "remove_disabled": "absent",
                       "recreate_disabled": "disabled"}[operation]
        if self.status == "absent":
            self.hass.states.async_remove(archive["instance"])
        else:
            self.hass.states.async_set(archive["instance"], "off", {"current": 0, "id": "original"})


async def site(hass, tmp_path, freezer, name=ROOM, mode="act", move=False):
    freezer.move_to("2026-12-14T08:01:30+00:00")
    now = time.time()
    s = await make(hass, tmp_path, name, mode=mode, move=move, settings={"dcm_sensor":"sensor.cycle"})
    s.name, s.editor = name, Editor(hass)
    c = s.live.conditions
    platform = "daikin_onecta" if c.backend == "onecta" else "mqtt"
    bridge = MockConfigEntry(domain=platform)
    bridge.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=bridge.entry_id, identifiers={(platform, "dev")})

    def add(entity, uid=None):
        domain, obj = entity.split(".")
        reg = er.async_get(hass).async_get_or_create(domain, platform, uid or obj, config_entry=bridge,
                                                     device_id=device.id, suggested_object_id=obj)
        assert reg.entity_id == entity

    add("sensor.origin")
    add("sensor.cycle")
    add("number.budget")
    hass.states.async_set("number.budget", "100")
    s.sensors = []
    for i, t in enumerate(c.targets):
        add(t)
        sensor = "sensor.read"+str(i)
        if name == GUARD:
            sensor = t
        else:
            add(sensor, t.split(".")[1]+"_feedback")
        s.sensors.append(sensor)

    def publish(readings):
        for t, sensor, v in zip(c.targets, s.sensors, readings, strict=True):
            attrs = {"min": -10 if name != HOT else 30, "max": 10 if name != HOT else 60}
            if c.role == "performance":
                attrs = {"operation_list": ["off", "heat_pump", "performance"], "supported_features": 2}
            hass.states.async_set(t, "heat" if move else str(v), attrs, force_update=True)
            if t != sensor:
                meta = {"unit_of_measurement": "K" if name in (PRICE, SUN) else "°C"}
                if move:
                    meta["schedules"] = v
                hass.states.async_set(sensor, "ok" if move else str(v), meta, force_update=True)
    s.publish = publish
    publish(c.readings)
    channel = {ROOM:"room_climate", SUN:"lwt_offset", PRICE:"lwt_offset", MILD:"quiet_mode", HOT:"dhw_target"}
    if name == HOT and c.role in ("switch", "performance"):
        channel[HOT] = "dhw_boost" if c.role == "switch" else "dhw"
    controls = {c.backend: {channel.get(name, "unused"): c.targets[0], "write_budget":"number.budget",
                            **{"curve_1_0"+str(i):t for i,t in enumerate(c.targets)}}}
    auto = dict(room_c=c.frame.room_c, outdoor_c=12, running=True, run_min=90, defrost=False, curve_learning=name == GUARD,
                safe_to_adjust=True, price_shift={"want":"preheat","window":{"start": now-50,"end": now+500}},
                solar_boost={"want":name == SUN,"boost":dict(start=now-20,end=now+7200,extra_k=.6,
                            heat_kwh=6,boost_kwh=1.5,window_spare_kwh=4.2)},
                dhw_boost={"want": name == HOT,"boost":{"start_ts":now-50,"end_ts":now+1000}})
    hass.states.async_set("sensor.cycle", "ready", {"automation": auto, "configured_entry_id":"one","controls":controls})
    s.cycle = hass.states.get("sensor.cycle")
    s.legacy = lambda state: hass.states.async_set(s.item.instance, state, {"current":0,"id":"original"})
    s.legacy("off" if name == CURVE else "on")
    hass.data[s.item.instance.split(".")[0]] = NS(get_entity=lambda _: NS(raw_config=s.original))
    s.coordinator = NS(data=NS(last_sample_ts=now), day_plan={"now": now},
                       dhw_usage={"comfort_plan":dict(status="enough",tank_c=40,tank_sample_ts=now)},
                       dhw_tank=NS(water_off=lambda now: None,schedule_raw=RAW,schedule_ts=now,schedule_current=lambda: True),
                       dhw_schedule={"move_plan":{"boost":_boost(now-28890,13)}, "current":{"id":SID,"mode":"heating","enabled":True}})
    s.runtime = NS(hass=hass, entry=NS(entry_id="one",data={"source_sensor":"sensor.origin", "model":"evlq08cv3"}),
                   tracker=NS(coordinator=s.coordinator, state={"changes":[]}, blocked=set))
    s.local = set(c.targets)
    s.stored = (await hass.async_add_executor_job(transact, s.journal, {}, {}))["profiles"]
    s.proof = lambda route: Qualification(route.binding, now+240, True, True, True, True, True, 100,
                                         readiness=True, ram_only=True, disinfection_clear=True, split_hybrid=True,
                                         curve_request="request", editor=s.editor)
    s.owner = Live()
    def certify(**kw):
        s.owner.review(s.runtime, s.cycle, s.stored, s.profiles, s.local, {})
        s.owner.certify(replace(s.proof(s.owner.routes[name]), **kw))
    s.certify = certify
    s.certify()

    async def scan():
        ports = {}
        errors = s.owner.review(s.runtime, s.cycle, s.stored, s.profiles, s.local, ports)
        outcomes = await sweep(s.journal, s.profiles, ports, time.time())
        outcomes.update(errors)
        s.owner.finish(outcomes)
        return outcomes[name]
    s.scan = scan
    return s


@pytest.mark.parametrize("name", LEGACY_ORDER)
async def test_real_registry_routes(hass, tmp_path, freezer, name):
    s = await site(hass, tmp_path, freezer, name)
    s.owner.proofs.clear()
    assert await s.scan() == "qualification_required"
    s.certify()
    disable = async_mock_service(hass, "automation", "turn_off")
    assert await s.scan() == "disabling"
    assert len(disable) == int(name != CURVE)
    s.legacy("off")
    s.owner = Live()
    s.certify()
    assert await s.scan() == "native"
    service = {ROOM:("climate","set_hvac_mode"),MILD:("select","select_option"),
               GUARD:("automation","turn_off")}.get(name, ("number","set_value"))
    calls = async_mock_service(hass, *service)
    assert await s.scan() == "sending"
    assert len(calls) == 1
    assert await s.scan() == "waiting_readback"
    freezer.tick(1)
    s.coordinator.data.last_sample_ts = time.time()
    readings = list(s.live.conditions.readings)
    readings[0] = {GUARD:"off",ROOM:"off",MILD:"Always on",HOT:56,CURVE:-10,SUN:2,PRICE:2}[name]
    s.publish(readings)
    assert await s.scan() == "confirmed"
    assert len(calls) == 1


async def test_live_schedule_and_windows(hass, tmp_path, freezer, monkeypatch):
    from homeassistant.util import dt as dt_util
    from custom_components.daikin_cycle_ml.engine import dhw_move
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_routes.MOVE_AHEAD_S", 86400)   # it is just past midnight
    s = await site(hass, tmp_path, freezer, HOT, move=True)
    local = dt_util.as_local(dt_util.utc_from_timestamp(time.time()))
    s.coordinator.dhw_schedule["move_plan"]["boost"] = _boost(dt_util.start_of_local_day(local).timestamp(), 13)
    a = Adapter(s.owner, s.runtime, s.cycle, HOT, s.stored[HOT], s.profiles[HOT], s.local)
    decision = dhw_move.decide(now=time.time(), **a.read().conditions.move)
    assert decision["want"] == "move", decision["reason"]
    async_mock_service(hass, "automation", "turn_off")
    assert await s.scan() == "disabling"
    s.legacy("off")
    assert await s.scan() == "native"
    calls = async_mock_service(hass, "daikin_onecta", "set_schedule_data")
    assert await s.scan() == "sending"
    assert len(calls) == 1
    s.coordinator.dhw_schedule["move_plan"].clear()
    assert await s.scan() == "waiting_readback"


async def test_an_earlier_run_never_waits_for_the_reserve(hass, tmp_path, freezer, monkeypatch):
    """#1581: the tank runs low before the usual reheat. Heating earlier helps, heating later does not."""
    from homeassistant.util import dt as dt_util
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_routes.MOVE_AHEAD_S", 86400)
    s = await site(hass, tmp_path, freezer, HOT, move=True)
    day = dt_util.start_of_local_day(dt_util.utc_from_timestamp(time.time())).timestamp()
    s.coordinator.dhw_usage["comfort_plan"]["status"] = "low"
    for hour, clear in ((9, True), (13, False)):
        s.coordinator.dhw_schedule["move_plan"]["boost"] = _boost(day, hour)
        found = Adapter(s.owner, s.runtime, s.cycle, HOT, s.stored[HOT], s.profiles[HOT], s.local).read().conditions
        assert found.reserve_clear is clear and found.move["boost"]["start_ts"] == day + hour * 3600


async def test_private_approval(hass, tmp_path, freezer):
    import asyncio
    s = await site(hass, tmp_path, freezer, ROOM, "ask")
    s.runtime.lock = asyncio.Lock()
    s.runtime.current = lambda: True
    s.runtime.schedule = lambda: None
    s.runtime.live = s.owner
    async_mock_service(hass, "automation", "turn_off")
    assert await s.scan() == "disabling"
    s.legacy("off")
    assert await s.scan() == "native"
    calls = async_mock_service(hass, "climate", "set_hvac_mode")

    def fresh():        # new measurements after half an hour
        s.coordinator.data.last_sample_ts = time.time()
        s.publish(list(s.live.conditions.readings))
        s.certify(expires=time.time()+60)

    msg = dict(feature=ROOM, action="function_status")
    assert (await s.scan()).startswith("ask:")
    offer = await administer(s.runtime, "admin", msg)
    assert offer["payload"] == {"entity_id":"climate.hp", "hvac_mode":"off"}
    assert (await s.scan()).startswith("ask:")
    assert offer == s.owner.answer(msg)
    with pytest.raises(Blocked, match="stale_proposal"):
        s.owner.answer(dict(feature=ROOM, action="function_approve", ticket="wrong"))
    s.owner.answer(dict(feature=ROOM, action="function_decline", ticket=offer["ticket"]))
    assert not calls
    assert await s.scan() == "declined"
    freezer.tick(1801)
    fresh()
    assert (await s.scan()).startswith("ask:")
    t = s.owner.answer(msg)["ticket"]
    assert t != offer["ticket"]
    freezer.tick(1801)
    with pytest.raises(Blocked, match="no_current_proposal"):
        s.owner.answer(dict(feature=ROOM, action="function_approve", ticket=t))
    fresh()
    assert (await s.scan()).startswith("ask:")
    s.owner.answer(dict(feature=ROOM, action="function_approve", ticket=s.owner.answer(msg)["ticket"]))
    assert await s.scan() == "sending"
    assert len(calls) == 1
    assert await s.scan() == "waiting_readback"


async def test_live_recovery_and_fences(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer)
    s.runtime.tracker.blocked = lambda: {s.item.instance}
    assert await s.scan() == "competing_owner"
    s.runtime.tracker.blocked = set
    s.certify()
    s.profiles[ROOM]["reason"] = "ambiguous"
    assert await s.scan() == "source_changed_or_busy"
    s.profiles[ROOM]["reason"] = ""
    s.certify(expires=time.time()-1)
    assert await s.scan() == "qualification_required"
    s.certify(retire=True)
    async_mock_service(hass, "automation", "turn_off")
    assert await s.scan() == "disabling"
    s.legacy("off")
    assert await s.scan() == "native"
    assert await s.scan() == "deleting"
    s.owner = Live()
    s.certify(rollback=True)
    assert await s.scan() == "removed"
    assert await s.scan() == "recreating"
    assert await s.scan() == "handback_pending"
    log = async_mock_service(hass, "automation", "turn_on")
    assert await s.scan() == "enabling"
    assert len(log) == 1
    s.legacy("on")
    assert await s.scan() == "restored"
    s.stored[ROOM]["original"]["config"] = "{"
    assert await s.scan() == "incomplete_evidence"


async def test_feedback_and_model_guards(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer, SUN)
    hass.states.async_set(s.sensors[0], "1", {"unit_of_measurement":"K"})
    assert await s.scan() == "feedback_disagrees"
    hass.states.async_set(s.sensors[0], "0", {"retained":True,"unit_of_measurement":"K"})
    assert await s.scan() == "untrusted_feedback"
    s.publish((0,))
    s.certify()
    a = Adapter(s.owner, s.runtime, s.cycle, SUN, s.stored[SUN], s.profiles[SUN], s.local)
    c = a.read().conditions
    now = time.time()
    target = hass.states.get("number.hp")
    assert window(s.item, replace(c, slot=None), {}, target, now, 100, s.coordinator).slot is None
    risk = replace(c, day=dict(c.day, now=now, defrost_shift={
        "reduced_hours":[now], "modeled_input_reduction_kwh":.2}))
    signal = dict(s.cycle.attributes["automation"], dhw_boost={"want":False}, dhw_move={})
    assert window(s.item, risk, signal, target, now, 100, s.coordinator).veto == "defrost_rescheduled"
    reserved = replace(c, day=dict(c.day, rolling={"start":now,"tank_reservations":[now]}))
    assert window(s.item, reserved, signal, target, now, 100, s.coordinator).veto == "hot_water_priority"
    auto = dict(s.cycle.attributes["automation"], dhw_boost={"want":True})
    assert window(s.item, c, auto, target, now, 100, s.coordinator).veto == "hot_water_priority"
    s.coordinator.dhw_usage["comfort_plan"]["status"] = "low"
    assert a.read().conditions.veto == "protect_tank_reserve"
    reg = er.async_get(hass)
    reg.async_update_entity(s.sensors[0], new_unique_id="replacement")
    assert await s.scan() == "missing_or_ambiguous_feedback"


async def test_idle_thermostat_and_decline_cleanup(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer, ROOM, "ask")
    async_mock_service(hass, "automation", "turn_off")
    assert await s.scan() == "disabling"
    s.legacy("off")
    assert await s.scan() == "native"
    assert (await s.scan()).startswith("ask:")
    s.owner.proofs.clear()
    assert await s.scan() == "qualification_required"
    assert not s.owner.offers
    now = time.time()
    s.coordinator.data = NS(last_record={"end_ts": now-3600, "mode":"heating"}, last_sample_ts=now,
                            last_success_ts=now, state="idle")
    auto = dict(s.cycle.attributes["automation"], mode="idle", room_c=18, running=False, safe_to_adjust=False)
    cycle = NS(attributes={"automation":auto}, last_updated=s.cycle.last_updated)
    assert frame_for(s.runtime.tracker, cycle, s.item, now).elapsed_minutes == 60


async def test_certificate_and_notifications(hass, tmp_path, freezer, monkeypatch):
    from custom_components.daikin_cycle_ml.native_live import persistent_notification
    log = []
    monkeypatch.setattr(persistent_notification, "async_create", lambda *a, **k: log.append(k))
    s = await site(hass, tmp_path, freezer)
    grant = s.proof(s.owner.routes[ROOM])
    with pytest.raises(Blocked, match="unknown_route"):
        s.owner.certify(replace(grant, binding="different"))
    s.owner.certify(replace(grant, readiness=False))
    assert await s.scan() == "qualification_required"
    s.owner.notify(hass, "one", {ROOM:"native"})
    s.owner.notify(hass, "one", {ROOM:"native"})
    s.owner.notify(hass, "one", {ROOM:"manual_takeover"})
    assert len(log) == 2 and log[0]["notification_id"] == log[1]["notification_id"]
    s.coordinator.data.source_entity_ids = ("sensor.missing",)
    assert await s.scan() == "ambiguous_source"
    assert not s.owner.proofs


async def test_advice_never_disables(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer, mode="advise")
    log = async_mock_service(hass, "automation", "turn_off")
    assert await s.scan() == "advisory_only"
    assert not log


async def test_live_forecast_replans_and_preserves_return(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer, PRICE)
    now = time.time()
    model = dict(starts=[now], ends=[now+500], heat_kw=[0], room_low_c=[20], room_high_c=[21],
                 modeled_saving=.2, reference_feasible=True, model="measured_heat_arrival")
    s.coordinator.day_plan["delayed_heat_advice"] = model
    disable = async_mock_service(hass, "automation", "turn_off")
    log = async_mock_service(hass, "number", "set_value")
    assert await s.scan() == "forecast_conflict"
    model["reference_feasible"] = False
    assert await s.scan() == "unverified_prediction"
    assert not disable and not log
    model.update(reference_feasible=True, heat_kw=[2])
    assert await s.scan() == "disabling"
    assert len(disable) == 1
    s.legacy("off")
    assert await s.scan() == "native"
    model["heat_kw"] = [0]
    assert await s.scan() == "forecast_conflict"
    assert not log
    model["heat_kw"] = [2]
    assert await s.scan() == "sending"
    freezer.tick(1)
    s.coordinator.data.last_sample_ts = time.time()
    s.publish((2,))
    assert await s.scan() == "confirmed"
    model["heat_kw"] = [0]
    assert await s.scan() == "returning"
    assert log[-1].data["value"] == 0


async def test_legacy_conflict_revokes_proof(hass, tmp_path, freezer):
    import json
    from custom_components.daikin_cycle_ml.native_profiles import CATALOG
    s = await site(hass, tmp_path, freezer, SUN)
    original = s.stored[SUN]["original"].copy()
    configuration = json.loads(original["config"])
    configuration["use_blueprint"]["path"] = "daikin_cycle_ml/"+PRICE+".yaml"
    original.update(instance="automation.other", digest=CATALOG[PRICE], config=json.dumps(configuration))
    s.stored[PRICE] = dict(s.stored[SUN], original=original)
    log = async_mock_service(hass, "automation", "turn_off")
    assert await s.scan() == "resource_in_use"
    assert not log and not s.owner.proofs


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("retire", [False, True])
async def test_runtime_import_and_automatic_handoff(hass, tmp_path, freezer, retire):
    """Use HA's actual automation loader and runtime scan, without injecting a port."""
    import yaml
    entry, cycle, trim = await prepare(hass, tmp_path)
    try:
        runtime = entry.runtime_data.control.native
        row = er.async_get(hass).async_get(TARGET)
        bridge = hass.config_entries.async_get_entry(row.config_entry_id)
        device = dr.async_get(hass).async_get(row.device_id)
        for source in runtime.tracker.coordinator.data.source_entity_ids:
            if er.async_get(hass).async_get(source) is None:
                prior = hass.states.get(source)
                hass.states.async_remove(source)
                assert register(hass, bridge, device, source).entity_id == source
                if prior:
                    hass.states.async_set(source, prior.state, dict(prior.attributes))
        for entity in ("climate.zone", "sensor.zone"):
            register(hass, bridge, device, entity)
            hass.states.async_set(entity, "heat")
        # Same object names alone cannot prove independent room-mode feedback.
        er.async_get(hass).async_update_entity("sensor.zone", new_unique_id="zone_feedback")
        hass.states.async_set(BUDGET, "100")
        controls = {"p1p2": dict(cycle.attributes["controls"]["p1p2"], room_climate="climate.zone", write_budget=BUDGET)}
        auto = dict(cycle.attributes["automation"], running=True, room_c=22, outdoor_c=12, run_min=90,
                    defrost=False, curve_learning=False, safe_to_adjust=True)
        hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes, controls=controls, automation=auto))
        path = "daikin_cycle_ml/"+ROOM+".yaml"
        room = {"id":"testroom","alias":"Testroom","use_blueprint":{"path":path, "input":{
                "house_settings":False,"dcm_sensor":cycle.entity_id,"run_mode":"act","climate_entity":"climate.zone"}}}

        def install():
            dest = tmp_path/"blueprints"/"automation"/path
            dest.write_bytes((blueprint.BP_ROOT/"automation"/path).read_bytes())
            (tmp_path/"configuration.yaml").write_text(yaml.safe_dump({"automation":[trim,room]}))
        await hass.async_add_executor_job(install)
        await hass.services.async_call("automation","reload",{},blocking=True)
        await hass.async_block_till_done(wait_background_tasks=True)
        status = await runtime.scan()
        assert status["functions"][ROOM] == "qualification_required", status
        assert hass.states.is_state("automation.testroom","on")
        assert not runtime.function_ports
        if retire:
            from tests.test_1086_field_recovery import managed_reload
            await managed_reload(hass, runtime, tmp_path, trim, room, freezer)
            return
        grant = Qualification(runtime.live.routes[ROOM].binding, time.time()+180, True, True, True, True, True,
                              100, readiness=True)
        async with runtime.lock:
            with pytest.raises(Blocked, match="installation_changed"):
                runtime.field_evidence("old_load", grant)
            runtime.field_evidence(runtime.generation, grant)
            calls = async_mock_service(hass,"climate","set_hvac_mode")
            assert (await runtime.scan())["functions"][ROOM] == "disabling"
            assert hass.states.is_state("automation.testroom","off")
            assert (await runtime.scan())["functions"][ROOM] == "native"
            assert (await runtime.scan())["functions"][ROOM] == "sending"
            assert len(calls) == 1
            runtime.live.proofs.clear()
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


def with_controls(hass, site, controls):
    attrs = {**site.cycle.attributes, "controls": controls}
    hass.states.async_set(site.cycle.entity_id, site.cycle.state, attrs)
    site.cycle = hass.states.get(site.cycle.entity_id)


async def test_auto_uses_qualified_onecta_for_unsupported_p1p2_offset(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer, PRICE)
    registry = er.async_get(hass)
    onecta = s.cycle.attributes["controls"]["onecta"]
    with_controls(hass, s, {"onecta": onecta, "p1p2": {"lwt_offset": "number.unsupported"}})
    disable = async_mock_service(hass, "automation", "turn_off")
    write = async_mock_service(hass, "number", "set_value")
    s.owner.proofs.clear()
    assert await s.scan() == "qualification_required"
    route = s.owner.routes[PRICE]
    assert (route.backend, route.targets) == ("onecta", ("number.hp",))
    assert not disable and not write
    s.certify()
    assert await s.scan() == "disabling"
    assert len(disable) == 1 and not write
    # A second supported writer is not selected by backend preference, even
    # while the old route is awaiting its acknowledgement.
    with_controls(hass, s, {"onecta": onecta, "p1p2": {"lwt_offset": "climate.same_unit"}})
    assert await s.scan() == "ambiguous_target"
    assert len(disable) == 1 and not write
    selected = replace(s.item, inputs=tuple((key, "number.hp" if key == "control_entity" else val)
                                          for key, val in s.item.inputs),
                       references=(*s.item.references, ("control_entity", "number.hp")))
    route = bind(hass, s.runtime.entry, s.cycle, selected, "scope", s.coordinator, s.local)
    assert route.backend == "onecta"
    assert supported(selected, s.live.conditions)
    assert not supported(replace(selected, references=(*selected.references, ("control_entity", "number.other"))),
                         s.live.conditions)
    # Transport loss doesn't make the other transport an authorized route.
    hass.states.async_set("number.hp", "unavailable")
    with_controls(hass, s, {"onecta": onecta, "p1p2": {"lwt_offset": "number.unsupported"}})
    assert await s.scan() == "target_offline"
    assert len(disable) == 1 and not write
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    device_id = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id,
                                                       identifiers={("mqtt", "verified_new_source")}).id
    source = registry.async_get_or_create("sensor", "mqtt", "p1p2_lw_setpoint", config_entry=mqtt,
                                          device_id=device_id)
    s.runtime.entry.data["p1p2_map"] = {"lw_setpoint": source.entity_id}
    for domain, uid in (("climate", "same_unit"), ("sensor", "same_unit_feedback"), ("number", "p1p2_budget")):
        registry.async_get_or_create(domain, "mqtt", uid, config_entry=mqtt,
                                     device_id=device_id, suggested_object_id=uid)
    hass.states.async_set("climate.same_unit", "heat", {"temperature": 0, "min_temp": -5, "max_temp": 5})
    hass.states.async_set("sensor.same_unit_feedback", "0", {"unit_of_measurement": "K"})
    hass.states.async_set("number.p1p2_budget", "100")
    with_controls(hass, s, {"p1p2": {"lwt_offset": "climate.same_unit", "write_budget": "number.p1p2_budget"}})
    s.legacy("off")
    switch = async_mock_service(hass, "climate", "set_temperature")
    assert await s.scan() == "qualification_required"
    s.certify()
    assert await s.scan() == "route_changed"
    assert len(disable) == 1 and not write and not switch


async def test_esp_uses_supported_dhw_target_instead_of_wrong_domain_p1p2(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer, HOT)
    esp = s.cycle.attributes["controls"]["espaltherma_v2"]
    with_controls(hass, s, {"p1p2": {"dhw_boost": "number.unimplemented"}, "espaltherma_v2": esp})
    route = bind(hass, s.runtime.entry, s.cycle, s.item, "scope", s.coordinator, s.local)
    assert (route.backend, route.role) == ("espaltherma_v2", "target")
    inputs = tuple((k, "switch" if k == "method" else v) for k, v in s.item.inputs)
    with pytest.raises(Blocked, match="ambiguous_target"):
        bind(hass, s.runtime.entry, s.cycle, replace(s.item, inputs=inputs), "scope", s.coordinator, s.local)


async def test_foreign_transport_never_borrows_a_physical_device_link(hass, tmp_path, freezer):
    s = await site(hass, tmp_path, freezer, PRICE)
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "other")})
    source = er.async_get(hass).async_get_or_create("sensor", "mqtt", "p1p2_lw_setpoint",
                                                     config_entry=mqtt, device_id=device.id)
    s.runtime.entry.data["p1p2_map"] = {"lw_setpoint": source.entity_id}
    assert await s.scan() == "device_mismatch"


@pytest.mark.parametrize("name", [MILD, CURVE])
@pytest.mark.parametrize("model", ["", "evlq_fake", "epra12eav3", "ejha_fake"])
async def test_p1p2_model_gate_never_trusts_global_capability(hass, tmp_path, freezer, name, model):
    s = await site(hass, tmp_path, freezer, name)
    s.runtime.entry.data["model"] = model
    with_controls(hass, s, {**s.cycle.attributes["controls"],
                            "p1p2_writes": {"field_settings": "yes", "quiet_mode": "yes"}})
    assert await s.scan() == "p1p2_capability_unverified"


@pytest.mark.parametrize("name", [MILD, CURVE])
async def test_catalogue_split_hybrid_needs_an_independent_qualification(hass, tmp_path, freezer, name):
    s = await site(hass, tmp_path, freezer, name)
    # A recognized model code is not an independent proof or a grant.
    s.runtime.entry.data["model"] = "EVLQ08CV3"
    s.owner.proofs.clear()
    assert await s.scan() == "qualification_required"
    s.certify()
    disable = async_mock_service(hass, "automation", "turn_off")
    assert await s.scan() == "disabling"
    assert len(disable) == int(name == MILD)


@pytest.mark.parametrize("name,key", [(PRICE, "price"), (SUN, "pv")])
async def test_live_stale_inputs_and_incomplete_forecast(hass, tmp_path, freezer, name, key):
    s = await site(hass, tmp_path, freezer, name)
    disabled = async_mock_service(hass, "automation", "turn_off")
    day = s.coordinator.day_plan
    for status in ("cached", "partial", "unavailable"):
        day["input_freshness"] = {key: {"status": status}}
        assert await s.scan() == "unverified_prediction"
        assert not disabled
    day["input_freshness"] = {key: {"status": "fresh"}}
    if name == PRICE:
        now = time.time()
        day["delayed_heat_advice"] = dict(starts=[now], ends=[now+499], heat_kw=[2],
            room_low_c=[20], room_high_c=[21], modeled_saving=.2, reference_feasible=True,
            model="measured_heat_arrival")
        assert await s.scan() == "unverified_prediction"
        assert not disabled
        day["delayed_heat_advice"]["ends"] = [now+500]
    assert await s.scan() == "disabling"
    assert len(disabled) == 1


@pytest.mark.parametrize("name", [PRICE, SUN])
async def test_schedule_changes_before_handoff(hass, tmp_path, freezer, name, monkeypatch):
    from custom_components.daikin_cycle_ml import onecta_heating
    from custom_components.daikin_cycle_ml.engine.heating_schedule import Schedule

    s = await site(hass, tmp_path, freezer, name)
    disabled = async_mock_service(hass, "automation", "turn_off")
    now = time.time()
    end = now + (500 if name == PRICE else 7200)
    monkeypatch.setattr(onecta_heating, "live", lambda coordinator, ts: schedule)
    for schedule in (Schedule((), 0), Schedule(((now-1, 18), (end, 21)), 21),
                     Schedule(((now-1, 21), (end-1, 18)), 21)):
        assert await s.scan() == "heating_schedule"
        assert not disabled and not s.calls
    schedule = Schedule(((now-1, 21), (end, 18)), 21)
    assert await s.scan() == "disabling"
    s.legacy("off")
    assert await s.scan() == "native"
    schedule = Schedule((), 0)
    assert await s.scan() == "heating_schedule"
    assert len(disabled) == 1 and not s.calls


async def test_notification_consent_is_bound_to_the_actual_adapter(hass, tmp_path, freezer):
    """The live adapter reads the separate consent only for an eligible known route."""
    from dataclasses import replace

    from custom_components.daikin_cycle_ml.native_actions import Change

    s = await site(hass, tmp_path, freezer, ROOM, "ask")
    s.owner.configure_notification_ask(True)
    async_mock_service(hass, "automation", "turn_off")
    assert await s.scan() == "disabling"
    s.legacy("off")
    assert await s.scan() == "native"
    calls = async_mock_service(hass, "climate", "set_hvac_mode")
    adapter = Adapter(s.owner, s.runtime, s.cycle, ROOM, s.stored[ROOM], s.profiles[ROOM], s.local)
    change = Change("climate.hp", "heat", "off", "climate.set_hvac_mode", "hvac_mode")
    adapter.notice_offer("missing-offer", change, False)
    assert not s.owner.notification_intents()
    assert (await s.scan()).startswith("ask:")
    (intent,) = s.owner.notification_intents()
    adapter.notice_offer("foreign-route", replace(change, entity="climate.foreign"), False)
    assert s.owner.notification_intents() == (intent,)
    result = s.owner.notification_answer(ROOM, intent.ticket, False)
    assert result["status"] == "declined"
    assert await s.scan() == "declined"
    # A new short ticket for the same long-lived declined basis is still
    # refused and withdrawn by the live adapter.
    adapter.offer("fresh-observation-ticket", change, False)
    with pytest.raises(Blocked, match="declined"):
        adapter.notice_offer(intent.basis, change, False)
    assert ROOM not in s.owner.offers
    assert not calls

    # Start a fresh qualified simulated adapter. Approval supplies a timestamp
    # to the next evidence read but does not issue a service call by itself.
    s.owner = Live()
    s.owner.configure_notification_ask(True)
    s.certify()
    assert (await s.scan()).startswith("ask:")
    (intent,) = s.owner.notification_intents()
    assert s.owner.notification_answer(ROOM, intent.ticket, True)["status"] == "approved"
    adapter = Adapter(s.owner, s.runtime, s.cycle, ROOM, s.stored[ROOM], s.profiles[ROOM], s.local)
    evidence = adapter.read()
    assert evidence.approved_intent == intent.basis
    assert evidence.approved_at == time.time()
    assert not calls
