"""Fresh HA installation, independent simulated gateway, no original writer."""
import time
from types import SimpleNamespace as NS

import pytest
from freezegun.api import real_monotonic
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.daikin_cycle_ml.native_observation import observe, source
from custom_components.daikin_cycle_ml.native_standalone import FEATURE, digest
from tests.test_1086_live_provider import BUDGET, P12, V2, blueprint, call, pilot, real_reload  # noqa:F401
from tests.test_1086_device_reports import wire
from tests.test_1086_profiles import edit


async def review_bridge(hass, entry, runtime, sensor, user, monkeypatch, freezer):
    coordinator = runtime.tracker.coordinator
    from custom_components.daikin_cycle_ml import native_p1p2_receipts as receipts
    from custom_components.daikin_cycle_ml.native_pairing import administer
    from tests.test_1086_nc1_trim_shadow import TARGET
    from tests.test_1462_p1p2_gateway import mqtt_frame

    # This pilot has registry-only MQTT entries, not a loaded broker. Simulate
    # the MQTT transport, but leave the real receiver, decoder, route checks
    # and signed report ingestion intact. The separate raw-receipts test
    # exercises these same callbacks through HA's real MQTT subscription.
    callbacks = {}

    def connection_status(hass_arg, callback):
        assert hass_arg is hass
        return lambda: None

    async def subscribe(hass_arg, topic, callback, qos=0):
        assert hass_arg is hass and topic == "P1P2/R/P1P2MQTT/fixture" and qos == 0
        callbacks[topic] = callback
        return lambda: callbacks.pop(topic, None)

    monkeypatch.setattr(receipts.mqtt, "async_subscribe_connection_status", connection_status)
    monkeypatch.setattr(receipts.mqtt, "async_subscribe", subscribe)
    monkeypatch.setattr(receipts.mqtt, "is_connected", lambda _: True)
    await hass.config.async_set_time_zone("UTC")
    registry = er.async_get(hass)
    mqtt = hass.config_entries.async_get_entry(registry.async_get(TARGET).config_entry_id)
    devices = dr.async_get(hass)
    lwt = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "fixture_LWT")}, model="P1P2MQTT_bridge")
    bridge = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "fixture_Bridge")}, model="P1P2MQTT_bridge")
    telemetry = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "fixture_telemetry")})
    registry.async_update_entity(TARGET, device_id=lwt.id, new_unique_id="P1P2MQTT_fixture_LWT_Heating")
    registry.async_update_entity(sensor, device_id=lwt.id, new_unique_id="P1P2MQTT_fixture_S0_Deviation_Heating_0")
    registry.async_update_entity(BUDGET, device_id=bridge.id, new_unique_id="P1P2MQTT_fixture_S8_Write_Budget_8")
    source = registry.async_get_or_create("sensor", "mqtt", "fixture_telemetry", config_entry=mqtt,
        device_id=telemetry.id, suggested_object_id="fixture_telemetry").entity_id
    hass.states.async_set(source, "online", coordinator.data.attrs)
    data = dict(entry.data, source_type="monolithic", source_sensor=source)
    data.pop("p1p2_map", None)
    hass.config_entries.async_update_entry(entry, data=data)
    coordinator.source_type, coordinator.source_entity = "monolithic", source
    coordinator.data.source_entity_ids = (source,)
    cycle_id = registry.async_get_entity_id("sensor", "daikin_cycle_ml", f"daikin_cycle_ml_{entry.entry_id}_cycle_state")
    cycle = hass.states.get(cycle_id)
    hass.states.async_set(cycle_id, cycle.state, dict(cycle.attributes, controls={"p1p2": {}}))
    def publish(value, reserve=100):
        hass.states.async_set(TARGET, "heat", dict(temperature=value, temperature_unit="°C",
            min_temp=-10, max_temp=10, target_temp_step=1))
        hass.states.async_set(sensor, str(value), {"unit_of_measurement": "°C"})
        hass.states.async_set(BUDGET, str(reserve))
        stamp = int(time.time())
        raw = int(abs(value)) | (0x10 if value < 0 else 0)
        assert raw & 15 == abs(value)
        for topic, callback in tuple(callbacks.items()):
            for kwargs in ({"offset": raw}, {"budget": reserve}):
                message = mqtt_frame(stamp, topic=topic, **kwargs)
                message.qos, message.subscribed_topic, message.payload = 0, topic, message.payload.decode()
                callback(message)
        return stamp
    publish(float(hass.states.get(sensor).state))
    pick = dict(backend="p1p2", operation="heating_offset", target=TARGET, feedback=sensor)
    result = await administer(hass, entry, user, {"action": "review", **pick})
    await administer(hass, entry, user, {"action": "confirm", **pick,
        "review_token": result["review_token"], "same_physical_pump": True})
    await receipts.synchronize(runtime)
    freezer.tick(2)
    publish(float(hass.states.get(sensor).state))
    return publish


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("backend", [P12, V2, "onecta"])
@pytest.mark.parametrize("mode", ["act", "ask", "drills"])
async def test_fresh_act(hass, tmp_path, monkeypatch, freezer, hass_admin_user, backend, mode):
    reviewed = backend == "reviewed_p1p2"
    if reviewed:
        backend = P12
    drills = mode == "drills"
    if drills:
        mode = "act"
    monkeypatch.setattr(hass.loop, "time", real_monotonic)
    entry, runtime, sensor, publish, writes, gate = await pilot(
        hass, tmp_path, monkeypatch, freezer, backend, mode, standalone=True)

    async def scan():
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)

    async def command(action, **kw):
        return await call(hass, entry, action, user=hass_admin_user.id, **kw)

    try:
        assert not hass.states.async_entity_ids("automation")
        if backend != P12:
            er.async_get(hass).async_update_entity(sensor, translation_key=(
                "lwt_target_feedback" if backend == V2 else "leaving_water_offset"))
        coordinator = runtime.tracker.coordinator
        if reviewed:
            publish = await review_bridge(hass, entry, runtime, sensor, hass_admin_user.id, monkeypatch, freezer)
        coordinator._heat_loss = {"published": True}
        coordinator.indoor_temp_entity = "sensor.indoor"
        coordinator.backtest = {"history_days": 15, "blueprints": {FEATURE: {"days": 15}}}
        await scan()
        settings = edit(await command("read_profiles"), FEATURE, cooldown_hours=.5)
        if backend == P12 and not reviewed:
            hass.states.async_remove(sensor)
            await command("save_profile", **settings)
            await scan()
            assert runtime.status["commissioning"]["reason"] == "missing_or_ambiguous_feedback"
            freezer.tick(-1900)
            publish(-1.0)
            freezer.tick(1900)
            publish(-1.0)
            await scan()
            assert not runtime.anchor and not writes
            settings = edit(await command("read_profiles"), FEATURE, cooldown_hours=.5)
        await command("save_profile", **dict(settings, mode=mode))
        await scan()
        assert runtime.anchor and not writes, runtime.status
        assert not runtime.native_gate["allowed"]
        if backend == P12 and not reviewed:
            hass.states.async_remove(sensor)
            await scan()
            assert runtime.status["reason"] == "missing_or_ambiguous_feedback"
            freezer.tick(-1900)
            publish(-1.0)
            freezer.tick(1900)
            publish(-1.0)
            await scan()
        await command("review", error="use_planner_control")
        for n in range(31):
            ts = time.time() - 15*86400 + n*43200
            for stamp in (ts-1801, ts):
                await hass.async_add_executor_job(observe, runtime.journal, source(runtime, next(
                    row for row in hass.states.async_all("sensor") if "automation" in row.attributes)),
                                                 stamp, stamp, 1 if n else 0, .4, True)
        await scan()
        assert runtime.native_gate["allowed"], runtime.status
        s = await wire(hass, tmp_path, NS(), FEATURE, entry.entry_id)
        s.pin.update(ram_only=backend == V2, field_since=time.time(), expires=time.time()+18000)
        s.save()
        baseline = float(hass.states.get(sensor).state)

        async def sample(seq, value, **flags):
            freezer.tick(2)
            if reviewed:
                reserve = flags.get("reserve", 100)
                stamp = publish(value, reserve)
                flags.update(measured=stamp, reserve=reserve)
            else:
                publish(value)
            await hass.async_block_till_done(wait_background_tasks=True)
            await s.call(await s.packet(seq, value, **flags))
            await scan()

        await sample(1, baseline)
        await sample(2, baseline)
        assert not writes
        view = await command("planner_status")
        assert (await command("field_status"))["backends"][backend]["supervised"]["status"] == "GO"
        assert "ticket" in view, runtime.status
        assert view["configured"] == mode
        if mode == "ask":
            await command("select_act", ticket=view["ticket"], error="stale_proposal")
            await command("decline", ticket=view["ticket"])
            await command("select_ask", ticket=view["ticket"], error="stale_proposal")
            assert not writes
            # Expire the declined offer without ageing the independent device readings.
            runtime.offer = (runtime.offer[0], "", time.monotonic() - 1)
            view = await command("planner_status")
            assert "requested" in view and view["ticket"] and not writes, view
        await command("select_" + mode, ticket=view["ticket"])
        assert len(writes) == 1, runtime.status
        await command("save_profile", error="stop_unattended_first", **settings)
        wanted = runtime.provider.wanted.magnitude
        await sample(4, wanted)
        await sample(5, wanted)
        if reviewed:
            # The transition frame is not itself a post-transition repeat.
            assert runtime.status["commissioning"]["state"] == "verifying"
            await sample(6, wanted)
        assert runtime.status["commissioning"]["state"] == "verified", repr(runtime.status)
        assert (await command("read_profiles"))["profiles"][FEATURE]["effective"] == mode, runtime.status
        await sample(7 if reviewed else 6, wanted, release=True)
        if mode == "ask":
            assert len(writes) == 1
            await command("ask_return", ticket=view["ticket"], error="stale_proposal")
            await command("ask_return", ticket=(await command("planner_status"))["ticket"])
        assert len(writes) == 2, runtime.status
        await sample(8, baseline, reserve=0)
        await sample(9, baseline, reserve=0)
        if reviewed:
            assert (await runtime.journal.read()).command
            await sample(10, baseline, reserve=0)
        assert len(writes) == 2 and not (await runtime.journal.read()).command
        assert not hass.states.async_entity_ids("automation")
        if mode == "ask":
            assert not (await runtime.journal.read()).autonomy
            await sample(10, baseline)
            assert len(writes) == 2
            return
        if reviewed:
            # After the verified return, a stale bridge report must block a
            # further change even though the review and signed policy persist.
            freezer.tick(121)
            await scan()
            assert (await command("field_status"))["backends"][backend]["supervised"]["status"] == "NO-GO"
            assert len(writes) == 2
            return
        if backend == V2 and not drills:
            cycle = runtime.provider.cycle()
            await command("stop_unattended")
            await scan()
            assert runtime.status["phase"] == "restored", runtime.status
            assert not (await runtime.journal.read()).autonomy
            from custom_components.daikin_cycle_ml.native_profiles import GUARD
            attrs = dict(cycle.attributes)
            attrs["automation"] = dict(attrs["automation"], curve_learning=True)
            hass.states.async_set(cycle.entity_id, cycle.state, attrs)
            await command("save_profile", **dict(edit(await command("read_profiles"), GUARD), mode="act"))
            await scan()
            view = await command("read_profiles")
            guard = view["profiles"][GUARD]
            await command("authorize_function", feature=GUARD, scope=guard["scope"],
                          revision=view["revision"], ticket=guard["function"]["ticket"])
            await scan()
            assert runtime.guard_pause and len(writes) == 2
            await command("save_profile", **dict(edit(await command("read_profiles"), FEATURE), mode="off"))
            await scan()
            assert not runtime.anchor and not writes[2:]
            return

        cycle = runtime.provider.cycle()
        if backend == P12 or drills:
            # Reload while idle. The saved mandate survives but live evidence must be renewed.
            assert await hass.config_entries.async_reload(entry.entry_id)
            runtime = entry.runtime_data.control.native
            coordinator = runtime.tracker.coordinator
            coordinator._heat_loss = {"published": True}
            coordinator.indoor_temp_entity = "sensor.indoor"
            coordinator.backtest = {"history_days": 15, "blueprints": {FEATURE: {"days": 15}}}
            await scan()
            assert len(writes) == 2 and (await runtime.journal.read()).autonomy
        if drills:
            freezer.tick(121)
            await scan()
            assert (await command("field_status"))["backends"][backend]["supervised"]["status"] == "NO-GO"
            hass.states.async_set(sensor, "unavailable")
            await scan()
            assert not (await runtime.journal.read()).command and len(writes) == 2
            # Republish the same bridge controls after entry setup. The HA
            # fixture has no MQTT discovery messages or live cloud coordinator.
            publish(baseline)
            await hass.async_block_till_done(wait_background_tasks=True)
            hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes))
            coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
            await scan()
            assert runtime.live.field.trim and runtime.live.field.trim.binding == s.scope["binding"], runtime.status
            target = writes[0].data["entity_id"]
            runtime.tracker.state["changes"].append(dict(
                ts=time.time(), by="user", entity=target[0] if isinstance(target, list) else target,
                new=baseline+1))
            await sample(10, baseline+1)
            await sample(11, baseline+1)
            assert len(writes) == 2 and float(hass.states.get(sensor).state) == baseline+1
            publish(baseline)
            await hass.async_block_till_done(wait_background_tasks=True)
        for turn in range(2 if drills else 1):
            seq = 12 + turn*8 if drills else 10
            freezer.tick(1905)
            await hass.async_block_till_done(wait_background_tasks=True)
            publish(baseline)
            await hass.async_block_till_done(wait_background_tasks=True)
            attrs = dict(cycle.attributes)
            attrs["automation"] = dict(attrs["automation"], room_c=20)
            hass.states.async_set(cycle.entity_id, cycle.state, attrs)
            entry.runtime_data.data.last_sample_ts = entry.runtime_data.data.last_success_ts = time.time()
            hass.states.async_set(BUDGET, "90")
            await runtime.tracker._on_hold_check()
            await sample(seq, baseline)
            assert len(writes) == 2+turn*2
            await sample(seq+1, baseline)
            assert len(writes) == 3+turn*2, runtime.status
            await sample(seq+2, wanted)
            await sample(seq+3, wanted)
            assert runtime.status["phase"] == "held"
            if drills:
                if turn:
                    await command("stop_unattended")
                else:
                    await sample(seq+4, wanted, release=True)
                await sample(seq+5, baseline, reserve=0)
                await sample(seq+6, baseline, reserve=0)
                assert len(writes) == 4+turn*2 and not (await runtime.journal.read()).command
        if drills:
            assert not (await runtime.journal.read()).autonomy
            key = "temperature" if backend == P12 else "value"
            assert [w.data[key] for w in writes] == [wanted, baseline]*3
            assert not hass.states.async_entity_ids("automation")
            return
        if backend == "onecta":
            runtime.detach()  # process loses the in-flight provider
            runtime.live.field.trim = None
            await scan()
            assert runtime.live.field.trim and runtime.status["reason"] == "interrupted_handoff"
            await command("stop_unattended")
            await scan()
            recovery = (await command("planner_status"))["recovery"]
            await sample(14, baseline)
            await sample(15, baseline)
            await command("reconcile_stopped", ticket=recovery, measured=baseline, verified_local_restore=True)
            await scan()
            assert len(writes) == 3 and not (await runtime.journal.read()).command
            return
        pending = (await runtime.journal.read()).command
        assert pending and await hass.config_entries.async_reload(entry.entry_id)
        runtime = entry.runtime_data.control.native
        await scan()
        assert len(writes) == 3 and (await runtime.journal.read()).command == pending
        assert runtime.status["recovery_pending"], runtime.status
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_reviewed_p1p2_independent_gateway_cycle(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    await test_fresh_act(hass, tmp_path, monkeypatch, freezer, hass_admin_user, "reviewed_p1p2", "act")


@blueprint.HASS
async def test_reviewed_p1p2_independent_gateway_drills(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """#1462: the reviewed route (raw receipts + signed gateway) runs the same
    drills as the direct route: stale evidence, unavailable readback, user
    override, release, an exhausted write budget, stop and reload."""
    await test_fresh_act(hass, tmp_path, monkeypatch, freezer, hass_admin_user, "reviewed_p1p2", "drills")
