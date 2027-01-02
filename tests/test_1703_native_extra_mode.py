"""Native Extra mode follows a matched, bounded planner slot without EMHASS."""
import datetime as dt
from dataclasses import replace
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import dhw_usage, native_actions, native_routes
from homeassistant.core import State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_1355_routes import HOT, route_conditions, standalone_site


@pytest.mark.parametrize("backend,role", [("p1p2", "switch"), ("onecta", "performance")])
@pytest.mark.parametrize("mode", ["ask", "act"])
async def test_native_mode_boost_without_emhass(hass, tmp_path, backend, role, mode):
    site = await standalone_site(hass, tmp_path, HOT, role, mode)
    site.item = replace(site.item, zone="main")
    now = site.now
    base = route_conditions(site, HOT, backend, role)
    base = replace(base, frame=replace(base.frame, observed=now), slot=None, boost_limit_c=52)
    target = State(base.targets[0], base.readings[0])
    block = dict(kind="boost", start_ts=now, end_ts=now+600, reheat_ts=now+1200, target_c=52)
    schedule = dict(source="schedule", current={"enabled": True}, ts=now, boost_plan={"boost": block})
    water = dict(status="enough", tank_sample_ts=now, tank_c=40)
    usage = dict(comfort_plan=water, hp_max_tank_c=55, hp_max_proven_tank_c=55)
    tank = SimpleNamespace(water_off=lambda now: None, schedule_current=lambda: True, fresh_setpoint=lambda now: (50, "espaltherma"))
    coord = SimpleNamespace(dhw_usage=usage, dhw_schedule=schedule, dhw_tank=tank)
    auto = dict(dhw_boost=dict(want=True, boost=dict(block)))

    def evaluate(c=base, revision=None):
        return native_routes.window(site.item, c, auto, target, now, 100, coord, revision)

    assert evaluate().tank_request.startswith("tank:extra:")
    assert native_actions.plan(site.item, evaluate(), now)
    assert not native_actions.plan(site.item, evaluate(replace(base, boost_limit_c=None)), now)
    assert not native_actions.plan(site.item, evaluate(replace(base, boost_limit_c=53)), now)
    assert not native_actions.plan(site.item, evaluate(replace(base, boost_limit_c=51)), now)
    assert not native_actions.plan(site.item, evaluate(replace(base, disinfection_clear=False)), now)
    assert not native_actions.plan(site.item, evaluate(revision=""), now)
    for key, value in (("status", "low"), ("tank_sample_ts", now-121), ("tank_c", 60), ("tank_c", 51)):
        saved = water[key]
        water[key] = value
        assert not native_actions.plan(site.item, evaluate(), now)
        water[key] = saved
    for key, value in (("source", "runs"), ("ts", now-21601), ("current", {"enabled": False})):
        saved = schedule[key]
        schedule[key] = value
        assert not native_actions.plan(site.item, evaluate(), now)
        schedule[key] = saved
    tank.schedule_current = lambda: False
    assert not native_actions.plan(site.item, evaluate(), now)
    tank.schedule_current = lambda: True
    tank.fresh_setpoint = lambda now: (50, "observed")
    assert not native_actions.plan(site.item, evaluate(), now)
    tank.fresh_setpoint = lambda now: (50, "espaltherma")
    usage["hp_max_tank_c"] = usage["hp_max_proven_tank_c"] = 51
    assert not native_actions.plan(site.item, evaluate(), now)
    usage["hp_max_tank_c"] = usage["hp_max_proven_tank_c"] = 55
    usage["profile"] = {"ready": True}
    assert not native_actions.plan(site.item, evaluate(), now)
    # A real learned ceiling may further reduce, never raise, the permitted boost.
    block.update(weekday="sunday", reheat="23:00")
    auto["dhw_boost"]["boost"] = dict(block)
    reheats = [{"weekday": "sunday", "time_s": 82800}]
    schedule.update(reheats=reheats, legionella={"status": "ok", "scheduled": {"enabled": 1, "interval": 3, "start_hour": 3, "duration_min": 40}})
    event = dict(reheat_day="sunday", reheat="23:00", needed_c=52, p=.8)
    usage.update(profile={"ready": True, "weekdays": {"monday": {"days": 4}}}, standing_loss_k_per_h=0,
                 setpoint_advice=dict(as_of=now, reheats=reheats, days=[dict(weekday="monday", events=[event])]))
    assert native_actions.plan(site.item, evaluate(), now)
    event["needed_c"] = 51
    assert not native_actions.plan(site.item, evaluate(), now)
    usage.pop("profile")
    usage["extra_boost"] = {"state": "scheduled"}
    assert evaluate().veto == "dhw_competing_plan"
    usage.pop("extra_boost")
    auto["dhw_move"] = {"active": True}
    assert evaluate().veto == "dhw_competing_plan"
    auto.pop("dhw_move")
    auto["dhw_boost"]["boost"]["target_c"] = 51
    assert not native_actions.plan(site.item, evaluate(), now)
    auto["dhw_boost"]["boost"]["target_c"] = 52

    async def approved(response):
        if mode == "ask":
            assert response.startswith("ask:")
            return await site.run(approved=response[4:], approved_at=site.now)
        return response

    checked = evaluate()
    assert await approved(await site.run(conditions=checked)) == "sending"
    site.observe()
    assert await site.run() == "confirmed"
    assert site.live.conditions.readings != base.readings
    # Loss of the native plan releases the same durable command; no fallback writer.
    current = replace(site.live.conditions, slot=None, tank_request="", veto="dhw_demand_unverified")
    assert await site.run(conditions=current, return_due=True, approved="", approved_at=0) == "returning"
    site.observe()
    assert await site.run() == "confirmed"
    assert site.live.conditions.readings == base.readings
    assert await site.run(conditions=checked, return_due=False) == "already_applied"
    assert len(site.calls) == 2


