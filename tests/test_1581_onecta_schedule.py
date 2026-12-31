"""Smart hot water moves the real Onecta schedule and Onecta itself confirms it (#1581).

The schedule is the answer of Prod 1. The fake cloud behaves like Onecta 6.2.4 on
that installation: a change shows at once in the local copy, "Refresh" is refused
for 30 s after it, and only a refresh shows what Daikin really has.
"""
from __future__ import annotations

import copy
import time
from types import SimpleNamespace as NS

import pytest
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.daikin_cycle_ml import native_schedule as ns
from custom_components.daikin_cycle_ml.native_profiles import HOT
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests import loop_clock
from tests.test_1086_live_provider import blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_beta2_dhw_move import RAW, SID, _boost

ORIGINAL = next(iter(RAW.values()))["schedules"]


class Onecta:
    """The integration with its local copy, and the Daikin cloud behind it."""

    def __init__(self, hass, tank, select, button, quota):
        self.quota, self.calls = quota, 139
        self.hass, self.entities = hass, (tank, select)
        self.local, self.cloud = copy.deepcopy(ORIGINAL), copy.deepcopy(ORIGINAL)
        self.written, self.presses, self.refused = 0.0, 0, 0
        self.accepts, self.online, self.writes = True, True, []
        hass.services.async_register("daikin_onecta", "get_schedule_data", self.get,
                                     supports_response=SupportsResponse.ONLY)
        hass.services.async_register("daikin_onecta", "set_schedule_data", self.set)
        hass.services.async_register("button", "press", self.press)
        self.button = button
        self.report()

    def report(self):
        self.hass.states.async_set(self.entities[0], "heat_pump", {"temperature": 53, "supported_features": 10,
                                   "operation_list": ["off", "heat_pump", "performance"]}, force_update=True)
        self.hass.states.async_set(self.entities[1], "User defined", force_update=True)

        self.hass.states.async_set(self.quota, str(self.calls), force_update=True)

    async def get(self, _):
        return {self.entities[0]: {"schedules": copy.deepcopy(self.local)}}

    async def set(self, msg):
        self.writes.append(msg.data["schedules"])
        self.local.update(copy.deepcopy(msg.data["schedules"]))
        self.written, self.calls = time.time(), self.calls - 1
        if self.accepts:
            self.cloud.update(copy.deepcopy(msg.data["schedules"]))
        self.report()

    async def press(self, msg):
        assert msg.data["entity_id"] in (self.button, [self.button])
        if time.time() - self.written < 30 or not self.online:
            self.refused += 1
            raise HomeAssistantError("manual_refresh_deferred")
        self.presses, self.calls = self.presses + 1, self.calls - 1
        self.local = copy.deepcopy(self.cloud)
        self.report()

    def monday(self):
        return sorted(self.cloud["heating"][SID]["actions"]["monday"])


