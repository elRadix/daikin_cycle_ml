"""A tank temperature through ESPAltherma leaves the unit's own curve intact (#1581).

The entities and the curve are those of Prod 1: the number shows 51 while the unit
aims for 53, because the curve runs from 51 to 60 °C. The fake follows the ESPAltherma
v2 firmware: a target is held in the working memory, "Restore" gives the curve back.
"""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml import native_self_check as check
from custom_components.daikin_cycle_ml import native_tank_curve as tc
from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml.native_fleet import obligations
from custom_components.daikin_cycle_ml.native_profiles import HOT
from custom_components.daikin_cycle_ml.native_provider import Blocked
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from tests import loop_clock
from tests.test_1086_live_provider import V2, blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit
from tests.test_1581_onecta_schedule import until

CURVE = (51, 60)


class Esp:
    """The hot-water target of ESPAltherma v2, and the thermostat of the unit behind it."""

    def __init__(self, hass, device, bridge):
        registry = er.async_get(hass)

        def add(domain, name):
            return registry.async_get_or_create(domain, "mqtt", name, suggested_object_id=name, device_id=device,
                                                config_entry=bridge).entity_id
        self.hass, self.registry_add = hass, add
        self.number, self.sensor = add("number", "espaltherma_hot_water_target"), add("sensor", "espaltherma_dhw_setpoint")
        self.button, self.held, self.kept, self.curve = "", -1, (-1, -1), CURVE
        self.ram, self.follows, self.ceiling, self.writes, self.restores = True, True, 61, [], 0
        hass.services.async_register("number", "set_value", self.set)
        hass.services.async_register("button", "press", self.press)
        self.report()

    def report(self):
        aims = min(self.held, self.ceiling) if self.held >= 0 and self.follows else 53
        self.hass.states.async_set(self.number, str(self.held if self.held >= 0 else self.curve[0]), dict(
            min=45.0, max=60.0, step=1.0, effective=aims, ceiling=self.ceiling, unit_of_measurement="°C",
            curve_low=self.held if self.held >= 0 else self.curve[1], saved=self.curve[0], restoring=False,
            curve_orig_hi=self.kept[0], curve_orig_lo=self.kept[1], ram_only=self.ram, held=self.held), force_update=True)
        self.hass.states.async_set(self.sensor, str(aims + .1), {"unit_of_measurement": "°C"}, force_update=True)
        if self.kept[0] >= 0 and not self.button:
            self.button = self.registry_add("button", "espaltherma_hot_water_target_restore")
        if self.button:
            self.hass.states.async_set(self.button, "unknown")

    async def set(self, msg):
        self.writes.append(msg.data["value"])
        if self.kept[0] < 0:
            self.kept = self.curve
        self.held = int(msg.data["value"])
        self.report()

    async def press(self, msg):
        assert msg.data["entity_id"] in (self.button, [self.button])
        self.restores += 1
        self.held, self.kept = -1, (-1, -1)
        self.report()


