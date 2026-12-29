"""P1/P2 confirms an Onecta water temperature change without a signing gateway (#1553).

Measured on a live unit: the bridge showed +1 after 0.6 s and 0 after 1.5 s.
"""
from __future__ import annotations

import time
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest
from tests import loop_clock
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml import native_self_check as check
from custom_components.daikin_cycle_ml.native_fleet import SLOW, State
from custom_components.daikin_cycle_ml.native_observation import key_for, source
from custom_components.daikin_cycle_ml.native_observation import observe as days
from custom_components.daikin_cycle_ml.native_profiles import MILD, PRICE, ROOM, SUN
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import Route, observe
from tests.test_1086_live_provider import blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1463_route_fallback import review
from tests.test_1535_room_stop import home

DEVIATION = "P1P2MQTT_fixture_S0_Deviation_Heating_0"


@pytest.fixture
def site(hass):
    s = home(hass)
    s.offset = _role(hass, s.cloud, "number", "gw_offset", "leaving_water_offset", state="0", min=-10, max=10, step=1)
    _role(hass, s.cloud, "sensor", "gw_mode", "setpointmode", state="weather_dependent")
    s.pick = dict(backend="onecta", operation="heating_offset", target=s.offset, feedback=s.readback)
    return s


async def test_the_bridge_is_offered_and_read(hass, site):
    s = site
    assert np.feedback_for(hass, "onecta", "heating_offset", s.offset) == s.readback
    await review(hass, s, s.pick)
    pair = np.reviewed_alternate(hass, s.entry, "onecta", "heating_offset")
    assert (pair["target"], pair["feedback"]) == (s.offset, s.readback)
    route = Route("onecta", "offset", (s.offset,), (s.readback,), "", "b", True)
    assert observe(hass, route, time.time())[0] == (0.0,)
    hass.states.async_set(s.offset, "1", {"min": -10, "max": 10, "step": 1})
    with pytest.raises(Blocked, match="feedback_disagrees"):
        observe(hass, route, time.time())
    hass.states.async_set(s.readback, "1", {"unit_of_measurement": "°C"})
    assert observe(hass, route, time.time())[0] == (1.0,)
    with pytest.raises(Blocked, match="feedback_disagrees"):      # °C only after a review
        observe(hass, replace(route, reviewed=False), time.time())


async def test_only_the_deviation_of_a_bridge_counts(hass, site):
    s = site
    fake = s.role(s.device("other"), "sensor", "P1P2MQTT_other_S0_Deviation_Heating_0", "fake", "0")
    absolute = s.role(s.device("fixture_LWT"), "sensor", "P1P2MQTT_fixture_S1_LWT_Heating_1", "absolute", "30")
    for sensor in (fake, absolute):
        with pytest.raises(Blocked):
            await np.administer(hass, s.entry, "owner", {"action": "review", **s.pick, "feedback": sensor})
    # Two bridges: the user has to choose, DCM does not guess.
    s.role(s.device("second_LWT"), "sensor", "P1P2MQTT_second_S0_Deviation_Heating_0", "second", "0")
    with pytest.raises(Blocked, match="independent_feedback_required"):
        np.feedback_for(hass, "onecta", "heating_offset", s.offset)


def test_the_bridge_never_vouches_for_itself(hass, site):
    s = site
    route = Route("onecta", "offset", (s.offset,), (s.readback,), "", "b", True)
    adapter = NS(name=SUN, standalone=True, hass=hass, owner=NS(field=NS(sources={}, pins={})))

    def with_(**kw):
        return NS(**{**vars(adapter), **kw})
    assert check.confirms(adapter, route) and check.confirms(with_(name=PRICE), route)
    for wrong in (replace(route, backend="p1p2", targets=(s.target,)), replace(route, reviewed=False),
                  replace(route, role="room"), replace(route, sensors=(s.bit,)), replace(route, sensors=(s.flow,))):
        assert not check.confirms(adapter, wrong)
    for other in (ROOM, MILD):
        assert not check.confirms(with_(name=other), route)
    assert not check.confirms(with_(standalone=False), route)
    assert not check.confirms(with_(owner=NS(field=NS(sources={}, pins={SUN: 1}))), route)


@pytest.mark.parametrize("shown,sent", [("1", True), ("0", False), ("3", False), ("unavailable", False), ("odd", False)])
async def test_only_dcms_own_change_is_put_back(hass, monkeypatch, shown, sent):
    change = dict(entity="number.x", before=0.0, after=1.0, operation="number.set_value", attribute="value")
    state = State("b", phase="standalone", changes=[change], count=1, last=SLOW)
    runtime = NS(hass=hass, journal=None, entry=NS(entry_id="one"), supervised={SUN: 0}, current=lambda: True)
    monkeypatch.setattr(check, "_held", lambda *_: ("raw", state))
    registered = _role(hass, _device(hass, "mqtt", "rescue-fixture"), "number", "x")
    assert registered == "number.x"
    pin = list(check.identity(hass, registered))
    monkeypatch.setattr(check, "_pinned", lambda *_: [pin])
    monkeypatch.setattr(check, "_returning", lambda *_: None)
    hass.states.async_set("number.x", shown)
    calls = async_mock_service(hass, "number", "set_value")
    assert await check.rescue(runtime, "source_stale", SUN) is sent
    assert [c.data["value"] for c in calls] == ([0.0] if sent else [])