@pytest.fixture
async def unit(hass, tmp_path, monkeypatch, freezer, hass_admin_user, request):
    # This fixture is imported by other modules; explicitly supply the
    # simulated installer fields there as well as in this module.
    from tests.test_1614_tank_target import simulated_installer_fields
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_target.hygiene_fields", simulated_installer_fields)
    mode = getattr(request, "param", "act")
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, *_ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True)
    coordinator, user, registry = entry.runtime_data, hass_admin_user.id, er.async_get(hass)
    account = _device(hass, "daikin_onecta", "cloud")
    tank = _role(hass, account, "water_heater", "gw_tank", None, state="heat_pump")
    select = _role(hass, account, "select", "gw_tank_schedule", None, state="User defined")
    button = _role(hass, account, "button", "account_refresh", None, state="unknown")
    quota = _role(hass, account, "sensor", "account_limit_day", "ratelimitremainingday", state="139")
    onecta = Onecta(hass, tank, select, button, quota)
    hass.config_entries.async_update_entry(entry, data={k: v for k, v in entry.data.items() if k != 'p1p2_map'})
    sources = coordinator.data.source_entity_ids
    today = dt_util.start_of_local_day().timestamp()
    empty = mode == "empty"
    if empty:
        mode = "act"
    freezer.move_to(dt_util.utc_from_timestamp(today + (7 if empty else 12) * 3600 + 1800))
    boost = {**_boost(today, 13), "reheat_ts": today + 11 * 3600}
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_usage.best.plan", lambda *_, **k: {
        "boost": boost if s.plan else None, "reason": None, "next_reheat": None, "compare": None})
    coordinator.observation_history = {"water_days": [str(d) for d in range(14)], "hours": []}
    coordinator.backtest = {"history_days": 30, "blueprints": {HOT: {"days": 30}}}
    coordinator.dhw_tank._onecta_entity = lambda: tank
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_usage.dsch.cop_model", lambda *_: {"a": 3.7, "b": .01})
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_usage.dsch.legionella",
                        lambda *_: {"status": s.hygiene, "scheduled": {"enabled": 1, "interval": 7, "start_hour": 3, "duration_min": 30}, "last_hot_ts": time.time() - 86400 if s.hygiene == "ok" else None})
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_enrollment.verdict", lambda *_, **k: dict(
        allowed=True, reasons=[], advise_days=14, need_days=7, gated=True))
    cycle = hass.states.get(registry.async_get_entity_id("sensor", "daikin_cycle_ml",
                                                         f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
    auto = dict(cycle.attributes["automation"], room_c=20, outdoor_c=8, running=True, run_min=90, defrost=False,
                curve_learning=False, safe_to_adjust=True)
    s = NS(entry=entry, runtime=runtime, onecta=onecta, tank=tank, select=select, today=today, plan=True,
           hygiene="ok", boost=boost, coordinator=coordinator, day={}, empty_tank=empty)

    async def scan(tick=2, poll=True):
        freezer.tick(tick)
        coordinator.day_plan = {"now": time.time(), **s.day}
        coordinator.dhw_usage = {"comfort_plan": dict(status="enough", tank_c=50, tank_sample_ts=time.time())}
        if getattr(s, "empty_tank", False):
            now = time.time()
            sched = coordinator.dhw_schedule
            usual = today + 11 * 3600
            sched["move_plan"] = {"reason": "no_gain", "next_reheat": {"ts": usual},
                                  "compare": {"weekday": "monday", "ts": sched["ts"], "usual_ts": usual,
                                              "starts": [{"ts": today + 9 * 3600, "why": None}]}}
            coordinator.dhw_usage = {"extra_boost": {"state": "idle"}, "comfort_plan": {
                "status": "low", "reason": "reserve_low", "next": {"reason": "reserve"}, "heating": False,
                "reserve_kwh": 0.0, "tank_c": 14, "tank_sample_ts": now, "as_of": now,
                "tank_layout_r8t_upper": True, "second_probe_display": {"temp_c": 18, "reported_ts": now},
                "scheduled_reheat": {"as_of": sched["ts"], "start_ts": usual}}}
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        if poll:
            onecta.report()
        for _ in range(5):
            coordinator.data.source_entity_ids = sources
            hass.states.async_set(cycle.entity_id, cycle.state,
                                  dict(cycle.attributes, controls={}, automation=dict(auto)))
            runtime.schedule()
            await hass.async_block_till_done(wait_background_tasks=True)
            outcome = runtime.status["functions"][HOT]
            if outcome not in ("cycle_changed", "installation_changed", "binding_changed"):
                break
        return outcome

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)

    async def allow():
        view = await command("read_profiles")
        row = view["profiles"][HOT]
        await command("authorize_function", feature=HOT, scope=row["scope"], revision=view["revision"],
                      ticket=row["function"]["ticket"])

    s.scan, s.command, s.allow, s.auto = scan, command, allow, auto
    s.sent = lambda: len(onecta.writes)
    await coordinator.dhw_tank.async_judge_schedule()
    wanted = edit(await command("read_profiles"), HOT)
    wanted["values"].update(strategy="move")
    await command("save_profile", **dict(wanted, mode=mode))
    from custom_components.daikin_cycle_ml import native_pairing as np

    await scan()
    pick = dict(backend="onecta", operation="hot_water_schedule", target=tank, feedback=select)
    offered = await np.administer(hass, entry, user, {"action": "review", **pick})
    await np.administer(hass, entry, user, {"action": "confirm", **pick, "same_physical_pump": True,
                                            "review_token": offered["review_token"]})
    assert await scan() == "awaiting_consent", runtime.function_reviews
    yield s
    await hass.config_entries.async_unload(entry.entry_id)


async def until(s, wanted, *, tick=20, limit=40):
    seen, before = [], s.sent()
    for _ in range(limit):
        seen.append(await s.scan(tick=tick))
        # A second scan may follow a command at once, so count the commands instead of trusting the last status.
        if seen[-1] in wanted or (s.sent() > before and {"sending", "returning"} & set(wanted)):
            return seen
    raise AssertionError(sorted(set(seen), key=seen.index), seen)


def jump(freezer, s, hour):
    freezer.move_to(dt_util.utc_from_timestamp(s.today + hour * 3600))


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_moves_confirms_and_puts_the_schedule_back(hass, unit, freezer):
    s, o = unit, unit.onecta
    assert not o.writes and not o.presses                     # looking at it costs no call
    await s.allow()
    await until(s, ("sending",))
    assert o.presses == 1 and len(o.writes) == 1              # it was fetched just before the change
    assert o.monday() == ["00:00:00", "13:00:00", "17:00:00"]
    assert await s.scan() == "waiting_readback" and o.presses == 1
    assert s.runtime.status["function_feedback"][HOT]["by"] == "onecta"
    await until(s, ("holding", "confirmed"))
    assert o.presses == 2 and not o.refused
    for _ in range(5):
        assert await s.scan(tick=300) == "holding"
    assert o.presses == 2                                     # holding costs no call either
    jump(freezer, s, 17.01)
    s.plan = False
    await until(s, ("returning",))
    assert o.cloud == ORIGINAL and len(o.writes) == 2 and o.presses == 3
    await until(s, ("confirmed", "idle"))
    assert o.presses == 4 and o.cloud == ORIGINAL
    assert await s.scan() in ("idle", "too_late")
    assert not ns._journal(s.runtime.journal, "native.runtime.functions.1." + HOT)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_the_local_copy_is_no_proof(hass, unit):
    """Onecta shows the new schedule at once. Daikin did not take it."""
    s, o = unit, unit.onecta
    o.accepts = False
    await s.allow()
    await until(s, ("sending",))
    assert sorted(o.local["heating"][SID]["actions"]["monday"]) == ["00:00:00", "13:00:00", "17:00:00"]
    seen = await until(s, ("readback_timeout", "idle"), tick=60)
    assert set(seen[:-1]) == {"waiting_readback"} and len(o.writes) == 1 and o.cloud == ORIGINAL
    await s.scan()
    assert await s.scan() == "readback_timeout" and await s.scan(tick=600) == "readback_timeout"
    assert len(o.writes) == 1                                 # nothing moved: nothing to put back, no hammering
    o.accepts, s.boost["start_ts"] = True, s.today + 15 * 3600
    await s.scan(tick=3100)
    await s.coordinator.dhw_tank.async_judge_schedule()       # the tank reads its schedule again within 15 min
    await until(s, ("holding",))
    assert len(o.writes) == 2 and "15:00:00" in o.monday()


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_change_in_the_app_is_never_overwritten(hass, unit, freezer):
    s, o = unit, unit.onecta
    await s.allow()
    await until(s, ("holding",))
    mine = o.cloud["heating"][SID]["actions"]["monday"]
    mine["18:00:00"] = mine.pop("17:00:00")
    jump(freezer, s, 17.01)
    s.plan = False
    # DCM says manual_takeover once and recovery_required from the next scan on, which may follow at once.
    await until(s, ("manual_takeover", "recovery_required"))
    for _ in range(3):
        assert await s.scan(tick=20) == "recovery_required"
    assert len(o.writes) == 1 and "18:00:00" in o.cloud["heating"][SID]["actions"]["monday"]


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_daikin_is_down_when_the_schedule_must_come_back(hass, unit, freezer):
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications as notes

    s, o = unit, unit.onecta
    await s.allow()
    await until(s, ("holding",))
    o.online = False
    jump(freezer, s, 17.01)
    s.plan = False
    for _ in range(4):
        assert await s.scan(tick=20) == "cloud_check"
    refused, note = o.refused, f"dcm_native_{s.entry.entry_id}_schedule_moved"
    assert 0 < refused <= 3 and len(o.writes) == 1 and note not in notes(hass)
    jump(freezer, s, 19.1)
    assert await s.scan() == "cloud_check" and note in notes(hass)
    o.online = True
    await until(s, ("confirmed", "idle"), tick=60)
    assert o.cloud == ORIGINAL
    await s.scan()
    assert note not in notes(hass)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("unit", ["ask"], indirect=True)
async def test_ask_fetches_only_after_the_answer(hass, unit):
    s, o = unit, unit.onecta
    await s.allow()
    assert await s.scan() == "ask_pending" and not o.presses
    offer = await s.command("function_status", feature=HOT)
    assert offer["service"] == "daikin_onecta.set_schedule_data"
    await s.command("function_approve", feature=HOT, ticket=offer["ticket"])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert o.presses == 1
    if not o.writes:        # a sensor update in between asks once more
        await s.scan()
        offer = await s.command("function_status", feature=HOT)
        await s.command("function_approve", feature=HOT, ticket=offer["ticket"])
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(o.writes) == 1 and o.presses == 1


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_disinfection_blocks_a_move_but_not_the_return(hass, unit, freezer):
    s, o = unit, unit.onecta
    s.hygiene = "overdue"
    await s.coordinator.dhw_tank.async_judge_schedule()
    assert await s.scan() not in ("awaiting_consent", "sending", "idle") and not o.presses
    s.hygiene = "ok"
    await s.coordinator.dhw_tank.async_judge_schedule()
    assert await s.scan() == "awaiting_consent"
    await s.allow()
    await until(s, ("holding",))
    s.hygiene, s.plan = "overdue", False
    jump(freezer, s, 17.01)
    await until(s, ("confirmed", "idle"))
    assert o.cloud == ORIGINAL


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_the_move_waits_for_the_last_forecast(hass, unit, monkeypatch):
    """Sun and price still change: the schedule is moved shortly before the run, not a day ahead."""
    s = unit
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_routes.MOVE_AHEAD_S", 60)
    await s.allow()
    s.boost["reheat_ts"] = s.boost["start_ts"] + 3600
    assert {await s.scan() for _ in range(3)} == {"idle"} and not s.onecta.writes
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_routes.MOVE_AHEAD_S", 3 * 3600)
    s.boost["reheat_ts"] = s.today + 11 * 3600
    await until(s, ("holding",))
    assert len(s.onecta.writes) == 1


async def test_without_a_refresh_button_there_is_no_proof(hass, unit):
    s, registry = unit, er.async_get(hass)
    row = registry.async_get(s.tank)
    assert ns.readback(hass, row) == [s.select]
    assert ns.readback(hass, None) == ns.readback(hass, registry.async_get(s.select)) == []
    cloud = ns._cloud(hass, s.tank)
    before = s.onecta.presses
    registry.async_update_entity(s.onecta.button, disabled_by=er.RegistryEntryDisabler.USER)
    assert ns.readback(hass, row) == []
    await ns._fetch(hass, cloud, s.tank)
    assert not cloud.proven and s.onecta.presses == before and cloud.next_try > time.time()


async def test_reading_needs_a_live_onecta(hass, unit, freezer):
    s, now = unit, time.time()
    (value,), seen = ns.observe(hass, s.tank, s.select, now)
    assert value == ORIGINAL and seen == now
    with pytest.raises(Blocked, match="schedule_unavailable"):
        ns.observe(hass, "water_heater.other", s.select, now)
    with pytest.raises(Blocked, match="target_offline"):      # no poll for more than an hour
        ns.observe(hass, s.tank, s.select, now + 5000)
    hass.states.async_set(s.select, "unavailable")
    with pytest.raises(Blocked, match="untrusted_feedback"):
        ns.observe(hass, s.tank, s.select, now)


@pytest.mark.parametrize("left,spend,held", [
    ("143", 100, 100), ("60", 34, 60), ("29", 3, 29), ("28", 2, 28), ("27", 1, 27), ("5", 0, 5), ("0", 0, 0),
    ("unavailable", 0, 100), ("many", 0, 100), ("inf", 0, 100)])
async def test_a_move_reserves_the_whole_way_back(hass, unit, left, spend, held):
    s, now, cloud = unit, time.time(), ns._cloud(hass, unit.tank)
    hass.states.async_set(s.onecta.quota, left)
    assert ns.reserve(hass, s.tank, now) == spend
    cloud.held = True                                         # putting it back comes before Onecta's own calls
    assert ns.reserve(hass, s.tank, now) == held


async def test_calls_the_sensor_has_not_seen_yet_and_other_tanks_count(hass, unit, freezer):
    s, cloud = unit, ns._cloud(hass, unit.tank)
    hass.states.async_set(s.onecta.quota, "60")
    freezer.tick(5)
    await ns._fetch(hass, cloud, s.tank)
    s.onecta.online = False
    await ns._fetch(hass, cloud, s.tank)
    hass.states.async_set(s.onecta.quota, "60")               # the same number, reported now: Daikin counted them
    assert ns.reserve(hass, s.tank, time.time()) == 34
    freezer.tick(5)
    await ns._fetch(hass, cloud, s.tank)
    assert ns.reserve(hass, s.tank, time.time()) == 33
    row = er.async_get(hass).async_get(s.tank)
    second = er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "gw2_tank",
        config_entry=hass.config_entries.async_get_entry(row.config_entry_id)).entity_id
    hass.data[ns.KEY][second] = ns.Cloud(NS(), held=True)
    assert ns.reserve(hass, s.tank, time.time()) == 33 - ns.WAY_BACK
    freezer.tick(9000)
    assert ns.left(hass, s.tank, time.time()) is None         # too old to count on
    assert ns.left(hass, "water_heater.nowhere", time.time()) is None


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("calls,why", [("22", "write_reserve"), ("unavailable", "quota_unknown")])
async def test_no_move_without_calls_for_the_return(hass, unit, monkeypatch, calls, why):
    s, o = unit, unit.onecta
    o.calls = calls
    assert await s.scan() == why                              # said before you give permission
    o.calls, s.plan = 139, False
    await s.coordinator.dhw_tank.async_judge_schedule()
    assert await s.scan() == "awaiting_consent"
    await s.allow()
    o.calls, s.plan = calls, True                             # and again when it runs out later
    await s.coordinator.dhw_tank.async_judge_schedule()
    monkeypatch.setattr(ns, "_spent", lambda *_: [])
    assert why in [await s.scan(tick=60) for _ in range(4)]
    assert not o.presses and not o.writes


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_the_return_uses_the_calls_onecta_keeps(hass, unit, freezer):
    s, o = unit, unit.onecta
    await s.allow()
    await until(s, ("holding",))
    o.calls, s.plan = 1, False                                # one call cannot fetch and write
    jump(freezer, s, 17.01)
    await s.scan()
    presses = o.presses
    for _ in range(3):
        await s.scan(tick=60)
    assert o.presses == presses and len(o.writes) == 1
    o.calls = 6                                               # below what Onecta normally keeps
    await until(s, ("returning",))
    await until(s, ("confirmed", "idle"))
    assert o.cloud == ORIGINAL


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_an_edit_that_daikin_has_not_seen_is_no_proof(hass, unit, monkeypatch):
    """Someone writes the schedule in Home Assistant between the answer of Daikin and the scan."""
    s, o = unit, unit.onecta
    cloud, judge = ns._cloud(hass, s.tank), s.coordinator.dhw_tank.async_judge_schedule
    other = copy.deepcopy(ORIGINAL)
    acts = other["heating"][SID]["actions"]["monday"]
    acts["18:00:00"] = acts.pop(sorted(acts)[-1])

    async def edit_then_read():
        await hass.services.async_call("daikin_onecta", "set_schedule_data",
                                       {"entity_id": [s.tank], "schedules": other}, blocking=True)
        await judge()
    monkeypatch.setattr(s.coordinator.dhw_tank, "async_judge_schedule", edit_then_read)
    await ns._fetch(hass, cloud, s.tank)
    assert o.presses == 1 and not cloud.proven and not ns.proven(hass, s.tank, time.time())
    monkeypatch.setattr(s.coordinator.dhw_tank, "async_judge_schedule", judge)
    cloud.tries = 0
    o.cloud = copy.deepcopy(ORIGINAL)
    o.written = 0
    await ns._fetch(hass, cloud, s.tank)
    assert ns.proven(hass, s.tank, time.time())
    edits = cloud.edits
    for target, more in (("water_heater.another", 0), (s.tank, 1)):       # another tank says nothing about this one
        hass.bus.async_fire("call_service", {"domain": "daikin_onecta", "service": "set_schedule_data",
                                             "service_data": {"entity_id": target}})
        await hass.async_block_till_done()
        assert cloud.edits == edits + more
    o.local = other                                           # shown at once, never confirmed
    await judge()
    assert not ns.proven(hass, s.tank, time.time())


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_local_edit_while_moved_is_checked_with_daikin_first(hass, unit):
    s, o = unit, unit.onecta
    await s.allow()
    await until(s, ("holding",))
    presses = o.presses
    o.local["heating"][SID]["actions"]["monday"]["18:00:00"] = o.local["heating"][SID]["actions"]["monday"].pop("17:00:00")
    await s.coordinator.dhw_tank.async_judge_schedule()       # Daikin never took this edit
    await until(s, ("holding",), tick=61)
    assert o.presses == presses + 1 and len(o.writes) == 1
    for _ in range(3):
        assert await s.scan(tick=61) == "holding"
    assert o.presses == presses + 1                           # one look is enough


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_long_block_that_runs_into_the_disinfection_does_not_move(hass, unit):
    """11:00-15:00 moves to 13:00-17:00. A run of one hour would clear a disinfection at 18:30, the real block does not."""
    s, move = unit, None
    await s.allow()
    tank, sched = s.coordinator.dhw_tank, s.coordinator.dhw_schedule
    cur = sched["current"]
    move = dict(raw=tank.schedule_raw, read_ts=tank.schedule_ts, mode=cur["mode"], sched_id=cur["id"],
                boost=s.boost, day_start=s.today, held=None)

    def why(hour):
        timer = {"enabled": 1, "start_hour": hour, "duration_min": 60} if hour is not None else None
        return ns.refusal(hass, s.tank, NS(dhw_schedule={"legionella": {"status": "ok", "last_hot_ts": time.time() - 86400, "scheduled": timer}}), move, time.time())
    assert why(17.5) == why(12) == why(None) == "disinfection_unverified" and why(18.5) == why(1) == ""
    assert ns.refusal(hass, s.tank, NS(dhw_schedule={}), move, time.time()) == "disinfection_unverified"
    assert ns.refusal(hass, s.tank, s.coordinator, {**move, "boost": None}, time.time()) == ""
    s.coordinator.dhw_schedule["legionella"]["scheduled"] = {"enabled": 1, "start_hour": 17.5, "duration_min": 60}
    seen = [await s.scan() for _ in range(3)]
    assert "disinfection_unverified" in seen and not s.onecta.writes


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("gone", ["service", "tank", "schedule"])
async def test_a_moved_schedule_is_reported_when_onecta_is_gone(hass, unit, freezer, gone):
    """#1581: the warning comes from the journal, so no Onecta and no schedule is needed for it."""
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications as notes, async_dismiss

    s, o, tank = unit, unit.onecta, unit.coordinator.dhw_tank
    await s.allow()
    await until(s, ("holding",))
    note, report = f"dcm_native_{s.entry.entry_id}_schedule_moved", o.report
    if gone == "service":
        hass.services.async_remove("daikin_onecta", "get_schedule_data")
    elif gone == "tank":
        o.report = lambda: hass.states.async_set(s.tank, "unavailable")
        o.report()
    else:
        tank.schedule_raw = None
        o.report = lambda: setattr(tank, "schedule_raw", None)
    presses = o.presses
    if gone != "schedule":
        await tank.async_judge_schedule()
        assert not tank.schedule_raw
    for key in (ns.KEY, ns.KEY + "_warned"):                  # DCM restarts without any schedule
        hass.data.pop(key, None)
    s.plan = False
    jump(freezer, s, 18)
    await s.scan()
    assert note not in notes(hass)
    jump(freezer, s, 19.1)
    await s.scan()
    assert note in notes(hass) and "Onecta" in notes(hass)[note]["message"]
    async_dismiss(hass, note)
    for _ in range(3):
        await s.scan(tick=60)
    assert note not in notes(hass)                            # said once
    hass.data.pop(ns.KEY + "_warned")
    await s.scan()
    assert note in notes(hass)                                # and once more after a restart
    assert o.presses == presses and len(o.writes) == 1        # nothing is sent blindly
    o.report = report
    hass.services.async_register("daikin_onecta", "get_schedule_data", o.get, supports_response=SupportsResponse.ONLY)
    o.report()
    await tank.async_judge_schedule()
    await until(s, ("returning",), tick=61)
    assert note in notes(hass)                                # until Daikin confirms it
    await until(s, ("confirmed", "idle"))
    await s.scan()
    assert o.cloud == ORIGINAL and note not in notes(hass)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_another_tank_does_not_inherit_the_move(hass, unit, freezer):
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications as notes

    s, o = unit, unit.onecta
    await s.allow()
    await until(s, ("holding",))
    s.coordinator.dhw_tank.schedule_raw = {"water_heater.other": {"schedules": copy.deepcopy(ORIGINAL)}}
    jump(freezer, s, 19.1)
    await ns.prepare(s.runtime)
    other = hass.data[ns.KEY]["water_heater.other"]
    assert not other.held and not other.sent and len(o.writes) == 1
    assert f"dcm_native_{s.entry.entry_id}_schedule_moved" in notes(hass)


