"""Backend priority, water reviews, independent reports and public display (#1508)."""
from dataclasses import replace
from types import SimpleNamespace as NS
import time

import pytest
from homeassistant.components.water_heater import WaterHeaterEntityFeature

from custom_components.daikin_cycle_ml import native_profiles as profiles
from custom_components.daikin_cycle_ml.engine.native_feature_advice import Opportunity
from custom_components.daikin_cycle_ml.engine.native_heat_plan import Frame
from custom_components.daikin_cycle_ml.native_actions import Conditions, plan, supported
from custom_components.daikin_cycle_ml.native_coordination import water_pair, trim_available
from custom_components.daikin_cycle_ml.native_pairing import review_candidates
from custom_components.daikin_cycle_ml.native_profiles import HOT, PRICE, SUN, TRIM
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import observe, route_reason, tank_grid
from custom_components.daikin_cycle_ml.native_standalone import route
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1338_native_pairing import _esp, _onecta
from tests.test_1461_p1p2_review import site, confirm, attach_receipts
from tests.test_1463_route_fallback import item, review, select


@pytest.mark.parametrize("name", [TRIM, HOT, SUN, PRICE])
def test_order_round_trip_and_old_settings(name):
    source = profiles.Source("unit", "sensor.cycle", "scope", None)
    old = profiles.defaults(name, source)
    presentation, _ = profiles.present({name:source}, dict(profiles={}, revision=1))
    row = presentation["profiles"][name]
    assert row["values"]["backend_order"] == "p1p2,onecta,espaltherma_v2"
    assert len(row["fields"]["backend_order"]["choices"]) == 7
    old_copy = profiles.materialize(name, source, old)
    assert profiles.materialize(name, source, row) == old_copy
    for order in profiles.ORDER.choices[1:]:
        row["values"]["backend_order"] = order
        assert dict(profiles.materialize(name, source, row).inputs)["backend_order"] == order
    row["values"]["backend_order"] = "onecta,onecta,p1p2"
    with pytest.raises(Blocked, match="invalid_preferences"):
        profiles.materialize(name, source, row)


async def test_heating_manual_order_fixed_ram_and_pin(hass, monkeypatch, freezer):
    s = site(hass)
    await confirm(hass, s)
    attach_receipts(hass, s, monkeypatch, freezer)
    _, _, cloud = _onecta(hass)
    hass.states.async_set(cloud["target"], "1", dict(device_class="temperature_delta", min=-10, max=10, step=1))
    await review(hass, s, cloud)
    order = "onecta,espaltherma_v2,p1p2"
    for name in (SUN, PRICE):
        assert select(hass, s, item(s, name, backend_order=order)).backend == "onecta"
    assert route(s.rt, s.cycle, order=order)[0] == "onecta"
    hw = _device(hass, "mqtt", "heating-esp")
    target = _role(hass, hw, "number", "espaltherma_lwt_target", state="31", ram_only=True,
                   unit_of_measurement="°C", min=25, max=40, step=1)
    actual = _role(hass, hw, "sensor", "espaltherma_lwt_target_feedback", state="31", unit_of_measurement="°C")
    await review(hass, s, dict(backend="espaltherma_v2", operation="heating_target", target=target, feedback=actual))
    order = "espaltherma_v2,p1p2,onecta"
    assert route(s.rt, s.cycle, order=order)[0] == "p1p2"
    hass.states.async_set(s.cycle.entity_id, "idle", {"controls":{"unit_control":{"setpoint_mode":"fixed"}}})
    cycle = hass.states.get(s.cycle.entity_id)
    assert route(s.rt, cycle, order=order)[0] == "espaltherma_v2"
    hass.states.async_set(actual, "unavailable")
    assert route(s.rt, cycle, order=order)[0] == "p1p2"


def tank(s):
    d = s.device("fixture_DHW")
    target = s.role(d, "climate", "P1P2MQTT_fixture_S0_DHW_Setpoint_0", "water_target", "heat",
                    min_temp=30, max_temp=60, target_temp_step=1, temperature=48, temperature_unit="°C")
    sensor = s.role(d, "sensor", "P1P2MQTT_fixture_S1_DHW_Setpoint_1", "water_read", "48", unit_of_measurement="°C")
    return dict(backend="p1p2", operation="hot_water_target", target=target, feedback=sensor)


