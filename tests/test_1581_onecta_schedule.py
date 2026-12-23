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

    def __init__(self, hass, tank, select, button):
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

    async def get(self, _):
        return {self.entities[0]: {"schedules": copy.deepcopy(self.local)}}

    async def set(self, msg):
        self.writes.append(msg.data["schedules"])
        self.local.update(copy.deepcopy(msg.data["schedules"]))
        self.written = time.time()
        if self.accepts:
            self.cloud.update(copy.deepcopy(msg.data["schedules"]))
        self.report()

    async def press(self, msg):
        assert msg.data["entity_id"] in (self.button, [self.button])
        if time.time() - self.written < 30 or not self.online:
            self.refused += 1
            raise HomeAssistantError("manual_refresh_deferred")
        self.presses += 1
        self.local = copy.deepcopy(self.cloud)
        self.report()

    def monday(self):
        return sorted(self.cloud["heating"][SID]["actions"]["monday"])


@pytest.fixture
async def unit(hass, tmp_path, monkeypatch, freezer, hass_admin_user, request):
    mode = getattr(request, "param", "act")
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, *_ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True)
    coordinator, user, registry = entry.runtime_data, hass_admin_user.id, er.async_get(hass)
    account = _device(hass, "daikin_onecta", "cloud")
    tank = _role(hass, account, "water_heater", "gw_tank", None, state="heat_pump")
    select = _role(hass, account, "select", "gw_tank_schedule", None, state="User defined")
    button = _role(hass, account, "button", "account_refresh", None, state="unknown")
    onecta = Onecta(hass, tank, select, button)
    hass.config_entries.async_update_entry(entry, data={k: v for k, v in entry.data.items() if k != 'p1p2_map'})
    sources = coordinator.data.source_entity_ids
    today = dt_util.start_of_local_day().timestamp()
    freezer.move_to(dt_util.utc_from_timestamp(today + 12 * 3600 + 1800))
    boost = {**_boost(today, 13), "reheat_ts": today + 11 * 3600}
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_usage.best.plan", lambda *_, **k: {
        "boost": boost if s.plan else None, "reason": None, "next_reheat": None, "compare": None})
    coordinator.observation_history = {"water_days": [str(d) for d in range(14)], "hours": []}
    coordinator.backtest = {"history_days": 30, "blueprints": {HOT: {"days": 30}}}
    coordinator.dhw_tank._onecta_entity = lambda: tank
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_usage.dsch.cop_model", lambda *_: {"a": 3.7, "b": .01})
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_usage.dsch.legionella",
                        lambda *_: {"status": s.hygiene, "scheduled": None, "last_hot_ts": time.time() - 86400})
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_enrollment.verdict", lambda *_, **k: dict(
        allowed=True, reasons=[], advise_days=14, need_days=7, gated=True))
    cycle = hass.states.get(registry.async_get_entity_id("sensor", "daikin_cycle_ml",
                                                         f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
    auto = dict(cycle.attributes["automation"], room_c=20, outdoor_c=8, running=True, run_min=90, defrost=False,
                curve_learning=False, safe_to_adjust=True)
    s = NS(entry=entry, runtime=runtime, onecta=onecta, tank=tank, select=select, today=today, plan=True,
           hygiene="ok", boost=boost, coordinator=coordinator)

    async def scan(tick=2, poll=True):
        freezer.tick(tick)
        coordinator.day_plan = {"now": time.time()}
        coordinator.dhw_usage = {"comfort_plan": dict(status="enough", tank_c=50, tank_sample_ts=time.time())}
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

    s.scan, s.command, s.allow = scan, command, allow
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
    await until(s, ("manual_takeover",))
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


@pytest.mark.parametrize("left,calls", [("143", 100), ("60", 40), ("5", 0), ("unavailable", 100), (None, 100)])
async def test_the_daily_limit_keeps_calls_for_onecta(hass, left, calls):
    hass.data[ns.KEY] = {"water_heater.x": ns.Cloud(None, quota="sensor.quota")}
    if left:
        hass.states.async_set("sensor.quota", left)
    assert ns.reserve(hass, "water_heater.x") == calls


async def test_no_tank_or_a_damaged_journal_changes_nothing(hass, monkeypatch):
    runtime = NS(hass=hass, journal=None, tracker=NS(coordinator=NS(dhw_tank=None)))
    await ns.prepare(runtime, "")
    assert ns.KEY not in hass.data
    runtime.tracker.coordinator.dhw_tank = NS(schedule_raw=RAW)

    def damaged(*_):
        raise Blocked("journal_changed")
    monkeypatch.setattr(ns, "_journal", damaged)
    await ns.prepare(runtime, "")
    cloud = hass.data[ns.KEY]["water_heater.water_heater"]
    assert not cloud.held and not cloud.sent
    hass.data[ns.KEY]["water_heater.other"] = other = ns.Cloud(NS())
    runtime.dirty = False
    ns.after(runtime, "cloud_check")
    assert cloud.wanted and not other.wanted and runtime.dirty
    ns.after(runtime, "idle")
    assert not cloud.wanted


def test_a_later_block_of_the_learned_plan_also_counts(hass):
    hass.data[ns.KEY] = {"water_heater.x": ns.Cloud(None)}
    now = time.time()
    coordinator = NS(dhw_schedule={"legionella": {"status": "ok", "scheduled": None}},
                     dhw_usage={"comfort_plan": {"learned_window": {"later_block": {"reheat_ts": now + 900}}}})
    assert ns.hygiene(hass, "water_heater.x", coordinator, now)
    assert not ns.hygiene(hass, "water_heater.x", NS(), now)