async def test_two_tanks_cannot_both_take_the_last_calls(hass, unit):
    s, cloud = unit, ns._cloud(hass, unit.tank)
    row = er.async_get(hass).async_get(s.tank)
    second = er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "gw2_tank",
        config_entry=hass.config_entries.async_get_entry(row.config_entry_id)).entity_id
    hass.data[ns.KEY][second] = ns.Cloud(NS())
    s.onecta.calls = 30
    s.onecta.report()
    now = time.time()
    assert ns.reserve(hass, s.tank, now) == ns.reserve(hass, second, now) == 4
    await ns._fetch(hass, cloud, s.tank)                      # the first one starts: nothing is written yet
    assert ns.reserve(hass, second, time.time()) == 0 and ns.reserve(hass, s.tank, time.time()) >= 2


async def test_no_tank_or_a_damaged_journal_changes_nothing(hass, monkeypatch):
    runtime = NS(hass=hass, journal=None, entry=NS(entry_id="x"), tracker=NS(coordinator=NS(dhw_tank=None)))
    monkeypatch.setattr(ns, "_journal", lambda *_: {})
    await ns.prepare(runtime)
    assert ns.KEY not in hass.data
    runtime.tracker.coordinator.dhw_tank = NS(schedule_raw=RAW)

    def damaged(*_):
        raise Blocked("journal_changed")
    with monkeypatch.context() as patch:
        patch.setattr(ns, "_journal", damaged)
        await ns.prepare(runtime)
    assert ns.KEY not in hass.data
    runtime.live = NS(answers={})
    await ns.prepare(runtime)
    cloud = hass.data[ns.KEY]["water_heater.water_heater"]
    assert not cloud.held and not cloud.sent
    hass.data[ns.KEY]["water_heater.other"] = other = ns.Cloud(NS())
    runtime.dirty = False
    monkeypatch.setattr(ns, "left", lambda *_: 100)
    ns.after(runtime, "cloud_check")
    assert cloud.wanted and not other.wanted and runtime.dirty
    ns.after(runtime, "idle")
    assert not cloud.wanted