@pytest.fixture
async def unit(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    from tests.test_1614_tank_target import simulated_installer_fields
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_target.hygiene_fields", simulated_installer_fields)
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, *_ = await pilot(hass, tmp_path, monkeypatch, freezer, V2, "act", standalone=True)
    coordinator, user, registry = entry.runtime_data, hass_admin_user.id, er.async_get(hass)
    source = registry.async_get(coordinator.source_entity)
    esp = Esp(hass, source.device_id, hass.config_entries.async_get_entry(source.config_entry_id))
    hass.config_entries.async_update_entry(entry, data={k: v for k, v in entry.data.items() if k != "p1p2_map"})
    sources = coordinator.data.source_entity_ids
    coordinator.observation_history = {"water_days": [str(d) for d in range(14)], "hours": []}
    coordinator.backtest = {"history_days": 30, "blueprints": {HOT: {"days": 30}}}
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_enrollment.verdict", lambda *_, **k: dict(
        allowed=True, reasons=[], advise_days=14, need_days=7, gated=True))
    cycle = hass.states.get(registry.async_get_entity_id("sensor", "daikin_cycle_ml",
                                                         f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
    boost = dict(start_ts=time.time() + 60, end_ts=time.time() + 7200)
    auto = dict(cycle.attributes["automation"], room_c=20, outdoor_c=8, running=True, run_min=90, defrost=False,
                curve_learning=False, safe_to_adjust=True)
    s = NS(entry=entry, runtime=runtime, esp=esp, coordinator=coordinator, boost=boost, want=True, tank=48., hygiene="ok", manual_queue=False)

    # The integration also publishes this sensor by itself: let it say the same as the test.
    real = sensor.automation_attrs
    monkeypatch.setattr(sensor, "automation_attrs", lambda snap, coord: {
        **real(snap, coord), "controls": {V2: {"dhw_target": esp.number}},
        "automation": dict(auto, dhw_boost={"want": s.want, "boost": boost if s.want else None})})

    async def scan(tick=2, poll=True):
        freezer.tick(tick)
        coordinator.day_plan = {"now": time.time()}
        coordinator.dhw_schedule = {"legionella": {"status": s.hygiene, "scheduled": {"enabled": 1, "start_hour": (dt_util.as_local(dt_util.utc_from_timestamp(time.time())).hour + 12) % 24, "duration_min": 30}}}
        if hasattr(s, "hygiene_override"):
            coordinator.dhw_schedule["legionella"] = s.hygiene_override
        if coordinator.dhw_schedule["legionella"]["status"] == "ok":
            coordinator.dhw_schedule["legionella"]["last_hot_ts"] = time.time() - 86400
        coordinator.dhw_usage = {"comfort_plan": dict(status="enough", tank_c=s.tank, tank_sample_ts=time.time())}
        if s.manual_queue:
            wall = dt_util.as_local(dt_util.utc_from_timestamp(time.time()))
            coordinator.dhw_schedule.update(source="schedule", current={"enabled": True}, ts=time.time(), reheats=[])
            coordinator.dhw_schedule["legionella"]["scheduled"] = {"enabled": 1, "start_hour": (wall.hour+12)%24, "duration_min": 30}
            coordinator.dhw_usage["hp_max_tank_c"] = coordinator.dhw_usage["hp_max_proven_tank_c"] = 60
            coordinator.data.state = "idle"
            auto["running"] = False
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        if poll:
            esp.report()
        for _ in range(5):
            coordinator.data.source_entity_ids = sources
            hass.states.async_set(cycle.entity_id, cycle.state, dict(
                cycle.attributes, controls={V2: {"dhw_target": esp.number}},
                automation=dict(auto, dhw_boost={"want": s.want, "boost": boost if s.want else None})))
            runtime.schedule()
            await hass.async_block_till_done(wait_background_tasks=True)
            outcome = runtime.status["functions"][HOT]
            if outcome not in ("cycle_changed", "installation_changed", "binding_changed"):
                break
        return outcome

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)

    async def allow():
        assert await scan() == "awaiting_consent"
        view = await command("read_profiles")
        row = view["profiles"][HOT]
        await command("authorize_function", feature=HOT, scope=row["scope"], revision=view["revision"],
                      ticket=row["function"]["ticket"])

    s.scan, s.command, s.allow = scan, command, allow
    s.sent = lambda: len(esp.writes) + esp.restores
    await scan()
    wanted = edit(await command("read_profiles"), HOT)
    wanted["values"].update(strategy="extra", boost_k=5)
    await command("save_profile", **dict(wanted, mode="act"))
    yield s
    await hass.config_entries.async_unload(entry.entry_id)


async def _assert_just_confirmed_hold(hass, s):
    details = {}
    phases = await hass.async_add_executor_job(obligations, s.runtime.journal, details)
    assert phases.get(HOT) == "return_pending", "confirmed obligation is missing"
    proof = details[HOT]
    now = time.time()
    assert proof["waiting"] is False and proof["returning"] is False
    assert 0 < proof["sent"] < proof["confirmed_at"] <= now
    assert now - proof["confirmed_at"] <= 60, "fresh confirmation is required"
    assert len(proof["steps"]) == 1
    step = proof["steps"][0]
    assert (step["entity"], step["wanted"], step["confirmed"]) == (s.esp.number, 58, True)
    readings, seen = tc.observe(hass, s.esp.number, s.esp.sensor, now)
    assert readings == (58,) and proof["sent"] < seen <= now and now - seen <= 60
    feedback = s.runtime.status["function_feedback"][HOT]
    assert feedback["state"] == "confirmed" and feedback["by"] == "espaltherma"


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("consume_confirmation", [False, True])
async def test_holds_a_target_and_gives_the_curve_back(hass, unit, consume_confirmation):
    s, e = unit, unit.esp
    with pytest.raises(AssertionError, match="confirmed obligation is missing"):
        await _assert_just_confirmed_hold(hass, s)
    await s.allow()
    assert not e.writes
    await until(s, ("sending",))
    assert e.writes == [58]                                   # 5 K above the 53 the unit aimed for, not above "51"
    if consume_confirmation:
        # Another scan may consume the transient confirmation before the observer sees it.
        await until(s, ("confirmed", "holding"))
        assert await s.scan() == "holding"
    await until(s, ("confirmed", "holding"))
    await _assert_just_confirmed_hold(hass, s)                  # holding alone is not proof of a fresh confirmation
    assert await s.scan(tick=300) == "holding"
    with pytest.raises(AssertionError, match="fresh confirmation is required"):
        await _assert_just_confirmed_hold(hass, s)
    e.follows = False                                         # the heat pump restarts: ESPAltherma writes it again
    assert await s.scan() == "holding"
    e.follows = True
    s.want = False
    await until(s, ("returning",))
    await until(s, ("confirmed", "idle"))
    assert (e.restores, e.held, e.curve, e.writes) == (1, -1, CURVE, [58])     # never "51" written back
    for _ in range(3):
        assert await s.scan(tick=60) != "sending"


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_unit_that_does_not_follow_gets_its_curve_back(hass, unit):
    s, e = unit, unit.esp
    e.follows = False
    await s.allow()
    await until(s, ("sending",))
    seen = await until(s, ("returning", "confirmed", "idle"), tick=60)
    assert set(seen[:-1]) == {"waiting_readback"} and e.restores == 1 and e.held == -1
    await until(s, ("readback_timeout",))
    for _ in range(5):
        assert await s.scan(tick=600) in ("readback_timeout", "idle")
    assert e.writes == [58] and e.restores == 1               # no hammering


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_restore_that_gets_lost_is_sent_again(hass, unit):
    s, e = unit, unit.esp
    await s.allow()
    await until(s, ("holding",))
    lost = []

    async def nothing(msg):
        lost.append(msg)
    hass.services.async_register("button", "press", nothing)
    s.want = False
    await until(s, ("returning",))
    assert lost and e.held == 58
    hass.services.async_register("button", "press", e.press)
    await until(s, ("returning",), tick=60)
    await until(s, ("confirmed", "idle"))
    assert e.restores == 1 and e.held == -1


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_target_released_by_someone_else_leaves_nothing_to_do(hass, unit):
    s, e = unit, unit.esp
    await s.allow()
    await until(s, ("holding",))
    await e.press(NS(data={"entity_id": e.button}))           # "Release a held target after", or the user
    assert await s.scan() == "idle"
    assert "already_applied" in [await s.scan(tick=1) for _ in range(3)]
    print([await s.scan(tick=60) for _ in range(3)])
    assert e.writes == [58] and e.restores == 1


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_no_supervision_for_half_an_hour_gives_the_curve_back(hass, unit, freezer):
    s, e = unit, unit.esp
    await s.allow()
    await until(s, ("holding",))
    assert not await check.rescue(s.runtime, "missing_source", HOT)
    freezer.tick(check.LOST_S + 5)
    assert await check.rescue(s.runtime, "missing_source", HOT)
    assert e.restores == 1 and e.held == -1
    freezer.tick(check.LOST_S + 5)
    assert not await check.rescue(s.runtime, "missing_source", HOT)            # nothing of DCM is left


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_what_keeps_a_new_target_back(hass, unit):
    s, e = unit, unit.esp
    await s.allow()
    e.held, e.kept = 55, CURVE                                # the user holds a target already
    assert await s.scan() in ("idle", "protected") and not e.writes
    e.held, e.kept = -1, (58, 60)                             # Prod 1: the curve was changed after the first write
    assert await s.scan() == "tank_curve_changed"
    e.ram, e.kept = False, (-1, -1)
    assert await s.scan() == "ram_target_unverified"
    e.ram, s.hygiene = True, "due"
    assert await s.scan() not in ("sending", "holding")
    assert not e.writes and not e.restores


async def test_the_reading_and_its_limits(hass, unit):
    s, e = unit, unit.esp

    def seen(**attrs):
        state = hass.states.get(e.number)
        hass.states.async_set(e.number, state.state, {**state.attributes, **attrs})
        return tc.observe(hass, e.number, e.sensor, time.time())[0][0]
    e.report()
    assert tc.reading(hass, e.number) == [e.sensor] and tc.reading(hass, e.sensor) == tc.reading(hass, "number.none") == []
    assert seen() == tc.OWN and seen(restoring=True) == tc.UNSURE and tc.reason(hass.states.get(e.number)) == "waiting_readback"
    # Leaving the working-memory mode saves the held target in the unit: that is not the user's curve.
    assert seen(restoring=False, ram_only=False, curve_orig_hi=51) == tc.UNSURE
    assert seen(curve_orig_hi=-1) == tc.OWN
    # The reheat setpoint of the thermostat (53) is lower than the unit's own curve (58 to 60).
    hass.states.async_set(e.sensor, "58.8", {"unit_of_measurement": "°C"})
    state = hass.states.get(e.number)
    hass.states.async_set(e.number, "58", state.attributes)
    assert seen() == tc.OWN and seen(curve_low=50) == tc.OWN
    hass.states.async_set(e.sensor, "46", {"unit_of_measurement": "°C"})
    assert seen() == tc.UNSURE
    # The firmware's -1 sentinel means an unknown curve point, not a wide curve.
    assert seen(curve_low=-1) == tc.UNSURE
    state = hass.states.get(e.number)
    hass.states.async_set(e.number, "-1", {**state.attributes, "curve_low": 60})
    assert seen() == tc.UNSURE
    # A malformed point cannot prove a curve, but the original effective
    # setpoint equality still provides its independent readback.
    hass.states.async_set(e.number, "not-a-number", state.attributes)
    assert seen() == tc.UNSURE
    hass.states.async_set(e.sensor, "53", {"unit_of_measurement": "°C"})
    assert seen() == tc.OWN
    e.report()
    assert seen(held=60, ceiling=53) == 60 and tc.reason(hass.states.get(e.number)) == ""
    assert tc.ceiling_c(hass.states.get(e.number)) == 53 and tc.hygiene(NS(), hass.states.get(e.number), 0)
    assert tc.reason(None) == "ram_target_unverified"
    hass.states.async_set(e.number, "x", {**hass.states.get(e.number).attributes, "held": -1, "ram_only": True, "curve_orig_hi": 51})
    assert tc.reason(hass.states.get(e.number)) == "ram_target_unverified"
    hass.states.async_set(e.number, "unavailable")
    with pytest.raises(Blocked, match="target_offline"):
        tc.observe(hass, e.number, e.sensor, time.time())
    with pytest.raises(Blocked, match="restore_unavailable"):
        tc.restore_call(hass, e.number)


async def test_a_connection_can_be_reviewed_with_the_units_own_setpoint(hass, unit):
    row = er.async_get(hass).async_get(unit.esp.number)
    assert np._candidates(hass, row, V2, "hot_water_target") == [unit.esp.sensor]


async def test_learned_and_solver_windows_start_from_what_the_unit_aims_for(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import native_routes as nr
    from custom_components.daikin_cycle_ml.engine.native_heat_plan import Frame
    from custom_components.daikin_cycle_ml.native_actions import Conditions, plan
    from tests.test_1508_routing import item, site

    s, now = site(hass), time.time()
    number = NS(domain="number", attributes=dict(min=45, max=60, step=1, held=-1, effective=53, ceiling=56, curve_low=60,
                                                 curve_orig_hi=-1, curve_orig_lo=-1, restoring=False))
    frame = Frame(s.entry.entry_id, "main", 1, 1, now, 21, 4, True, 45, False, False, False, True)
    state = Conditions(frame, V2, "target", ("number.esp",), (tc.OWN,), reserve_clear=True, disinfection_clear=True, tank_own_c=53.)
    copy = item(s, HOT, strategy="extra", learned_water=True, peak_limit_kw=0, min_write_budget=10, boost_k=5)

    def learned(target_c):
        water = dict(tank_c=35, learned_window=dict(start_ts=now, end_ts=now + 500, as_of=now, reheat_ts=now, target_c=target_c))
        return nr._learned_window(copy, state, number, now, 90, dict(comfort_plan=water, hp_max_tank_c=59, hp_max_proven_tank_c=59), True)
    found = learned(56)
    assert (found.slot.current, found.slot.maximum) == (53, 56) and learned(57).slot is None      # above what the heat pump reaches
    change, = plan(copy, found, now)
    assert change.service(False) == ("number.set_value", {"entity_id": "number.esp", "value": 56})
    assert change.service(True) == ("native.restore_curve", {"entity_id": "number.esp"})

    monkeypatch.setattr(nr.emhass_loop, "tank_window", lambda *_: NS(start=now, end=now + 900, limit=58, key="tank:solver"))
    solver = item(s, HOT, strategy="extra", peak_limit_kw=0, min_write_budget=10, boost_k=5)
    water = dict(tank_c=40, status="enough", tank_sample_ts=now)
    coordinator = NS(dhw_usage={"comfort_plan": water}, dhw_schedule={}, dhw_tank=None)
    slot = nr.window(solver, state, {}, number, now, 100, coordinator, "revision").slot
    assert (slot.current, slot.maximum) == (53, 56)
    usage = dict(comfort_plan=water, profile={"ready": True})
    monkeypatch.setattr(nr.dhw_advice, "boost_ceiling", lambda *_: 55)
    auto = {"dhw_boost": {"want": True, "boost": dict(start_ts=now, end_ts=now + 900)}}
    slot = nr.window(solver, state, auto, number, now, 100, NS(dhw_usage=usage, dhw_schedule={}, dhw_tank=None), None).slot
    assert (slot.current, slot.maximum) == (53, 55)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_manual_queue_uses_real_native_runtime_and_ram_restore(hass, unit, monkeypatch, hass_admin_user):
    from custom_components.daikin_cycle_ml.const import DOMAIN
    from custom_components.daikin_cycle_ml.control import discover_instances
    from homeassistant.core import Context

    s, e = unit, unit.esp
    s.want = False
    s.manual_queue = True
    usage = s.coordinator.dhw_tank
    monkeypatch.setattr(usage, "_tank_measurement", lambda: (s.tank, time.time()))
    monkeypatch.setattr(usage, "setpoint", lambda: (56, "espaltherma"))
    monkeypatch.setattr(usage, "fresh_setpoint", lambda _now: (56, "espaltherma"), raising=False)
    monkeypatch.setattr(usage, "schedule_current", lambda: True)
    start = time.time() + 30
    deadline = start + 7200
    monkeypatch.setattr(usage, "extra_boost_preview", lambda now, **_: dict(state="preview", reason="cop",
                     start_ts=max(now,start), ready_by_ts=deadline, target_c=55))
    await s.allow()
    await s.scan()
    assert not discover_instances(hass) and s.runtime.native_water_candidate
    response = await hass.services.async_call(DOMAIN, "request_dhw_boost",
                     {"entry_id": s.entry.entry_id,"mode":"queue"}, blocking=True, return_response=True,
                     context=Context(user_id=hass_admin_user.id))
    assert response["state"] == "scheduled" and not e.writes and not e.restores
    for _ in range(10):
        await s.scan(tick=10)
        await usage.one_off.async_tick(time.time())
        if e.writes:
            break
    assert e.writes == [55], (s.runtime.status, usage.one_off.row)
    await until(s, ("confirmed", "holding"))
    assert usage.one_off.row.get("native_applied") is True
    cancelled = await hass.services.async_call(DOMAIN, "cancel_dhw_boost",
                     {"entry_id": s.entry.entry_id,"request_id":response["request_id"]}, blocking=True,
                     return_response=True, context=Context(user_id=hass_admin_user.id))
    # A coordinator refresh can withdraw the request and verify its return
    # before the cancellation service runs. Both orders must leave no effect.
    assert cancelled["state"] == "return_pending" or (cancelled["state"] == "cancelled" and e.restores == 1)
    await until(s, ("confirmed", "idle"))
    await usage.one_off.async_tick(time.time())
    assert e.restores == 1 and e.held == -1 and e.curve == CURVE and e.writes == [55]
    assert usage.one_off.row["state"] == "cancelled"


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_external_held_target_disagrees_during_readback_and_cannot_be_restored(hass, unit):
    s, e = unit, unit.esp
    await s.allow()
    await until(s, ("holding",))
    # A user starts another target while the unit still follows its old aim.
    # The independent sensor therefore reports UNSURE, not a confirmed number.
    e.held, e.follows = 56, False
    s.want = False
    assert await s.scan() == "manual_takeover"
    assert e.held == 56 and e.restores == 0
    assert await s.scan() == "recovery_required"


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_live_native_route_can_read_without_a_queue_object(hass, unit, monkeypatch):
    s, e = unit, unit.esp
    s.want = False
    await s.allow()
    await s.scan()
    port = s.runtime.live.adapters[HOT]
    with monkeypatch.context() as patch:
        patch.setattr(s.coordinator.dhw_tank, "one_off", None)
        assert port.read().conditions.slot is None
    assert not e.writes and not e.restores


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_hygiene_window_blocks_an_otherwise_admitted_target(hass, unit):
    s, e = unit, unit.esp
    await s.allow()
    # Actual native target route; only disinfection proof changes. The test
    # service is a local stub, and no global Act gate is disabled.
    wall = dt_util.as_local(dt_util.utc_from_timestamp(time.time()))
    s.hygiene_override = {"status": "ok", "scheduled": None}
    assert await s.scan() not in ("sending", "holding", "confirmed")
    assert not e.writes
    s.hygiene_override = {"status": "ok", "scheduled": {
        "enabled": 1, "interval": wall.isoweekday(), "start_hour": wall.hour, "duration_min": 40}}
    assert await s.scan() not in ("sending", "holding", "confirmed")
    assert not e.writes
    s.hygiene_override["scheduled"]["interval"] = (wall.isoweekday() % 7) + 1
    await until(s, ("sending",))
    assert e.writes == [58]
    s.want = False
    await until(s, ("returning", "confirmed", "idle"))