async def test_tank_priority_budget_and_restoration(hass):
    s = site(hass)
    pick = tank(s)
    candidates = review_candidates(hass, s.entry, "p1p2-hot_water_target")
    assert candidates[0]["selectable"] and candidates[0]["feedback"] == pick["feedback"]
    await review(hass, s, pick)
    _, esp = _esp(hass)
    hass.states.async_set(esp["target"], "47", {"ram_only":True})
    await review(hass, s, esp)
    copy = item(s, HOT, strategy="extra", peak_limit_kw=0, min_write_budget=10, boost_k=5)
    selected = select(hass, s, copy)
    assert selected.backend == "p1p2" and selected.role == "target" and selected.budget == s.budget
    assert tank_grid(hass.states.get(pick["target"])) == (30,60,1)
    now = time.time()
    frame = Frame(s.entry.entry_id, "main", 1, 1, now, 21, 4, True, 45, False, False, False, True)
    slot = Opportunity("p1p2","target",48,30,60,now-30,now+300,"boost",True,True,
                       tank_c=38,ram_only=True,bridge_budget=90)
    state = Conditions(frame,"p1p2","target",selected.targets,(48,),slot=slot,reserve_clear=True,disinfection_clear=True)
    assert supported(copy, state)
    change, = plan(copy,state,now)
    assert change.service(False) == ("climate.set_temperature", dict(entity_id=pick["target"], temperature=53))
    assert change.service(True)[1]["temperature"] == 48
    learned = replace(copy,inputs=(*copy.inputs,("learned_water", True)))
    assert plan(learned,replace(state,slot=replace(slot,maximum=53),tank_request="tank:learned:1"),now) == (change,)
    assert not plan(copy,replace(state,disinfection_clear=False),now)
    hass.states.async_set(s.budget, "1")
    assert select(hass,s,copy).backend == "espaltherma_v2"
    assert select(hass,s,copy,pinned=selected.binding) == selected
    hass.states.async_set(pick["feedback"], "49", {"unit_of_measurement":"°C"})
    assert route_reason(hass,selected,copy) == "feedback_disagrees"
    assert select(hass,s,copy).backend == "espaltherma_v2"


async def test_separate_esp_bit_for_mode_boost(hass):
    s = site(hass)
    d = s.device("fixture_DHW")
    pump = s.device("ESPAltherma", "ESP32")
    switch = s.role(d, "switch", "P1P2MQTT_fixture_S0_DHW_Boost_0", "boost", "off")
    bit = s.role(pump, "binary_sensor","espaltherma_powerful_dhw_operation_onoff", "powerful", "off")
    await review(hass,s,dict(backend="p1p2",operation="hot_water_boost",target=switch,feedback=bit))
    cloud = _device(hass,"daikin_onecta","tank")
    target = _role(hass,cloud,"water_heater","heater",state="heat_pump",
                   operation_list=["heat_pump","performance"],supported_features=WaterHeaterEntityFeature.OPERATION_MODE)
    await review(hass,s,dict(backend="onecta",operation="hot_water_boost",target=target,feedback=bit))
    auto = item(s,HOT,strategy="extra")
    assert select(hass,s,auto).targets == (switch,)
    backup = select(hass,s,item(s,HOT,strategy="extra",backend_order="onecta,p1p2,espaltherma_v2"))
    assert backup.targets == (target,)
    hass.states.async_set(bit,"on")
    with pytest.raises(Blocked,match="feedback_disagrees"):
        observe(hass,backup,time.time())
    hass.states.async_set(target,"performance",dict(hass.states.get(target).attributes))
    assert observe(hass,backup,time.time())[0] == ("performance",)
    hass.states.async_set(bit,"unknown")
    assert route_reason(hass,backup,auto) == "untrusted_feedback"


def test_serial_mixed_ownership():
    permit = dict(binding="water",tank_backend="onecta",tank_role="performance",
                  tank_target="water_heater.tank",feedback="binary_sensor.boost")
    archive = {HOT:dict(original=None, permit=permit)}
    assert water_pair(archive,{}) == "water"
    runtime = NS(water_binding="water",water_target=permit["tank_target"],
                 water_sensor=permit["feedback"],live=NS(adapters={HOT:1}))
    data = dict(target="climate.offset",inputs=dict(backend="p1p2"))
    assert trim_available(runtime,None,data,"sensor.deviation")
    assert not trim_available(runtime,None,data,permit["feedback"])
    assert not trim_available(runtime,None,dict(data,target=permit["tank_target"]),"sensor.other")
    runtime.live.adapters[SUN] = 1
    assert not trim_available(runtime,None,data,"sensor.other")


