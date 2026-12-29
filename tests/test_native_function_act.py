"""Fresh HA profiles and signed feedback through the registered integration."""
import time
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest
from tests import loop_clock
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml.native_fleet import holding
from custom_components.daikin_cycle_ml.native_profiles import CURVE, GUARD, HOT, MILD, PRICE, ROOM, SCHEDULE, SUN
from custom_components.daikin_cycle_ml.native_observation import observe, source
from tests.test_1086_live_provider import P12, V2, BUDGET, blueprint, call, pilot, real_reload  # noqa:F401
from tests.test_1086_device_reports import wire
from tests.test_1086_profiles import edit
from tests.test_1086_fleet import CASES


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("name,decision", [
    *((GUARD, b) for b in (P12, V2, "onecta")), ("fixed", "act"), ("flat", "act"), ("limited", "act"),
    ("ahead", "act"), ("ahead", "approve"),
    (SUN, "reviewed"), (PRICE, "reviewed"),
    *((feature, choice) for feature in (ROOM, MILD, SCHEDULE, HOT, SUN, PRICE, CURVE)
      for choice in ("act", "approve", "decline")),
])
async def test_native_function(hass, tmp_path, monkeypatch, freezer, hass_admin_user, name, decision):
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    limited = name == "limited"      # #1843: a flat price and a power limit that the run fits in
    ahead = name == "ahead"          # #1847: the plan of two hours starts in 15 minutes
    flat = limited or ahead or name == "flat"
    fixed = flat or name == "fixed"
    reviewed = decision == "reviewed"
    if reviewed:
        decision = "act"
    if fixed:
        name = PRICE
    _, backend, role, targets, initial, desired = CASES[MILD if name == SCHEDULE else name]
    if name == GUARD:
        backend, decision = decision, "act"
    if reviewed:
        from tests.test_1086_nc1_trim_shadow import TARGET
        backend, targets = P12, (TARGET,)
        initial, desired = (-1,), (1,)
    entry, runtime, sensor, _, trim, _ = await pilot(
        hass, tmp_path, monkeypatch, freezer, backend, "act", standalone=True)
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    origin = registry.async_get(sensor)
    bridge = hass.config_entries.async_get_entry(origin.config_entry_id)
    now = time.time()
    user = hass_admin_user.id

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)

    async def scan():
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        return runtime.status["functions"][name]

    try:
        assert not hass.states.async_entity_ids("automation")
        if backend != P12:
            data = dict(entry.data)
            data.pop("p1p2_map")
            hass.config_entries.async_update_entry(entry, data=data)
        if name in (MILD, SCHEDULE, CURVE):
            coordinator.data.source_entity_ids = (entry.data["p1p2_map"]["lw_setpoint"],)
            hass.config_entries.async_update_entry(entry, data=dict(entry.data, model="evlq08cv3"))
        coordinator._heat_loss = {"published": True}
        coordinator.indoor_temp_entity = "sensor.indoor"
        coordinator.backtest = {"history_days": 15, "blueprints": {MILD if name == SCHEDULE else name: {"days": 15}}}
        coordinator.solar_plan = {"learning": {"skill": .8}}
        coordinator.energy_setup = {"lines":{"solar":{"forecast_entries":["pv"]},"import_price":{"status":"found"}}}
        coordinator.day_plan = {"now": now, "house":{"ok":True,"cop":"measured"}, "price_kind":"dynamic"}
        if fixed:
            coordinator.day_plan.update(
                # #1839: a sensor with one rate all day is judged as a typed-in fixed price
                **(dict(price_kind="entity", flat_price=True) if flat else dict(price_kind="fixed")),
                actions=[dict(kind="preheat", start=now-50, end=now+500)],
                delayed_heat_advice=dict(model="measured_heat_arrival", measured_cop_only=True,
                    reference_feasible=True, modeled_saving=.03, starts=[now-50], ends=[now+500],
                    room_low_c=[20.0], room_high_c=[20.5], heat_kw=[2.5]))
            coordinator.day_plan["house"]["saving_kwh"] = .12
        if ahead:
            begin = now + 900
            coordinator.day_plan["actions"] = [dict(kind="preheat", start=begin, end=begin+7200)]
            coordinator.day_plan["delayed_heat_advice"].update(
                starts=[now-50, begin, begin+3600], ends=[begin, begin+3600, begin+7200],
                room_low_c=[20.0]*3, room_high_c=[20.5]*3, heat_kw=[0, 2.5, 2.5])
        if limited:
            coordinator.day_plan["house"]["cap"] = {"limit_kw": 5.0, "source": "option"}
            coordinator.solar_plan["base_load"] = {"workday": [.4, 1.2], "weekend": [None]}
        coordinator.dhw_schedule = {"cop_model":{"ok":True}}
        coordinator.dhw_usage = {"comfort_plan":dict(status="enough",tank_c=40,tank_sample_ts=now)}
        unit = {"target":"°C","curve":"°C","offset":"K"}.get(role,"state")
        mapping = {"write_budget":BUDGET, "lwt_offset":"climate.bridge0_lwt_deviation_heating"} if backend == P12 else {}
        sensors = []
        if reviewed:
            from tests.test_native_standalone_act import review_bridge
            publish_bridge = await review_bridge(hass, entry, runtime, sensor, user, monkeypatch, freezer)
            sensors = [sensor]
            mapping = {}
        elif name != GUARD:
            for index, target in enumerate(targets):
                domain, uid = target.split(".")
                for key, ident in ((domain, uid), ("sensor", uid+"_feedback")):
                    row = registry.async_get_or_create(key, bridge.domain, ident, suggested_object_id=ident,
                                                      device_id=origin.device_id, config_entry=bridge)
                sensors.append(row.entity_id)
                mapping[{ROOM:"room_climate", SUN:"lwt_offset", PRICE:"lwt_offset",
                         MILD:"quiet_mode", SCHEDULE:"quiet_mode", HOT:"dhw_target"}.get(name,"curve_1_0"+str(index))] = target
        cycle = hass.states.get(registry.async_get_entity_id("sensor", "daikin_cycle_ml",
                                          f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
        auto = dict(cycle.attributes["automation"], room_c=22 if name in (ROOM,MILD,SCHEDULE) else 20, outdoor_c=12,
                    running=True, run_min=90, defrost=False, curve_learning=name == GUARD, safe_to_adjust=True,
                    price_shift={"want":"preheat","window":{"start":now-50,"end":now+500}},
                    solar_boost={"want":name == SUN,"boost":dict(start=now-20,end=now+7200,extra_k=.6,
                        heat_kwh=6,boost_kwh=1.5,window_spare_kwh=4.2)},
                    dhw_boost={"want": name == HOT,"boost":{"start_ts":now-50,"end_ts":now+1000}})

        if ahead:
            auto["solar_boost"] = {"want": False}       # a solar window at that time goes first
            auto["price_shift"] = {"want": None, "reason": "not_yet", "window": coordinator.day_plan["actions"][0]}

        def publish(values):
            coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
            if reviewed:
                publish_bridge(values[0])
            else:
                for target, feedback, v in zip(targets, sensors, values):
                    hass.states.async_set(target, str(v), {"min":30 if name == HOT else -10,
                                          "max":60 if name == HOT else 10}, force_update=True)
                    hass.states.async_set(feedback, str(v), {"unit_of_measurement":unit}, force_update=True)
            hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes, controls={backend:mapping},
                                  automation=dict(auto)))

        publish(initial)
        await hass.async_block_till_done(wait_background_tasks=True)
        request = edit(await command("read_profiles"), name)
        if name == SCHEDULE:
            from homeassistant.util import dt as dt_util
            start = dt_util.as_local(dt_util.utc_from_timestamp(now-900)).strftime("%H:%M")
            end = dt_util.as_local(dt_util.utc_from_timestamp(now+7200)).strftime("%H:%M")
            request["values"]["quiet_hours"] = start + "-" + end
        if name == HOT:
            request["values"]["strategy"] = "extra"
        mode = "act" if decision == "act" else "ask"
        await command("save_profile", **dict(request, mode=mode))
        state = await scan()
        assert runtime.status["requested_modes"][name] == mode
        assert not trim
        if name != GUARD:
            assert name in runtime.live.routes, (state,runtime.status)
            s = await wire(hass, tmp_path, NS(), name, entry.entry_id)
            s.pin.update(split_hybrid=name in (CURVE, MILD, SCHEDULE), expires=now+3600)
            s.save()
            sequence = 0

            async def report(values, rollback=False):
                nonlocal sequence
                sequence += 1
                freezer.tick(2)
                publish(values)
                await hass.async_block_till_done(wait_background_tasks=True)
                await s.call(dict(channel=await s.call(), sequence=sequence,
                    measured=int(time.time()) if reviewed else time.time(), cached=False,
                    rows=[[unit,v] for v in values], exclusive=True, permitted=True, reserve=100,
                    disinfection_clear=True, settled=False, release=False, rollback=rollback,
                    curve_request="request", last_sync=now-864000))
                return await scan()

            assert await report(initial) == "fresh_reports_required"
            state = await report(initial)
            if name != CURVE:
                assert state == "readiness_required", state
                for n in range(31):
                    ts = now - 15*86400 + n*43200
                    for stamp in (ts-1801,ts):
                        await hass.async_add_executor_job(observe, runtime.journal, source(runtime, cycle),
                            stamp, stamp, 1, 0, True, "native.observation."+name + (".efficiency" if fixed else ""))
                state = await scan()
        assert state == "awaiting_consent", (state,runtime.function_reviews)
        if fixed:
            for field, invalid in (("measured_cop_only", False), ("reference_feasible", False),
                                   ("modeled_saving", 0), ("heat_kw", [2.5, 2.5, 0] if ahead else [0]), ("room_high_c", [40])):
                with monkeypatch.context() as patch:
                    patch.setitem(coordinator.day_plan["delayed_heat_advice"], field, invalid)
                    assert await scan() == "readiness_required"
            with monkeypatch.context() as patch:
                patch.setitem(coordinator.day_plan["house"], "saving_kwh", 0)
                assert await scan() == "readiness_required"
            assert await scan() == "awaiting_consent"
        if name == HOT:
            old = coordinator.dhw_usage
            coordinator.dhw_usage = {"comfort_plan": [42]}
            assert await scan() == "incomplete_evidence"
            coordinator.dhw_usage = old
            assert await scan() == "awaiting_consent"
        view = await command("read_profiles")
        row = view["profiles"][name]
        assert row["effective"] == "advise"
        if name != GUARD:
            assert row["function"]["backend"] == backend
            assert row["function"]["preferred_backend"] == row["values"].get("backend", "auto")
            assert row["function"]["preferred_operation"] == row["values"].get("method", row["values"].get("control_mode", "auto"))
            assert row["function"]["operation"]
            assert row["function"]["sample_age"] == 0
            assert row["function"]["report_budget"] == 100
            assert "public_key" not in row["function"]
            if name != CURVE:
                progress = runtime.status["function_progress"][name]
                assert set(progress) == {"progress", "advise_days", "need_days"}
                assert progress["progress"]["scored"] and progress["progress"]["last"]
                assert all(key not in progress["progress"] for key in ("ticket", "binding", "targets", "sensors"))
        args = dict(feature=name, scope=row["scope"], revision=view["revision"])
        await command("authorize_function", **args, ticket="0"*32, error="stale_proposal")
        service = {ROOM:("climate","set_hvac_mode"),MILD:("select","select_option"),SCHEDULE:("select","select_option")}.get(name, ("number","set_value"))
        if reviewed:
            service = ("climate", "set_temperature")
        calls = async_mock_service(hass,*service)
        with monkeypatch.context() as patch:
            patch.setitem(runtime.function_reviews[name], "until", 0)
            await command("authorize_function", **args, ticket=row["function"]["ticket"], error="stale_proposal")
        assert not calls and not trim
        assert hass.states.get(cycle.entity_id).state not in ("unknown", "unavailable")
        await command("authorize_function", **args, ticket=row["function"]["ticket"])
        state = await scan()
        if mode == "ask":
            assert state == "ask_pending" and not calls
            assert runtime.status["function_modes"][name] == "ask"
            offer = await command("function_status", feature=name)
            ticket = offer["ticket"]
            if name == ROOM and decision == "approve":
                evaluate = runtime.evaluate

                def broken_advisory(*args, **kwargs):
                    if kwargs.get("native"):
                        raise ValueError("late advisory failure")
                    return evaluate(*args, **kwargs)

                with monkeypatch.context() as patch:
                    patch.setattr(runtime, "evaluate", broken_advisory)
                    result = await scan()
                    assert runtime.status["settings_status"] == "recovery"
                    assert name not in runtime.live.offers
                    await command("function_status", feature=name, error="no_current_proposal")
                    await command("function_approve", feature=name, ticket=ticket, error="no_current_proposal")
                    assert not calls
                    assert result == "readiness_required"
                    assert name not in runtime.status["function_modes"]
                assert await scan() == "ask_pending"
                new_ticket = (await command("function_status", feature=name))["ticket"]
                assert new_ticket != ticket
                ticket = new_ticket
            # Revoking the enrolling administrator withdraws an open Ask
            # even if the device evidence and original deadline are current.
            async def revoked(uid):
                assert uid == user
                return NS(is_admin=True, is_active=False)

            with monkeypatch.context() as patch:
                patch.setattr(hass.auth, "async_get_user", revoked)
                assert await scan() == "owner_lost"
                assert not calls and name not in runtime.live.offers
            assert await scan() == "ask_pending"
            await command("function_approve", feature=name, ticket=ticket, error="stale_proposal")
            ticket = (await command("function_status", feature=name))["ticket"]
            await command("function_approve", feature=name, ticket="0"*32, error="stale_proposal")
            # Expire only this offer, keeping signed equipment observations fresh.
            runtime.live.offers[name] = replace(runtime.live.offers[name], expires=time.time())
            await command("function_approve", feature=name, ticket=ticket, error="no_current_proposal")
            assert await scan() == "ask_pending" and not calls
            current = await command("function_status", feature=name)
            assert current["ticket"] != ticket and not current["returning"]
            await command("function_" + decision, feature=name, ticket=current["ticket"])
            if decision == "decline":
                assert await scan() == "declined" and not calls
                view = await command("read_profiles")
                await command("stop_function", feature=name, revision=view["revision"])
                await scan()
                assert not calls and not trim and not hass.states.async_entity_ids("automation")
                assert not (await command("read_profiles"))["profiles"][name]["enrolled"]
                return
            state = await scan()
        if ahead:
            waiting = "idle" if mode == "act" else "approved_waiting"
            assert state == waiting and not calls and runtime.status["function_modes"][name] == mode
            if mode == "ask":
                # Another window is another request: the approval does not cover it.
                action = coordinator.day_plan["actions"][0]
                action["end"] -= 3600
                publish(initial)
                assert await scan() == "ask_pending" and not runtime.live.held
                action["end"] += 3600
                publish(initial)
                assert await scan() == "ask_pending" and not calls
                current = await command("function_status", feature=name)
                assert current["expires"] == begin + 7200 - 2700
                await command("function_approve", feature=name, ticket=current["ticket"])
            for _ in range(2):
                assert await report(initial) == waiting and not calls
            # The command is due. Jumping the clock would let unrelated refreshes replace the sample.
            monkeypatch.setattr("custom_components.daikin_cycle_ml.native_ask_intent.LEAD_S", 900.0)
            await report(initial)
            state = runtime.status["functions"][name]
            assert time.time() < begin and calls and not runtime.live.held
        if name == GUARD:
            assert runtime.guard_pause and state == "learning_paused"
            for turn in range(3):
                if turn == 1:
                    assert await hass.config_entries.async_reload(entry.entry_id)
                    runtime = entry.runtime_data.control.native
                    coordinator = entry.runtime_data
                    coordinator.indoor_temp_entity = "sensor.indoor"
                    publish(initial)
                    assert await scan() == "learning_paused"
                auto["curve_learning"] = False
                for expected in [True, False]:
                    freezer.tick(2)
                    publish(initial)
                    await scan()
                    assert runtime.guard_pause is expected
                if turn == 0:
                    # Age the measurement alone. Jumping HA's entire clock also
                    # schedules unrelated refreshes that can replace the sample.
                    coordinator.data.last_sample_ts = time.time() - 121
                    assert await scan() == "learning_paused"
                    assert runtime.guard_pause and runtime.clear_since is None
                if turn == 1:
                    auto["curve_learning"] = None
                    publish(initial)
                    assert await scan() == "learning_paused"
                    assert runtime.guard_pause and runtime.clear_since is None
                # A local learning request overrides a previously clear state.
                auto["curve_learning"] = True
                publish(initial)
                assert await scan() == "learning_paused"
                assert not calls and not trim
        else:
            assert len(calls) == 1 and state == "waiting_readback", (state,calls)
            pending = (await command("read_profiles"))["adjustments"][name]
            assert not pending["steps"][0]["confirmed"]
            assert pending["steps"][0]["before"] == initial[0]
            assert pending["steps"][0]["wanted"] == desired[0]
            assert "adjustments" not in runtime.status
            intermediate = list(initial)
            intermediate[0] = desired[0]
            await report(intermediate)
            assert len(calls) == (2 if name == CURVE and mode == "act" else 1)
            if reviewed:
                assert calls[0].data["temperature"] == desired[0]
                auto["solar_boost"] = {"want": False}
                auto["price_shift"] = {"want": "none"}
                publish(intermediate)
                # A P1/P2 climate change is observed independently of the
                # service call; the return requires a signed rollback while
                # the ordinary manual-change precaution remains active.
                result = await report(intermediate, rollback=True)
                if len(calls) < 2:
                    result = await report(intermediate, rollback=True)
                assert len(calls) == 2 and calls[-1].data["temperature"] == initial[0], (result, runtime.status)
                await report(initial, rollback=True)
                await scan()
                assert len(calls) == 2
                return
            if name == CURVE:
                for i in range(1,4):
                    if mode == "ask":
                        assert await scan() == "ask_pending" and len(calls) == i
                        point = await command("function_status", feature=name)
                        assert point["payload"]["entity_id"] == targets[i]
                        await command("function_approve", feature=name, ticket=point["ticket"])
                        assert len(calls) == i + 1
                    intermediate[i] = desired[i]
                    await report(intermediate)
                assert len(calls) == 4
        if fixed:
            if limited:
                coordinator.solar_plan["base_load"]["workday"] = [.4, 2.1]      # the house now uses too much
            else:
                coordinator.day_plan["price_kind"] = "dynamic"
                coordinator.day_plan.pop("flat_price", None)
            if await scan() == "ask_pending":          # putting it back is a request of its own
                back = await command("function_status", feature=name)
                assert back["returning"]
                await command("function_approve", feature=name, ticket=back["ticket"])
            assert len(calls) == 2 and calls[-1].data["value"] == initial[0]
            await report(initial)
            assert await scan() == ("peak_limit" if limited else "readiness_required") and len(calls) == 2
        if name == MILD and mode == "act":
            await report(intermediate, rollback=True)
            assert len(calls) == 2
            assert await report(initial, rollback=True) == "stopped"
        view = await command("read_profiles")
        assert view["profiles"][name]["enrolled"]
        await command("save_profile", **edit(view,name), error="stop_unattended_first")
        row = view["profiles"][name]
        if name in (GUARD, CURVE):
            assert not row["live"]
        else:                                               # #1915: all ordinary numbers, while DCM holds its change
            held = await hass.async_add_executor_job(holding, runtime.journal)
            changed = {}
            for key in row["live"]:
                if grid := row["fields"][key]["grid"]:
                    up = row["values"][key] + grid[2]
                    changed[key] = up if up <= grid[1] else row["values"][key] - grid[2]
            assert len(changed) >= 2
            await command("save_profile", feature=name, mode=mode, revision=view["revision"], scope=row["scope"],
                          values={**row["values"], **changed})
            await scan()
            view = await command("read_profiles")
            after = view["profiles"][name]
            assert after["enrolled"] and after["mode"] == mode and changed.items() <= after["values"].items()
            assert runtime.status["functions"][name] not in ("binding_changed", "unsupported_mapping")
            assert await hass.async_add_executor_job(holding, runtime.journal) == held
        await command("stop_function", feature=name, revision=view["revision"])
        # Changing tariff already restored and confirmed the fixed-rate step above.
        if name != GUARD and not (name == MILD and mode == "act") and not fixed:
            await scan()
            for i in reversed(range(len(initial))):
                intermediate[i] = initial[i]
                await report(intermediate)
            assert len(calls) == 2*len(initial)
        await scan()
        assert not (await command("read_profiles"))["profiles"][name]["enrolled"]
        assert not trim and not hass.states.async_entity_ids("automation")
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


def test_no_feedback_for_another_binding():
    from custom_components.daikin_cycle_ml.native_runtime import _feedback

    assert _feedback(None, "pump") == {}
    assert _feedback(NS(report=NS(authority=NS(binding="other"))), "pump") == {}