async def test_manual_native_queue_remains_unavailable_with_precise_reason(hass, tmp_path, hass_admin_user):
    from custom_components.daikin_cycle_ml.const import DOMAIN
    from custom_components.daikin_cycle_ml.control import discover_instances
    from custom_components.daikin_cycle_ml.services import async_register_services
    from homeassistant.core import SupportsResponse
    from tests.test_894_dhw_one_off import _Rig

    site = await standalone_site(hass, tmp_path, HOT, "target", "act")
    assert site.item.instance == "native.smart_hot_water"
    assert site.live.qualified and site.live.independent and site.live.permitted
    r = _Rig(hass, hass_admin_user)
    r.coord.control.native = SimpleNamespace(enrolled={HOT})
    await async_register_services(hass)
    hass.services.async_register(DOMAIN, "write_dhw_control", r._dispatch, supports_response=SupportsResponse.ONLY)
    await r.usage.one_off.async_load()
    assert discover_instances(hass) == {}
    result = await r.call(mode="queue")
    assert result["state"] == "unavailable" and result["reason"] == "native_queue_unavailable"
    assert result["can_request"] is False and result["can_preview"] is True
    assert (await r.call())["state"] == "preview"
    assert not r.writes and not site.calls
    r.coord.control.native = SimpleNamespace(status={"requested_modes": {HOT: "ask"}})
    hass.services.async_remove(DOMAIN, "write_dhw_control")
    assert (await r.call(mode="queue"))["reason"] == "native_queue_unavailable"


def _normal_report(states, entity, now, value, *, age=0, state="heat_pump", **attrs):
    report = dt.datetime.fromtimestamp(now - age, dt.UTC)
    changed = report - dt.timedelta(days=1)
    states[entity] = State(entity, state, {"temperature": value, **attrs}, last_changed=changed,
                           last_updated=changed, last_reported=report)


def test_normal_target_rejects_stale_cached_unit_value_and_falls_back_to_fresh_onecta():
    now = 1_800_000_000.
    source, onecta = "sensor.altherma", "water_heater.onecta"
    states = {}
    tank = dhw_usage.DhwUsage.__new__(dhw_usage.DhwUsage)
    snap = SimpleNamespace(attrs={"DHW setpoint": 50.}, source_entity_ids=(source,), last_sample_ts=now)
    tank.coordinator = SimpleNamespace(data=snap, source_entity=source, dhw_usage={"hp_max_tank_c": 55, "hp_max_proven_tank_c": 55})
    tank.hass = SimpleNamespace(states=states, config=SimpleNamespace(units=SimpleNamespace(temperature_unit="°C")))
    tank.tank_entity = lambda: None
    tank._onecta_entity = lambda: onecta
    assert tank.setpoint() == (50., "espaltherma")
    assert tank.fresh_setpoint(now) == (None, None)
    _normal_report(states, source, now, 50., age=121, **{"DHW setpoint": 50.})
    _normal_report(states, onecta, now, 50., age=86400)
    assert tank.fresh_setpoint(now) == (None, None)
    _normal_report(states, onecta, now, 45.)
    assert tank.fresh_setpoint(now) == (45., "onecta")
    _normal_report(states, source, now, 50., **{"DHW setpoint": 49.})
    assert tank.fresh_setpoint(now) == (49., "espaltherma")  # live value, not stale cached 50
    snap.last_sample_ts = now - 121
    assert tank.fresh_setpoint(now) == (45., "onecta")
    snap.last_sample_ts = now + 1
    assert tank.fresh_setpoint(now) == (45., "onecta")
    snap.last_sample_ts = None
    assert tank.fresh_setpoint(now) == (45., "onecta")
    snap.last_sample_ts = now
    _normal_report(states, source, now, 50., **{"DHW setpoint": "unknown"})
    assert tank.fresh_setpoint(now) == (45., "onecta")
    snap.source_entity_ids = ("sensor.other",)
    assert tank.fresh_setpoint(now) == (45., "onecta")
    for flag in ("restored", "retained", "assumed_state"):
        _normal_report(states, onecta, now, 45., **{flag: True})
        assert tank.fresh_setpoint(now) == (None, None)
        snap.source_entity_ids = (source,)
        _normal_report(states, source, now, 50., **{"DHW setpoint": 50., flag: True})
        assert tank.fresh_setpoint(now) == (None, None)
    snap.source_entity_ids = ("sensor.other",)
    _normal_report(states, onecta, now, 45., state="unavailable")
    assert tank.fresh_setpoint(now) == (None, None)
    _normal_report(states, onecta, now, 45., age=-1)
    assert tank.fresh_setpoint(now) == (None, None)
    _normal_report(states, onecta, now, None)
    assert tank.fresh_setpoint(now) == (None, None)
    _normal_report(states, onecta, now, 122., temperature_unit="°F")
    assert tank.fresh_setpoint(now) == (50., "onecta")
    _normal_report(states, onecta, now, 50., age=now)
    assert tank.fresh_setpoint(now) == (None, None)