def test_device_label_instead_of_owner(monkeypatch):
    from tests.test_1474_control import blocked_case, CONTROL, card
    monkeypatch.setattr(card,"TABS",("control",))
    cases = {}
    for mode in ("advise","act"):
        case = cases[mode] = blocked_case("device_mismatch","nl")
        attrs = case["states"][CONTROL]["attributes"]["native_control"]
        attrs.update(function_modes={HOT:mode},requested_modes={HOT:"act"},function_backends={HOT:"onecta"})
    rendered = card._node(cases)["cases"]
    for mode,label in (("advise","Onecta · geen actieve aansturing"),("act","Aangestuurd via Onecta")):
        html = rendered[mode]["html"]["control"].split('data-pc-feature="smart_hot_water"')[1].split("</li>")[0]
        assert label in html and "Eigenaar niet geverifieerd" not in html and "data-pc-disclosure" in html


async def test_schedule_requires_matching_independent_snapshot(hass):
    from custom_components.daikin_cycle_ml.native_routes import route_options

    s = site(hass)
    cloud = _device(hass,"daikin_onecta","tank")
    schedules = {"heat":{"1":{"days":{}}}}
    target = _role(hass,cloud,"water_heater","tank",state="heat_pump",schedules=schedules)
    reading = _role(hass,cloud,"sensor","tank_feedback",state="ok",schedules=schedules)
    pick = dict(backend="onecta",operation="hot_water_schedule",target=target,feedback=reading)
    assert review_candidates(hass,s.entry,"onecta-hot_water_schedule")[0]["selectable"]
    await review(hass,s,pick)
    s.coordinator.dhw_tank = NS(water_off=lambda now: None, schedule_raw={target:{"schedules":schedules}})
    copy = item(s,HOT,strategy="move")
    selected = select(hass,s,copy)
    assert selected.role == "schedule" and selected.targets == (target,)
    assert route_options(hass,s.entry,s.cycle,copy,"scope",s.coordinator,set(),pinned=False)[-1]["reason"] == ""
    hass.states.async_set(reading,"ok",{"schedules":{"other":{}}})
    assert route_reason(hass,selected,copy) == "feedback_disagrees"
    assert select(hass,s,copy,pinned=selected.binding) == selected
    s.coordinator.dhw_tank.schedule_raw = {"water_heater.other":{"schedules":schedules}}
    with pytest.raises(Blocked):
        select(hass,s,copy)


async def test_grant_keeps_tank_channels(hass):
    import asyncio
    from unittest.mock import AsyncMock
    from custom_components.daikin_cycle_ml.native_commission import administer

    s = site(hass)
    await review(hass,s,tank(s))
    chosen = select(hass,s,item(s,HOT,strategy="extra"))
    saved = AsyncMock(return_value={})
    rt = NS(current=lambda: True,lock=asyncio.Lock(),journal=NS(read=AsyncMock(return_value=None)),
            function_reviews={HOT:dict(revision=7,ticket="ok",until=time.monotonic()+80,binding=chosen.binding)},
            enrolled=set(),transfer=None,function_ports={},preferences=saved,
            live=NS(routes={HOT:chosen},adapters={}))
    await administer(rt,"user",dict(action="authorize_function",feature=HOT,revision=7,ticket="ok"))
    grant = saved.await_args.args[0]["_grant"]
    assert grant["tank_backend"] == "p1p2" and grant["tank_role"] == "target"
    assert grant["tank_target"] == chosen.targets[0] and grant["feedback"] == chosen.sensors[0]


