"""ESPAltherma confirms heating on/off for Room start/stop without a signing gateway (#1538)."""
from __future__ import annotations

import time
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest
from tests import loop_clock
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml import native_self_check as check
from custom_components.daikin_cycle_ml.native_fleet import SLOW, State
from custom_components.daikin_cycle_ml.native_profiles import GUARD, MILD, ROOM
from custom_components.daikin_cycle_ml.native_routes import Route
from tests.test_1086_fleet import make
from tests.test_1086_live_provider import blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1535_room_stop import BIT, home


def test_only_reviewed_room_heating_without_a_gateway(hass):
    s = home(hass)
    route = Route("onecta", "climate", (s.climate,), (s.bit,), "", "b", True)
    adapter = NS(name=ROOM, standalone=True, hass=hass, owner=NS(field=NS(sources={}, pins={})))
    assert check.confirms(adapter, route)
    assert check.confirms(adapter, replace(route, backend="p1p2", role="switch", targets=(s.switch,)))
    for wrong in (None, replace(route, reviewed=False), replace(route, role="offset"),
                  replace(route, sensors=(s.flow,)), replace(route, sensors=("sensor.none",)),
                  replace(route, sensors=(s.bit, s.bit))):
        assert not check.confirms(adapter, wrong)
    assert check.confirms(NS(**{**vars(adapter), "name": MILD}), route)            # also stops heating since #1561
    assert not check.confirms(NS(**{**vars(adapter), "name": MILD}), replace(route, role="quiet_mode"))
    assert not check.confirms(NS(**{**vars(adapter), "name": GUARD}), route)
    assert not check.confirms(NS(**{**vars(adapter), "standalone": False}), route)
    for field in ({"sources": {ROOM: 1}, "pins": {}}, {"sources": {}, "pins": {ROOM: 1}}):
        assert not check.confirms(NS(**{**vars(adapter), "owner": NS(field=NS(**field))}), route)


async def held(hass, tmp_path):
    s = await make(hass, tmp_path, ROOM)
    s.live = replace(s.live, slow=True)
    await s.start()
    assert await s.run() == "sending"
    return s


def later(s, seconds, **frame):
    """A new report of the unit, with the values it had."""
    s.now += seconds
    c = s.live.conditions
    s.live = replace(s.live, generation=int(s.now * 1000000),
                     conditions=replace(c, frame=replace(c.frame, observed=s.now, **frame)))


async def test_a_slow_unit_gets_time_and_a_refused_stop_ends_in_recovery(hass, tmp_path):
    s = await held(hass, tmp_path)
    later(s, 60)
    assert await s.run() == "waiting_readback"
    later(s, 241)
    assert await s.run() == "recovery"          # heating is still on
    assert len(s.calls) == 1


async def test_a_late_confirmation_counts(hass, tmp_path):
    s = await held(hass, tmp_path)
    s.observe()
    later(s, 400)
    assert await s.run() == "confirmed"


async def test_heating_that_does_not_return_is_sent_again(hass, tmp_path):
    s = await held(hass, tmp_path)
    s.observe()
    assert await s.run() == "confirmed"
    later(s, 60, outdoor_c=1)
    assert await s.run() == "returning"
    later(s, 60)
    assert await s.run() == "waiting_readback" and len(s.calls) == 2
    later(s, 300)
    assert await s.run() == "waiting_readback"
    assert await s.run() == "returning" and len(s.calls) == 3
    assert s.calls[1] == s.calls[2]


