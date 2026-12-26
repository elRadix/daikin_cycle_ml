"""Serial, signed ESP tank and heating targets on one installation."""
import json
import time
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml.native_autonomy import Autonomous
from custom_components.daikin_cycle_ml.native_coordination import (
    coupled,
    trim_available,
    water_pair,
    water_priority,
    water_turn,
)
from custom_components.daikin_cycle_ml.native_observation import observe, source
from custom_components.daikin_cycle_ml.native_profiles import (
    CURVE,
    HOT,
    MILD,
    PRICE,
    ROOM,
    SUN,
    TRIM,
)
from homeassistant.helpers import entity_registry as er
from tests import loop_clock
from tests.test_1086_device_reports import wire
from tests.test_1086_live_provider import V2, blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit


def test_semantic_aliases():
    for left, right in ((CURVE, SUN), (CURVE, PRICE), (PRICE, SUN), (ROOM, MILD), (TRIM, PRICE)):
        assert coupled(left, right) and coupled(right, left)
    assert not coupled(TRIM, HOT)
    permit = dict(binding="water", ram_target="number.tank", feedback="sensor.water")
    archive = {HOT: dict(original=None, permit=permit, current=dict(values={"strategy": "extra"}))}
    controls = {V2: dict(lwt_target="number.heat", dhw_target="number.tank")}
    assert water_pair(archive, controls) == "water"
    assert not water_pair(archive, {V2: dict(lwt_target="number.tank", dhw_target="number.tank")})
    assert not water_pair({**archive, SUN: dict(permit=permit)}, controls)
    cycle = NS(attributes=dict(controls=controls))
    runtime = NS(water_binding="water", water_sensor="sensor.water", reserved=True, live=NS(adapters={HOT: 1}))
    runtime.water_first = True
    runtime.tracker = NS(coordinator=NS())
    site = NS(room_target=lambda: 21, runtime=runtime, plan=NS(preferences=[], limits=[]))
    assert Autonomous.veto(site) == "protect_tank_reserve"
    data = dict(inputs=dict(backend=V2), target="number.heat")
    assert trim_available(runtime, cycle, data, "sensor.heat")
    assert not trim_available(runtime, cycle, data, "sensor.water")
    assert not trim_available(runtime, cycle, dict(data, inputs=dict(backend="onecta")), "sensor.heat")
    row = NS(native=True, autonomy="signed", command="", phase="active")
    assert water_turn(row, "water", {}, {HOT: 1})
    assert not water_turn(row, "water", {}, {ROOM: 1})
    row.command = "pending"
    assert not water_turn(row, "water", {}, {})
    assert water_priority("recovery", {})
    assert water_priority("", {"dhw_move": {"active": True}})
    assert not water_priority("standalone", {})
    assert water_priority("standalone", {}, {"want":True,"state":"scheduled"})
    assert water_priority("standalone", {}, {"want":False,"state":"return_pending"})
    assert not water_priority("standalone", {}, {"want":False,"state":"scheduled"})


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_serial_esp_heat_and_water(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, sensor, publish, writes, _ = await pilot(
        hass, tmp_path, monkeypatch, freezer, V2, "act", standalone=True)
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    origin = registry.async_update_entity(sensor, translation_key="lwt_target_feedback")
    bridge = hass.config_entries.async_get_entry(origin.config_entry_id)
    now = time.time()

    async def command(action, **kw):
        return await call(hass, entry, action, user=hass_admin_user.id, **kw)

    async def scan():
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)

    async def history(*keys):
        for n in range(31):
            ts = now - 15*86400 + n*43200
            for stamp in (ts-1801, ts):
                await hass.async_add_executor_job(observe, runtime.journal, source(runtime, cycle), stamp, stamp, 1, .4, True, *keys)

    try:
        data = dict(entry.data)
        data.pop("p1p2_map")
        hass.config_entries.async_update_entry(entry, data=data)
        coordinator._heat_loss = {"published": True}
        coordinator.indoor_temp_entity = "sensor.indoor"
        coordinator.backtest = {"history_days": 15, "blueprints": {k: {"days": 15} for k in (TRIM, HOT)}}
        coordinator.dhw_schedule = {"cop_model": {"ok": True}}
        coordinator.dhw_usage = {"comfort_plan": dict(status="enough", tank_c=40, tank_sample_ts=now)}
        tank, feedback = [registry.async_get_or_create(
            domain, bridge.domain, uid, suggested_object_id=uid, device_id=origin.device_id,
            config_entry=bridge).entity_id for domain, uid in (("number", "tank"), ("sensor", "tank_feedback"))]
        cycle = hass.states.get(registry.async_get_entity_id("sensor", "daikin_cycle_ml",
                                                             f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
        controls = dict(cycle.attributes["controls"])
        controls[V2] = dict(controls[V2], dhw_target=tank)
        auto = dict(cycle.attributes["automation"], running=True, run_min=90)
        baseline = float(hass.states.get(sensor).state)

        def tank_state(value, want):
            coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
            hass.states.async_set(tank, str(value), {"min": 30, "max": 60}, force_update=True)
            hass.states.async_set(feedback, str(value), {"unit_of_measurement": "°C"}, force_update=True)
            auto["dhw_boost"] = {"want": want, "boost": {"start_ts": now-50, "end_ts": now+1000}}
            hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes, controls=controls, automation=dict(auto)))

        tank_state(51, False)
        await scan()
        settings = edit(await command("read_profiles"), HOT)
        settings["values"]["strategy"] = "extra"
        await command("save_profile", **dict(settings, mode="act"))
        await scan()
        water = await wire(hass, tmp_path, NS(), HOT, entry.entry_id)
        water.save()

        async def sample(seq, value, want):
            freezer.tick(1)
            tank_state(value, want)
            await scan()
            assert HOT in runtime.live.routes and HOT in runtime.live.field.roles, (seq, runtime.status)
            await water.call(await water.packet(seq, value))
            await scan()

        await sample(1, 51, False)
        await sample(2, 51, False)
        await history("native.observation."+HOT)
        await scan()
        view = await command("read_profiles")
        hot = view["profiles"][HOT]
        await command("authorize_function", feature=HOT, scope=hot["scope"], revision=view["revision"],
                      ticket=hot["function"]["ticket"])
        await scan()
        trim = edit(await command("read_profiles"), TRIM, cooldown_hours=.5)
        await command("save_profile", **dict(trim, mode="act"))
        await scan()
        assert runtime.water_binding and runtime.anchor and not writes, runtime.status
        await history()
        await scan()
        heat = await wire(hass, tmp_path, NS(), TRIM, entry.entry_id)
        heat.pin.update(ram_only=True)
        heat.path.write_text(json.dumps({s.scope["binding"]: s.pin for s in (heat, water)}))

        async def heating(seq, value, **kw):
            freezer.tick(1)
            publish(value)
            await scan()
            await heat.call(await heat.packet(seq, value, **kw))
            await scan()

        await heating(1, baseline)
        await heating(2, baseline)
        await sample(3, 51, True)
        assert len(writes) == 1 and writes[0].data["value"] == 56, runtime.status
        await sample(4, 56, True)
        await sample(5, 56, False)
        await sample(6, 51, False)
        assert len(writes) == 2 and writes[-1].data["value"] == 51, runtime.status
        view = await command("planner_status")
        await command("select_act", ticket=view["ticket"])
        assert len(writes) == 3, runtime.status
        wanted = runtime.provider.wanted.magnitude
        await heating(3, wanted)
        await heating(4, wanted)
        tank_state(51, True)
        await scan()
        assert len(writes) == 3 and runtime.status["phase"] == "held"
        await heating(5, wanted, release=True)
        assert len(writes) == 4 and writes[-1].data["value"] == baseline
        await heating(6, baseline)
        await heating(7, baseline)
        assert runtime.water_first and len(writes) == 4, runtime.status
        await sample(7, 51, True)
        if len(writes) == 4:
            await sample(8, 51, True)
        assert len(writes) == 5 and writes[-1].data["value"] == 56, runtime.status
        await sample(9, 56, True)
        await sample(10, 56, False)
        await sample(11, 51, False)
        assert len(writes) == 6 and writes[-1].data["value"] == 51, runtime.status
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