def test_a_later_block_of_the_learned_plan_also_counts(hass):
    hass.data[ns.KEY] = {"water_heater.x": ns.Cloud(None)}
    now = time.time()
    coordinator = NS(dhw_schedule={"legionella": {"status": "off", "last_hot_ts": now - 60, "scheduled": {"enabled": 0}}},
                     dhw_usage={"comfort_plan": {"learned_window": {"later_block": {"reheat_ts": now + 900}}}})
    assert ns.hygiene(hass, "water_heater.x", coordinator, now)
    assert not ns.hygiene(hass, "water_heater.x", NS(), now)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_onecta_reports_the_tank_just_after_the_schedule(hass, unit, freezer):
    """Prod 1: the schedule choice at .294 s and the tank at .330 s of the same poll."""
    from custom_components.daikin_cycle_ml import native_pairing as np

    tank = hass.states.get(unit.tank)
    freezer.tick(900)
    hass.states.async_set(unit.select, "User defined", force_update=True)
    freezer.tick(.036)
    hass.states.async_set(unit.tank, tank.state, tank.attributes, force_update=True)
    freezer.tick(540)
    rows = np.review_candidates(hass, unit.entry, "onecta-hot_water_schedule")
    assert [(r["target"], r["feedback"], r["selectable"]) for r in rows] == [(unit.tank, unit.select, True)], rows


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_schedule_locked_by_daikin_is_named(hass, unit):
    """Prod 1 with the indoor unit in installer mode: "settable" turns false for a while."""
    s, o = unit, unit.onecta
    await s.allow()
    for settable, wanted in ((False, "schedule_locked"), (True, "sending")):
        o.local["heating"][SID]["settable"] = o.cloud["heating"][SID]["settable"] = settable
        await s.coordinator.dhw_tank.async_judge_schedule()
        seen = await until(s, (wanted,))
        assert bool(o.writes) is settable, seen

@pytest.fixture(autouse=True)
def current_installer_fields(monkeypatch):
    from tests.test_1614_tank_target import simulated_installer_fields
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_target.hygiene_fields", simulated_installer_fields)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("unit", ["empty"], indirect=True)
async def test_empty_tank_reuses_only_the_authorized_move_and_restores(hass, unit, freezer):
    s, o = unit, unit.onecta
    assert not o.writes
    await s.allow()
    await until(s, ("sending",))
    assert o.monday() == ["00:00:00", "09:00:00", "13:00:00"]
    assert s.sent() == 1 and o.presses == 1
    await until(s, ("holding", "confirmed"))
    assert o.presses == 2
    s.plan = s.empty_tank = False
    jump(freezer, s, 15.01)
    await until(s, ("returning",))
    await until(s, ("confirmed", "idle"))
    assert o.cloud == ORIGINAL and s.sent() == 2 and o.presses == 4