def test_fresh_normal_target_from_unique_bound_v2_device(hass, freezer):
    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mqtt", "unit")}).id

    def add(name, value, owner=device):
        entity = registry.async_get_or_create("sensor", "mqtt", name, suggested_object_id=name,
                                               device_id=owner, config_entry=entry).entity_id
        hass.states.async_set(entity, value, {"unit_of_measurement": "°C"})
        return entity

    tank_entity = add("espaltherma_dhw_tank_temp_r5t", "45")
    now = dt.datetime.now(dt.UTC).timestamp()
    tank = dhw_usage.DhwUsage.__new__(dhw_usage.DhwUsage)
    tank.hass = hass
    tank.coordinator = SimpleNamespace(data=None, source_entity=None)
    tank.tank_entity = lambda: tank_entity
    tank._onecta_entity = lambda: None
    assert tank.fresh_setpoint(now) == (None, None)
    target = add("espaltherma_dhw_setpoint", "50")
    now = dt.datetime.now(dt.UTC).timestamp()
    assert tank.fresh_setpoint(now) == (50., "espaltherma")
    freezer.tick(dt.timedelta(seconds=121))
    assert tank.fresh_setpoint(now+121) == (None, None)
    hass.states.async_set(target, "unknown")
    assert tank.fresh_setpoint(now+121) == (None, None)
    hass.states.async_set(target, "50", {"unit_of_measurement": "bad"})
    assert tank.fresh_setpoint(now+121) == (None, None)
    hass.states.async_set(target, "50", {"unit_of_measurement": "°C"})
    unrelated = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mqtt", "unrelated")}).id
    add("different_dhw_setpoint", "60", owner=unrelated)
    assert tank.fresh_setpoint(now+121) == (50., "espaltherma")
    add("second_dhw_setpoint", "55")
    assert tank.fresh_setpoint(now+121) == (None, None)


async def test_native_switch_cannot_use_stale_normal_target_from_another_backend(hass, tmp_path):
    site = await standalone_site(hass, tmp_path, HOT, "switch", "act")
    site.item = replace(site.item, zone="main")
    now = site.now
    base = route_conditions(site, HOT, "p1p2", "switch")
    base = replace(base, frame=replace(base.frame, observed=now), slot=None, boost_limit_c=52)
    target = State("switch.tank", "off")
    block = dict(kind="boost", start_ts=now, end_ts=now+600, reheat_ts=now+1200, target_c=52)
    schedule = dict(source="schedule", current={"enabled": True}, ts=now, boost_plan={"boost": block})
    usage = dict(comfort_plan=dict(status="enough", tank_sample_ts=now, tank_c=40), hp_max_tank_c=55, hp_max_proven_tank_c=55)
    states = {}
    tank = dhw_usage.DhwUsage.__new__(dhw_usage.DhwUsage)
    tank.hass = SimpleNamespace(states=states, config=SimpleNamespace(units=SimpleNamespace(temperature_unit="°C")))
    tank.coordinator = SimpleNamespace(data=None, source_entity=None, dhw_usage=usage)
    tank.tank_entity = lambda: None
    tank._onecta_entity = lambda: "water_heater.onecta"
    tank.water_off = lambda now: None
    tank.schedule_current = lambda: True
    coord = SimpleNamespace(dhw_usage=usage, dhw_schedule=schedule, dhw_tank=tank)
    auto = dict(dhw_boost=dict(want=True, boost=dict(block)))
    _normal_report(states, "water_heater.onecta", now, 50., age=86400)
    assert tank.setpoint() == (50., "onecta")  # Old advisory path accepted this stale value.
    assert not native_actions.plan(site.item, native_routes.window(site.item, base, auto, target, now, 100, coord), now)
    _normal_report(states, "water_heater.onecta", now, 45.)
    assert not native_actions.plan(site.item, native_routes.window(site.item, base, auto, target, now, 100, coord), now)
    _normal_report(states, "water_heater.onecta", now, 50.)
    assert native_actions.plan(site.item, native_routes.window(site.item, base, auto, target, now, 100, coord), now)