@pytest.fixture
async def unit(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """The registered integration with Onecta, a P1/P2 bridge and no gateway."""
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, *_ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True)
    coordinator, user, registry = entry.runtime_data, hass_admin_user.id, er.async_get(hass)
    cloud = _device(hass, "daikin_onecta", "cloud")
    meta = {"min": -10, "max": 10, "step": 1, "unit_of_measurement": "°C"}
    offset = _role(hass, cloud, "number", "gw_offset", "leaving_water_offset", state="0", **meta)
    mode = _role(hass, cloud, "sensor", "gw_mode", "setpointmode", state="weather_dependent")
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    lwt = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, model="P1P2MQTT_bridge",
                                                 identifiers={("mqtt", "fixture_LWT")})
    bridge = registry.async_get_or_create("sensor", "mqtt", DEVIATION, config_entry=mqtt, device_id=lwt.id,
                                          suggested_object_id="deviation").entity_id
    coordinator._heat_loss = {"published": True}
    coordinator.indoor_temp_entity = "sensor.indoor"
    coordinator.backtest = {"history_days": 15, "blueprints": {SUN: {"days": 15}}}
    coordinator.solar_plan = {"learning": {"skill": .8}}
    coordinator.energy_setup = {"lines": {"solar": {"forecast_entries": ["pv"]}}}
    cycle = hass.states.get(registry.async_get_entity_id("sensor", "daikin_cycle_ml",
                                                         f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
    now = time.time()
    auto = dict(cycle.attributes["automation"], room_c=20, outdoor_c=8, running=True, run_min=90, defrost=False,
                curve_learning=False, safe_to_adjust=True, solar_boost={"want": True, "boost": dict(
                    start=now - 20, end=now + 7200, extra_k=.6, heat_kwh=6, boost_kwh=1.5, window_spare_kwh=4.2)})
    s = NS(entry=entry, runtime=runtime, auto=auto, offset=offset, bridge=bridge, day={})

    async def scan(cloud=None, bus=None, tick=2):
        freezer.tick(tick)
        coordinator.day_plan = {"now": time.time(), **s.day}
        coordinator.dhw_usage = {"comfort_plan": dict(status="enough", tank_c=45, tank_sample_ts=time.time())}
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        if cloud is not None:
            hass.states.async_set(offset, str(cloud), meta, force_update=True)
            hass.states.async_set(mode, "weather_dependent", force_update=True)
        if bus is not None:
            hass.states.async_set(bridge, str(bus), {"unit_of_measurement": "°C"}, force_update=True)
        for _ in range(5):
            hass.states.async_set(cycle.entity_id, cycle.state,
                                  dict(cycle.attributes, controls={}, automation=dict(auto)))
            runtime.schedule()
            await hass.async_block_till_done(wait_background_tasks=True)
            outcome = runtime.status["functions"][SUN]
            if outcome not in ("cycle_changed", "installation_changed", "binding_changed"):
                break
        return outcome

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)
    s.scan, s.command, s.cycle = scan, command, lambda: hass.states.get(cycle.entity_id)
    await scan(0, 0)
    pick = dict(backend="onecta", operation="heating_offset", target=offset, feedback=bridge)
    offered = await np.administer(hass, entry, user, {"action": "review", **pick})
    await np.administer(hass, entry, user, {"action": "confirm", **pick, "same_physical_pump": True,
                                            "review_token": offered["review_token"]})
    s.calls = async_mock_service(hass, "number", "set_value")
    await command("save_profile", **dict(edit(await command("read_profiles"), SUN), mode="act"))
    yield s
    await hass.config_entries.async_unload(entry.entry_id)


async def authorize(s):
    await s.scan(0, 0)
    # Two weeks of recorded advice, through the function that records it.
    for n in range(29):
        ts = time.time() - 15 * 86400 + n * 43200
        for stamp in (ts - 1801, ts):
            await s.entry.runtime_data.hass.async_add_executor_job(
                days, s.runtime.journal, source(s.runtime, s.cycle()), stamp, stamp, 1, 0, True, key_for(SUN, {}))
    outcome = await s.scan(0, 0)
    assert outcome == "awaiting_consent", (outcome, {k: v for k, v in s.runtime.function_reviews[SUN].items() if k in ("reasons", "missing", "complete", "progress")})
    assert not s.calls
    view = await s.command("read_profiles")
    row = view["profiles"][SUN]
    await s.command("authorize_function", feature=SUN, scope=row["scope"], revision=view["revision"],
                    ticket=row["function"]["ticket"])
    outcome = await s.scan(0, 0)
    assert len(s.calls) == 1, (outcome, s.runtime.status)
    return s.calls[0].data["value"]


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_raise_confirm_and_return_without_a_gateway(hass, unit):
    s = unit
    up = await authorize(s)
    assert up > 0
    assert await s.scan(up, 0) == "feedback_disagrees"          # Onecta alone proves nothing
    assert await s.scan(up, up) in ("confirmed", "holding")
    assert await s.scan(up, up) == "holding" and len(s.calls) == 1
    s.auto["solar_boost"] = {"want": False}
    await s.scan(up, up)
    assert [c.data["value"] for c in s.calls] == [up, 0]
    assert await s.scan(0, 0) == "confirmed"
    assert not await hass.async_add_executor_job(check._held, s.runtime.journal, SUN)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_the_offset_returns_when_the_bridge_is_silent(hass, unit):
    s = unit
    up = await authorize(s)
    await s.scan(up, up)
    assert await s.scan(up, up) == "holding"
    hass.states.async_set(s.bridge, "unavailable")
    assert await s.scan(up, tick=600) != "holding" and len(s.calls) == 1
    s.runtime.supervised[SUN] = time.time() - check.LOST_S - 1
    await s.scan(up)
    assert [c.data["value"] for c in s.calls] == [up, 0]
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications as notes
    assert f"dcm_native_{s.entry.entry_id}_offset_restored" in notes(hass)