@pytest.fixture(params=[ROOM, MILD])       # the mild-weather guard stops heating the same way (#1561)
async def unit(hass, request, tmp_path, monkeypatch, freezer, hass_admin_user):
    """The registered integration with a reviewed Onecta connection and no gateway."""
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    name = request.param
    entry, runtime, *_ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True)
    coordinator, user = entry.runtime_data, hass_admin_user.id
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    esp = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "esp-unit")})
    bit = er.async_get(hass).async_get_or_create("binary_sensor", "mqtt", BIT, config_entry=mqtt, device_id=esp.id,
                                                 suggested_object_id="heating").entity_id
    climate = _role(hass, _device(hass, "daikin_onecta", "cloud"), "climate",
                    "gw_climateControlMainZone_leavingWaterTemperature", "leaving_water_temperature", state="heat")
    coordinator._heat_loss = {"published": True}
    coordinator.indoor_temp_entity = "sensor.indoor"
    coordinator.backtest = {"history_days": 15, "blueprints": {name: {"days": 15}}}
    # Fourteen stored days with a room that stayed too warm: no waiting time for an existing user.
    start = time.time() - 15 * 86400
    coordinator.observation_history = {"water_days": [], "hours": [
        {"ts": start + d * 86400 + n * 3600, "day": str(d), "room": 22.0, "t_out": 12.0, "run": 1.0}
        for d in range(14) for n in range(6)]}
    cycle = hass.states.get(er.async_get(hass).async_get_entity_id("sensor", "daikin_cycle_ml",
                                                                   f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
    auto = dict(cycle.attributes["automation"], room_c=22, outdoor_c=12, running=True, run_min=90, defrost=False,
                curve_learning=False, safe_to_adjust=True)
    s = NS(name=name, entry=entry, runtime=runtime, auto=auto, climate=climate, bit=bit, coordinator=coordinator)

    async def scan(cloud=None, pump=None, tick=2):
        freezer.tick(tick)
        coordinator.day_plan = {"now": time.time()}
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        for entity, value in ((climate, cloud), (bit, pump)):
            if value is not None:
                hass.states.async_set(entity, value, force_update=True)
        for _ in range(5):
            hass.states.async_set(cycle.entity_id, cycle.state,
                                  dict(cycle.attributes, controls={}, automation=dict(auto)))
            runtime.schedule()
            await hass.async_block_till_done(wait_background_tasks=True)
            outcome = runtime.status["functions"][name]
            if outcome not in ("cycle_changed", "installation_changed", "binding_changed"):  # a sensor update in between
                break
        return outcome

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)

    s.scan, s.command = scan, command
    await scan("heat", "on")
    pick = dict(backend="onecta", operation="space_heating", target=climate, feedback=bit)
    offered = await np.administer(hass, entry, user, {"action": "review", **pick})
    await np.administer(hass, entry, user, {"action": "confirm", **pick, "same_physical_pump": True,
                                            "review_token": offered["review_token"]})
    await command("save_profile", **dict(edit(await command("read_profiles"), name), mode="act"))
    # Without the administrator nothing is sent, however good the evidence.
    s.calls = async_mock_service(hass, "climate", "set_hvac_mode")
    assert await scan("heat", "on") == "awaiting_consent", runtime.function_reviews
    review = runtime.function_reviews[name]
    assert (review["advise_days"], review["need_days"], review["progress"]["past"]) == (14, 3, 14)
    assert not s.calls
    view = await command("read_profiles")
    row = view["profiles"][name]
    await command("authorize_function", feature=name, scope=row["scope"], revision=view["revision"],
                  ticket=row["function"]["ticket"])
    await scan()
    assert [c.data["hvac_mode"] for c in s.calls] == ["off"]
    yield s
    await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_stop_confirm_and_return_without_a_gateway(hass, unit):
    s = unit
    assert await s.scan("off", tick=20) == "feedback_disagrees"      # the cloud is faster than the unit
    assert await s.scan("off", "off", tick=40) in ("confirmed", "holding")
    assert await s.scan("off", "off") == "holding" and len(s.calls) == 1
    s.auto.update(outdoor_c=1, running=False, safe_to_adjust=False)
    await s.scan("off", "off")
    assert [c.data["hvac_mode"] for c in s.calls] == ["off", "heat"]
    await s.scan("heat", "on", tick=30)
    s.auto.update(outdoor_c=12, room_c=19)
    await s.scan("heat", "on")
    assert len(s.calls) == 2 and not (await hass.async_add_executor_job(check._held, s.runtime.journal, s.name))


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_heating_returns_when_the_unit_is_silent(hass, unit):
    s = unit
    await s.scan("off", "off")
    assert await s.scan("off", "off") == "holding"
    hass.states.async_set(s.bit, "unavailable")
    assert await s.scan(tick=600) != "holding" and len(s.calls) == 1
    s.runtime.supervised[s.name] = time.time() - check.LOST_S - 1
    await s.scan()
    assert [c.data["hvac_mode"] for c in s.calls] == ["off", "heat"]
    note = f"dcm_native_{s.entry.entry_id}_heating_restored"
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications as notes
    assert note in notes(hass)
    s.auto.update(room_c=19)
    # Already on: no second command. The first report of the unit closes the change.
    s.runtime.supervised[s.name] = 0
    await s.scan("heat")
    assert len(s.calls) == 2
    outcome = [await s.scan("heat", "on") for _ in range(2)]
    assert "confirmed" in outcome, outcome
    assert not await hass.async_add_executor_job(check._held, s.runtime.journal, s.name)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_mode_without_the_bit_confirms_nothing_and_heating_returns(hass, unit):
    """#1671: Onecta says off, the unit only reports DHW."""
    s, registry = unit, er.async_get(hass)
    row = registry.async_get(s.bit)
    mode = registry.async_get_or_create("sensor", "mqtt", "espaltherma_iu_operation_mode", device_id=row.device_id,
                                        config_entry=hass.config_entries.async_get_entry(row.config_entry_id)).entity_id
    registry.async_remove(s.bit)
    hass.states.async_remove(s.bit)
    for value in ("DHW", "Stop"):
        hass.states.async_set(mode, value)
        assert await s.scan("off") not in ("confirmed", "holding")
    assert len(s.calls) == 1
    s.runtime.supervised[s.name] = time.time() - check.LOST_S - 1
    await s.scan()
    assert [c.data["hvac_mode"] for c in s.calls] == ["off", "heat"]


async def test_the_failsafe_leaves_everything_else_alone(hass, tmp_path):
    s = await held(hass, tmp_path)
    runtime = NS(hass=hass, journal=s.journal, entry=NS(entry_id="one"), supervised={ROOM: time.time()}, current=lambda: True)
    calls = async_mock_service(hass, "climate", "set_hvac_mode")
    assert not await check.rescue(runtime, "holding")
    runtime.supervised[ROOM] = time.time() - 60
    assert not await check.rescue(runtime, "lost")
    runtime.supervised[ROOM] = 0
    assert not await check.rescue(runtime, "lost")          # the function is not in native ownership here
    assert runtime.supervised[ROOM] > 0 and not calls


async def test_the_failsafe_tries_again_after_a_failure(hass, monkeypatch):
    change = dict(entity="climate.x", before="heat", after="off", operation="climate.set_hvac_mode", attribute="hvac_mode")
    state = State("b", phase="standalone", changes=[change], count=1, last=SLOW)
    runtime = NS(hass=hass, journal=None, entry=NS(entry_id="one"), supervised={ROOM: 0}, current=lambda: True)
    monkeypatch.setattr(check, "_held", lambda *_: ("raw", state))
    registered = _role(hass, _device(hass, "mqtt", "rescue-fixture"), "climate", "x")
    assert registered == "climate.x"
    pin = list(check.identity(hass, registered))
    monkeypatch.setattr(check, "_pinned", lambda *_: [pin])
    hass.states.async_remove(registered)
    monkeypatch.setattr(check, "_returning", lambda *_: None)
    assert not await check.rescue(runtime, "lost")          # the controller is not there
    hass.states.async_set("climate.x", "off")

    async def refuse(_):
        raise HomeAssistantError("offline")
    hass.services.async_register("climate", "set_hvac_mode", refuse)
    assert not await check.rescue(runtime, "lost") and runtime.supervised[ROOM] == 0
    calls = async_mock_service(hass, "climate", "set_hvac_mode")
    assert await check.rescue(runtime, "lost") and len(calls) == 1 and runtime.supervised[ROOM] > 0


def test_nothing_stored(tmp_path):
    import sqlite3
    path = tmp_path / "empty.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE model_state (key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
    db.close()
    assert check._held(NS(path=path)) is None
    with pytest.raises(check.Blocked, match="stale_transition"):
        check._returning(NS(path=path), "x", State("b"), 1)




async def test_the_preview_shows_the_age_of_the_unit_not_of_the_bit(hass, freezer):
    s = home(hass)
    freezer.tick(400)
    row, = np.review_candidates(hass, s.entry, "onecta-space_heating")
    assert row["selectable"] and row["reason"] == "stale" and row["age"] > 300     # nothing reports
    hass.states.async_set(s.flow, "14.3", force_update=True)
    row, = np.review_candidates(hass, s.entry, "onecta-space_heating")
    assert row["selectable"] and row["reason"] == "review" and row["age"] < 5      # only sent on change
