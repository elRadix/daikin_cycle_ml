"""HA administrator pilot. No fixture grants the production integration authority."""
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import native_provider as provider
from custom_components.daikin_cycle_ml.native_commission import COMMAND
from tests.native_backend_replay import channel, P12, V2, V1
from tests.native_trim_replay import installation
from tests.test_1086_nc1_trim_shadow import prepare, BUDGET, blueprint, real_reload  # noqa: F401


async def call(hass, entry, action, *, user="owner", error=None, **data):
    handler, schema = hass.data["websocket_api"][COMMAND]
    conn = Mock(user=SimpleNamespace(is_admin=user != "guest", is_active=True, id=user))
    msg = schema(dict(id=1, type=COMMAND, entry_id=entry.entry_id, action=action, **data))
    handler(hass, conn, msg)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not conn.async_handle_exception.called, conn.async_handle_exception.call_args
    if error:
        assert conn.send_error.call_args.args[-1] == error
        return
    assert not conn.send_error.called, conn.send_error.call_args
    return conn.send_result.call_args.args[-1]


async def pilot(hass, tmp_path, monkeypatch, freezer, backend, mode, *, device=None, standalone=False):
    freezer.move_to("2026-12-14T12:01:30+00:00")
    installed, selected, sample = installation(mode) if backend == "onecta" else channel(backend, mode)
    target = selected.target
    params = dict(backend=backend, run_mode=mode, min_offset=-3, cooldown_hours=.5, house_settings=False,
                  follow_advice=False, follow_room_setpoint=False, offset_entity=target)
    if backend == V2:
        params.update(offset_entity="", esp_target_entity=target, esp_working_memory=True)
    entry, cycle, config = await prepare(hass, tmp_path, standalone=standalone, **params)
    runtime = entry.runtime_data.control.native
    registry = er.async_get(hass)
    sensor = "sensor.bridge0_lwt_deviation_heating" if backend == P12 else "sensor.independent_feedback"
    if backend == P12:
        row = registry.async_get(target)
        bridge = hass.config_entries.async_get_entry(row.config_entry_id)
        device_id = row.device_id
    else:
        bridge = MockConfigEntry(domain="mqtt" if backend == V2 else "daikin_onecta")
        bridge.add_to_hass(hass)
        device_id = dr.async_get(hass).async_get_or_create(config_entry_id=bridge.entry_id,
                                                          identifiers={(bridge.domain, "hydro")}).id
        registry.async_get_or_create("number", bridge.domain, "nco", suggested_object_id=target.split(".")[1],
                                     device_id=device_id, config_entry=bridge, translation_key="leaving_water_offset")
        # These positive pilots represent one verified target/telemetry
        # installation, not an arbitrary Onecta or ESP endpoint beside P1/P2.
        source = registry.async_get_or_create("sensor", bridge.domain, "nco_source",
            suggested_object_id="guarded_native_source", device_id=device_id, config_entry=bridge)
        hass.states.async_set(source.entity_id, "online", entry.runtime_data.data.attrs)
        hass.config_entries.async_update_entry(entry, data={
            **entry.data, "source_type": "monolithic", "source_sensor": source.entity_id,
        })
        entry.runtime_data.source_type = "monolithic"
        entry.runtime_data.source_entity = source.entity_id
        entry.runtime_data.data.source_entity_ids = (source.entity_id,)
    hass.states.async_remove(sensor)
    registry.async_get_or_create("sensor", bridge.domain, "verified", suggested_object_id=sensor.split(".")[1],
                                 device_id=device_id, config_entry=bridge)
    controls = dict(cycle.attributes["controls"])
    controls[backend] = {"lwt_target" if backend == V2 else "lwt_offset": target}
    if backend == P12:
        controls[backend].update(write_budget=BUDGET)
    if backend == V2:
        monkeypatch.setattr(provider, "paired_esp_controls", lambda *_: controls[backend])
    controls["unit_control"] = {"setpoint_mode": "weather_dependent"}
    controls["p1p2_writes"] = {"lwt_offset": "yes"}
    auto = dict(cycle.attributes["automation"], mode="heating", heating=True, defrost=False, curve_learning=False,
                safe_to_adjust=True, room_c=sample.room_c, outdoor_c=sample.outdoor_c, lw_setpoint_c=sample.water_c)
    limits = sample.limits
    value = sample.offset.magnitude

    if device:
        from dataclasses import replace
        value = await device.read()
        low, high, step = device.limits
        limits = replace(limits, minimum=low, maximum=high, step=step)
        auto["lw_setpoint_c"] = value if backend == V2 else auto["lw_setpoint_c"]

    def publish(v):
        if backend == P12:
            hass.states.async_set(target, "heat", dict(temperature=v, min_temp=-10, max_temp=10, target_temp_step=1))
        else:
            hass.states.async_set(target, str(v), dict(min=limits.minimum, max=limits.maximum, step=limits.step,
                                                      device_class="temperature_delta", unit_of_measurement="°C" if backend == V2 else "K"))
        hass.states.async_set(sensor, str(v), {"unit_of_measurement": "°C" if backend == V2 else "K"})

    freezer.tick(-1900)
    publish(value)
    freezer.tick(1900)
    publish(value)
    hass.states.async_set(BUDGET, "100")
    hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes, automation=auto, controls=controls))
    await hass.async_block_till_done(wait_background_tasks=True)
    entry.runtime_data.data.last_sample_ts = entry.runtime_data.data.last_success_ts = time.time()
    tracker = runtime.tracker
    tracker.state["changes"] = []
    gate = {"allowed": True, "gated": True}
    monkeypatch.setattr(tracker, "summary", lambda: {"act_gate": {"automation.nc1": gate}})
    writes = async_mock_service(hass, "climate", "set_temperature") if backend == P12 else async_mock_service(
        hass, "number", "set_value")
    if device:
        async def route(service):
            assert service.data["entity_id"] in (target, [target])
            await device.write(hass, service.data["temperature" if backend == P12 else "value"])
            writes.append(service)

        domain, action = ("climate", "set_temperature") if backend == P12 else ("number", "set_value")
        hass.services.async_register(domain, action, route)
    runtime.schedule()
    await hass.async_block_till_done(wait_background_tasks=True)
    status = runtime.status
    assert status["phase"] == ("monitoring" if standalone else "shadow"), status
    return entry, runtime, sensor, publish, writes, gate


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("backend", [P12, V2, "onecta"])
@pytest.mark.parametrize("mode", ["ask", "act"])
async def test_live_commission(hass, tmp_path, monkeypatch, freezer, backend, mode):
    entry, runtime, sensor, publish, writes, gate = await pilot(hass, tmp_path, monkeypatch, freezer, backend, mode)
    try:
        if mode == "act":
            await runtime.journal.advance(await runtime.journal.read(), "restored")
        info = await call(hass, entry, "review", feedback=sensor)
        assert (await call(hass, entry, "planner_status"))["feedback"] == sensor
        assert info["backend"] == backend and info["mode"] == mode and not writes
        assert hass.states.is_state("automation.nc1", "on")
        before, wanted = info["original"], info["requested"]
        ticket = info["ticket"]

        async def send(action, **kw):
            return await call(hass, entry, action, ticket=ticket, **kw)

        await send("approve_"+mode, measured=before, verified_pairing_and_limits=True)
        assert runtime.status["phase"] == "sending", runtime.status
        assert len(writes) == 1
        await send("confirm_adjustment", measured=wanted, error="unconfirmed_device_change")
        freezer.tick(1)
        publish(wanted)
        freezer.tick(1)
        await send("confirm_adjustment", measured=wanted)
        assert (await send("status"))["phase"] == "held"
        await send("restore", measured=wanted)
        assert runtime.status["phase"] == "returning"
        assert [c.data["temperature" if backend == P12 else "value"] for c in writes] == [wanted, before]
        freezer.tick(1)
        publish(before)
        freezer.tick(1)
        await send("confirm_return", measured=before)
        assert runtime.status["phase"] == "restored", runtime.status
        assert hass.states.is_state("automation.nc1", "on")
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_commission_denials(hass, tmp_path, monkeypatch, freezer):
    import json
    from dataclasses import replace
    import voluptuous as vol
    from custom_components.daikin_cycle_ml.native_journal import encode

    entry, runtime, sensor, publish, writes, gate = await pilot(hass, tmp_path, monkeypatch, freezer, P12, "ask")

    async def review(error=None):
        return await call(hass, entry, "review", feedback=sensor, error=error)

    try:
        row = await runtime.journal.read()
        with pytest.raises(Unauthorized):
            await call(hass, entry, "review", user="guest")
        with pytest.raises(vol.Invalid):
            await call(hass, entry, "review", measured=True)
        await call(hass, SimpleNamespace(entry_id="unknown"), "review", error="unknown_installation")
        with monkeypatch.context() as patch:
            patch.setattr(runtime.tracker, "native", None)
            await review("runtime_offline")
        with monkeypatch.context() as patch:
            patch.setattr(runtime, "current", lambda: False)
            await review("no_verified_original")
        await call(hass, entry, "review", feedback="sensor.missing", error="unverified_channel")
        await call(hass, entry, "review", feedback="sensor.bridge0_lwt_lwt_setpoint", error="bridge_mapping")
        with pytest.raises(provider.Blocked, match="missing_measurement"):
            provider.number("nan")
        with pytest.raises(provider.Blocked, match="unsupported_route"):
            provider.resolve(runtime, V1, "number.unknown", sensor, SimpleNamespace(attributes={"controls": {}}))
        data = json.loads(row.original)
        inputs = data["config"]["use_blueprint"]["input"]
        inputs["room_sensor"] = "sensor.some_room"
        with pytest.raises(provider.Blocked, match="unsupported_preferences"):
            provider.Provider(runtime, replace(row, original=encode(data)), "owner", sensor)
        del inputs["room_sensor"]
        inputs["house_settings"] = True
        with pytest.raises(provider.Blocked, match="no_safe_step"):
            provider.Provider(runtime, replace(row, original=encode(data)), "owner", sensor)
        gate["grandfathered"] = True
        await review("readiness_or_override")
        del gate["grandfathered"]
        hass.states.async_set(BUDGET, "21")
        await review("write_budget")
        hass.states.async_set(BUDGET, "22")
        one = await review()
        site = runtime.provider
        assert site.delivery(None, 0) is None
        with monkeypatch.context() as patch:
            patch.setattr(site, "cycle_id", "sensor.other")
            with pytest.raises(provider.Blocked, match="installation_changed"):
                site.cycle()
        cycle = site.cycle()
        with monkeypatch.context() as patch:
            def override(controls):
                patch.setattr(site, "cycle", lambda: SimpleNamespace(attributes=dict(cycle.attributes, controls=controls)))
            controls = dict(cycle.attributes["controls"])
            row = er.async_get(hass).async_get(site.target)
            mqtt = hass.config_entries.async_get_entry(row.config_entry_id)
            mode = er.async_get(hass).async_get_or_create("select", "mqtt", "fixture_wd",
                suggested_object_id="wd", config_entry=mqtt, device_id=row.device_id)
            controls[P12] = dict(controls[P12], setpoint_mode=mode.entity_id)
            hass.states.async_set(mode.entity_id, "ABS")
            override(controls)
            with pytest.raises(provider.Blocked, match="fixed_mode"):
                site.verify()
        await call(hass, entry, "cancel", ticket=one["ticket"], user="other", error="wrong_session")
        await call(hass, entry, "cancel", ticket=one["ticket"])
        assert site.select() is None
        info = await review()
        params = dict(ticket=info["ticket"], measured=info["original"], verified_pairing_and_limits=True)
        await call(hass, entry, "approve_act", error="approval_mismatch", **params)
        await call(hass, entry, "restore", ticket=info["ticket"], error="owned_value_required")
        runtime.provider.issued = replace(runtime.provider.issued, seconds=runtime.provider.issued.seconds - 1801)
        await call(hass, entry, "approve_ask", error="expired_or_used", **params)
        params["ticket"] = (await review())["ticket"]
        hass.states.async_set(sensor, "-1", {"unit_of_measurement": "K", "revision": 2})
        await call(hass, entry, "approve_ask", error="proposal_changed", **params)
        hass.states.async_set(sensor, "unavailable")
        await review("unavailable_or_optimistic")
        with monkeypatch.context() as patch:
            patch.setattr(runtime, "journal", SimpleNamespace(read=Mock(side_effect=KeyError)))
            await review("incomplete_evidence")
        assert not writes and hass.states.is_state("automation.nc1", "on")
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_budget_and_manual_takeover(hass, tmp_path, monkeypatch, freezer):
    entry, runtime, sensor, publish, writes, gate = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act")
    try:
        info = await call(hass, entry, "review", feedback=sensor)
        assert (await call(hass, entry, "planner_status"))["feedback"] == sensor
        site = runtime.provider
        cycle = site.cycle()
        quota = "sensor.onecta_quota"
        registry = er.async_get(hass)
        target = registry.async_get(site.target)
        registry.async_get_or_create("sensor", "daikin_onecta", "quota", config_entry=hass.config_entries.async_get_entry(
            target.config_entry_id), device_id=target.device_id, suggested_object_id="onecta_quota")
        hass.states.async_set(quota, "21")
        with monkeypatch.context() as patch:
            controls = dict(cycle.attributes["controls"], onecta_ratelimit=quota)
            patch.setattr(site, "cycle", lambda: SimpleNamespace(attributes={"controls": controls}))
            with pytest.raises(provider.Blocked, match="cloud_limit"):
                site.budget(2)
        ticket = info["ticket"]
        await call(hass, entry, "approve_act", ticket=ticket, measured=info["original"], verified_pairing_and_limits=True)
        assert len(writes) == 1
        await call(hass, entry, "cancel", ticket=ticket, error="return_required")
        freezer.tick(1)
        publish(info["requested"])
        freezer.tick(1)
        await call(hass, entry, "confirm_adjustment", ticket=ticket, measured=info["requested"])
        runtime.tracker.state["changes"].append(dict(ts=time.time(), by="user", entity=site.target, new=info["requested"]))
        await call(hass, entry, "restore", ticket=ticket, measured=info["requested"], error="manual_takeover")
        assert len(writes) == 1 and site.permit is None
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