async def test_scoped_candidates_and_pins(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import native_routes as nr

    s = site(hass)
    copy = item(s,HOT,strategy="extra")
    s.cycle = NS(entity_id=s.cycle.entity_id,attributes={"controls":{"p1p2":{"dhw_boost":"switch.power"},
                  "onecta":{"dhw":"water_heater.tank"},"espaltherma_v2":{"dhw_target":"number.hot"}}})
    def candidates(*args, **kw):
        backend = dict(args[3].inputs).get("backend")
        if backend == "onecta":
            return nr.Route("onecta","performance",("water_heater.tank",),("sensor.mode",),"","cloud")
        if backend == "p1p2":
            return nr.Route("p1p2","switch",("switch.power",),("sensor.active",),"number.budget","local")
        raise Blocked("ambiguous_target")
    monkeypatch.setattr(nr,"_bind",candidates)
    monkeypatch.setattr(nr,"route_reason",lambda *args:"")
    assert select(hass,s,copy).binding == "local"
    assert select(hass,s,copy,pinned="cloud").backend == "onecta"
    picked = item(s,HOT,strategy="extra",backend_order="onecta,p1p2,espaltherma_v2")
    assert select(hass,s,picked).binding == "cloud"
    args=(hass,s.entry,s.cycle,picked,"scope",s.coordinator,set())
    assert nr.route_options(*args,pinned=False)[1]["backend"] == "onecta"
    # A unique primary may also be found by the same adapter-scoped probe.
    with monkeypatch.context() as scoped:
        scoped.setattr(nr, "_bind", lambda *a, **k: candidates(*a, **k) if k else
                       nr.Route("onecta","performance",("water_heater.tank",),("sensor.mode",),"","cloud"))
        rows = nr.route_options(*args, pinned=False)
        assert rows.count(dict(backend="onecta", operation="performance", reason="")) == 1
    monkeypatch.setattr(nr,"route_reason",lambda *args:"stale")
    with pytest.raises(Blocked,match="ambiguous_target"):
        select(hass,s,copy)
    monkeypatch.setattr(nr,"_bind",lambda *a,**k: (_ for _ in ()).throw(Blocked("shared_installation")))
    with pytest.raises(Blocked,match="shared_installation"):
        nr.scoped_choices(*args)


async def test_fixed_mode_without_a_verified_ram_target(hass):
    s = site(hass)
    with pytest.raises(Blocked,match="missing_or_ambiguous_feedback"):
        route(s.rt,NS(attributes={"controls":{"unit_control":{"setpoint_mode":"fixed"}}}))


def test_device_projection_distinguishes_blocked_schedule_from_control():
    import json
    selection = json.dumps(dict(scope="A", inputs=dict(backend="p1p2"),target="climate.private"))
    profile = dict(scope="B", source="native", reason="")
    profiles.trim_device(profile,selection)
    assert "device" not in profile
    profile["scope"] = "A"
    profiles.trim_device(profile,selection)
    assert profile["device"] == dict(backend="p1p2",targets=["climate.private"])
    names = profiles.display_backends({HOT:{"values":{"strategy":"move"}}},{HOT:{}},{},selection)
    assert names == {HOT:"onecta",TRIM:"p1p2"}
    assert profiles.display_backends({HOT:{"values":{"strategy":"extra"}}},{HOT:{}},
                                     {HOT:NS(backend="espaltherma_v2")},"") == {HOT:"espaltherma_v2"}


async def test_tank_grid_and_readiness_input(hass, monkeypatch):
    from custom_components.daikin_cycle_ml.native_routes import _learned_window
    from custom_components.daikin_cycle_ml import native_enrollment as admission

    s = site(hass)
    pick = tank(s)
    await review(hass,s,pick)
    copy = item(s,HOT,strategy="extra",learned_water=True,peak_limit_kw=0,min_write_budget=10,boost_k=5)
    selected = select(hass,s,copy)
    now = time.time()
    frame = Frame(s.entry.entry_id,"main",1,1,now,21,4,True,45,False,False,False,True)
    state = Conditions(frame,"p1p2","target",selected.targets,(48,),reserve_clear=True,disinfection_clear=True)
    target = hass.states.get(pick["target"])
    water = dict(tank_c=35, learned_window=dict(start_ts=now,end_ts=now+500,as_of=now,
                                                  reheat_ts=now,target_c=52))
    verified = _learned_window(copy,state,target,now,90,dict(comfort_plan=water,hp_max_tank_c=58, hp_max_proven_tank_c=58),True)
    assert verified.slot.maximum == 52
    esp = replace(verified,backend="espaltherma_v2",targets=("number.esp",),
                  slot=replace(verified.slot,backend="espaltherma_v2"))
    assert plan(copy,esp,now)[0].service(False)[0] == "number.set_value"
    def validate(_hass, _coordinator, controls):
        assert controls["p1p2"]["dhw_target"] == pick["target"]
        assert controls["p1p2"]["write_budget"] == s.budget
        raise Blocked("no_authority")
    monkeypatch.setattr(admission,"readiness",validate)
    runtime = NS(hass=hass,live=NS(routes={HOT:selected}),tracker=NS(coordinator=s.coordinator))
    with pytest.raises(Blocked,match="no_authority"):
        await admission.qualify(NS(name=HOT,runtime=runtime,cycle=s.cycle),NS(conditions=verified,permitted=True),{},{})


def test_solver_step_default_is_limited_to_numeric_targets():
    from homeassistant.core import State

    numeric = State("number.tank", "47", {"min": 30, "max": 60})
    climate = State("climate.tank", "heat", {"min_temp": 30, "max_temp": 60})
    assert tank_grid(numeric) == (30, 60, None)
    assert tank_grid(numeric, number_step=1) == (30, 60, 1)
    assert tank_grid(climate, number_step=1) == (30, 60, None)
    assert tank_grid(State("number.tank", "47", {"step": 0}), number_step=1)[2] == 0
