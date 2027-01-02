"""#1619: a run more or less from the Planner: only what the user saw, and done when Daikin shows it."""
from __future__ import annotations

import copy
import time
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import dhw_week as dw
from custom_components.daikin_cycle_ml import native_schedule as cloud
from custom_components.daikin_cycle_ml import unit_curve
from custom_components.daikin_cycle_ml.dhw_probe_display import companion, companion_entity
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from tests.test_642_dhw_schedule import REAL

TANK, SELECT, BUTTON = "water_heater.water_heater", "select.tank_schedule", "button.onecta_refresh"


@pytest.fixture
def onecta(hass: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Daikin's own schedule, and the local copy of the Onecta integration."""
    monkeypatch.setattr(cloud, "SETTLE_S", 0)
    account = MockConfigEntry(domain="daikin_onecta")
    account.add_to_hass(hass)
    registry = er.async_get(hass)
    for domain, unique, name in (("water_heater", "tank", "water_heater"), ("water_heater", "tank2", "other"), ("select", "tank_schedule", "tank_schedule"),
                                 ("button", "x_refresh", "onecta_refresh"), ("sensor", "x_left", "left")):
        registry.async_get_or_create(domain, "daikin_onecta", unique, suggested_object_id=name, config_entry=account,
                                     translation_key="ratelimitremainingday" if domain == "sensor" else None)
    hass.states.async_set(TANK, "heat_pump")
    hass.states.async_set("water_heater.other", "heat_pump")
    s = NS(hass=hass, daikin=copy.deepcopy(REAL[TANK]["schedules"]), pressed=0, sent=[], deaf=False, offline=False, fails=False, left=100, program="scheduleHeatingMode1", tank=TANK)
    s.local = copy.deepcopy(s.daikin)

    async def read(call: Any) -> Any:
        return {s.tank: {"schedules": copy.deepcopy(s.local)}}

    async def write(call: Any) -> None:
        s.sent.append(call)
        s.local = {**s.local, **copy.deepcopy(call.data["schedules"])}
        if not s.deaf:
            s.daikin = copy.deepcopy(s.local)
        if s.fails:
            raise HomeAssistantError("timeout")

    async def press(call: Any) -> None:
        s.pressed += 1
        if s.offline:
            raise HomeAssistantError("offline")
        s.local = copy.deepcopy(s.daikin)

    hass.services.async_register("daikin_onecta", "get_schedule_data", read, supports_response=SupportsResponse.ONLY)
    hass.services.async_register("daikin_onecta", "set_schedule_data", write)
    hass.services.async_register("button", "press", press)

    coordinator = NS(dhw_usage={}, dhw_schedule=None, options={}, entry=None, control=None)
    usage = DhwUsage(hass, coordinator)

    async def judge() -> None:
        usage.schedule_raw = await usage._read_onecta()
        parsed = dw.dhw_move.entity_schedules(usage.schedule_raw)
        assert parsed
        from custom_components.daikin_cycle_ml.engine import dhw_schedule as ds
        coordinator.dhw_schedule = {"source": "schedule", "reheats": ds.reheats(ds.parse_onecta(usage.schedule_raw)), "legionella": {"status": "ok", "scheduled": {"enabled": 1, "interval": 3, "start_hour": 3, "duration_min": 40}},
                                    "current": {"mode": "heating", "id": s.program, "enabled": True}}

    monkeypatch.setattr(usage, "_onecta_entity", lambda: s.tank)
    monkeypatch.setattr(usage, "async_judge_schedule", judge)
    monkeypatch.setattr(usage, "schedule_current", lambda: True)
    monkeypatch.setattr(usage, "setpoint", lambda: (58.0, "espaltherma"))
    monkeypatch.setattr(usage, "refresh", lambda now: None)
    monkeypatch.setattr(cloud, "left", lambda *_: s.left)
    entry = MockConfigEntry(domain="daikin_cycle_ml")
    entry.add_to_hass(hass)
    entry.runtime_data = NS(dhw_tank=usage)
    connection = MagicMock()
    connection.user.permissions.check_entity.return_value = True
    s.usage, s.week, s.judge, s.connection, s.coordinator = usage, usage.week, judge, connection, coordinator

    async def ask(change: str = "add", weekday: str = "tuesday", at: str = "21:00", **msg: Any) -> Any:
        connection.reset_mock()
        seen = msg.pop("seen", None) or (usage.week.public() or {}).get("seen") or "x"
        await dw.hot_water_week.__wrapped__(hass, connection, {
            "id": 1, "type": dw.COMMAND, "entry_id": entry.entry_id, "entity": TANK, "seen": seen, "change": change,
            "weekdays": [weekday], "time": at, **msg})
        return connection.send_error.call_args.args[1] if connection.send_error.called else connection.send_result.call_args.args[1]

    s.ask = ask
    return s


async def _done(s: Any) -> str:
    for _ in range(200):
        if s.week.request["state"] != "wait":
            break
        import asyncio
        await asyncio.sleep(0)
        await s.hass.async_block_till_done(wait_background_tasks=True)
    return str(s.week.request["state"])


async def test_a_run_is_added_and_daikin_confirms(onecta: Any) -> None:
    await onecta.judge()
    shown = onecta.week.public()
    assert (shown["reason"], shown["entity"], shown["days"][1]["runs"], shown["request"]) == (None, TANK, [39600], None)
    assert "at" in await onecta.ask()
    call, = onecta.sent
    assert call.data["entity_id"] == TANK and call.context is onecta.connection.context.return_value
    assert "21:00:00" in call.data["schedules"]["heating"]["scheduleHeatingMode1"]["actions"]["tuesday"]
    assert await _done(onecta) == "done" and onecta.pressed == 2                      # looked before and after
    shown = onecta.week.public()
    assert shown["days"][1]["runs"] == [39600, 75600] and shown["request"]["state"] == "done"
    assert "at" in await onecta.ask("remove")
    assert await _done(onecta) == "done" and onecta.week.public()["days"][1]["runs"] == [39600]
    assert "at" in await onecta.ask("move", at="11:00", to="12:00")
    assert await _done(onecta) == "done" and onecta.week.public()["days"][1]["runs"] == [43200]
    assert "at" in await onecta.ask("move", at="12:00", to="12:00", level="eco")
    assert await _done(onecta) == "done"
    shown = onecta.week.public()
    assert shown["days"][1]["eco"] == shown["days"][1]["runs"] == [43200] and shown["eco"] is True and shown["eco_c"] is None
    onecta.week.request["at"] -= dw.KEEP_S + 1
    assert onecta.week.public()["request"] is None


async def test_onectas_own_copy_proves_nothing(onecta: Any) -> None:
    """The local copy shows the new schedule at once, also when Daikin never took it."""
    await onecta.judge()
    onecta.deaf = onecta.fails = True
    assert "at" in await onecta.ask()
    assert await onecta.ask() == "busy"
    # #1626: an error, and Daikin still shows the old schedule: it was refused, not "not yet"
    assert await _done(onecta) == "refused" and onecta.pressed == 1 + dw.CHECKS
    onecta.fails = False
    assert "at" in await onecta.ask()
    assert await _done(onecta) == "late"                                               # no error: it can still come
    onecta.offline = True                                                              # nor does silence
    asked = onecta.week.request = {"at": 3.0, "state": "wait"}
    await onecta.week.confirm(asked, "x")
    assert asked["state"] == "late"


async def test_a_newer_request_ends_the_old_check(onecta: Any) -> None:
    await onecta.judge()
    old = {"at": 1.0, "state": "wait"}
    onecta.week.request = {"at": 2.0, "state": "wait"}
    await onecta.week.confirm(old, "x")
    assert old["state"] == "wait" and onecta.pressed == 0


def _second_program(s: Any) -> str:
    """A second program in the same mode, writable, with a run at the same time."""
    mode = s.daikin["heating"]
    mode["scheduleHeatingMode2"] = copy.deepcopy(mode["scheduleHeatingMode1"])
    s.local = copy.deepcopy(s.daikin)
    return "scheduleHeatingMode2"


def _while_fetching(s: Any, **now: Any) -> None:
    """Something changes at Daikin while DCM waits for its answer; no schedule itself changes."""
    async def press(call: Any) -> None:
        s.pressed += 1
        s.local = copy.deepcopy(s.daikin)
        vars(s).update(now)
    s.hass.services.async_register("button", "press", press)


async def test_another_active_program_is_not_what_the_user_saw(onecta: Any) -> None:
    other = _second_program(onecta)
    await onecta.judge()
    _while_fetching(onecta, program=other)
    assert await onecta.ask("remove", at="11:00") == "changed" and onecta.pressed == 1 and onecta.sent == []


async def test_only_the_active_program_changes(onecta: Any) -> None:
    other = _second_program(onecta)
    await onecta.judge()
    before = copy.deepcopy(onecta.daikin["heating"][other])
    assert "at" in await onecta.ask("remove", at="11:00")
    assert await _done(onecta) == "done"
    sent = onecta.sent[0].data["schedules"]["heating"]
    assert sent[other] == before and "11:00:00" not in sent["scheduleHeatingMode1"]["actions"]["tuesday"]


@pytest.mark.parametrize("before", [True, False])
async def test_another_tank_is_never_changed_or_confirmed(onecta: Any, before: bool) -> None:
    """The permission and the press were for the tank the user saw."""
    await onecta.judge()
    if before:
        _while_fetching(onecta, tank="water_heater.other")
        assert await onecta.ask() == "offline" and onecta.sent == []
        return
    assert "at" in await onecta.ask()
    onecta.tank = "water_heater.other"
    assert await _done(onecta) == "late"


async def test_a_rebound_tank_after_the_fetch_is_refused(onecta: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    await onecta.judge()

    async def check() -> bool:
        onecta.tank = "water_heater.other"
        await onecta.judge()
        return True

    monkeypatch.setattr(onecta.week, "check", check)
    assert await onecta.ask() == "changed" and onecta.sent == []


async def test_another_program_before_the_confirmation_is_no_success(onecta: Any) -> None:
    other = _second_program(onecta)
    await onecta.judge()
    assert "at" in await onecta.ask()
    onecta.program = other
    assert await _done(onecta) == "late"


async def test_nothing_is_sent_when_the_schedule_is_not_what_the_user_saw(onecta: Any) -> None:
    await onecta.judge()
    assert await onecta.ask(seen="old") == "changed"
    assert await onecta.ask(entity="water_heater.other") == "changed"
    monday = onecta.daikin["heating"]["scheduleHeatingMode1"]["actions"]
    monday["monday"] = {"00:00:00": {"domesticHotWaterTemperature": "turn_off"}}      # changed in the Onecta app
    assert await onecta.ask() == "changed" and onecta.pressed == 1
    assert "at" in await onecta.ask()
    await _done(onecta)


@pytest.mark.parametrize(("change", "why"), [
    ({"at": "11:30"}, "overlap"), ({"change": "remove", "at": "12:00"}, "overlap"), ({"entry_id": "nope"}, "changed")])
async def test_an_impossible_change(onecta: Any, change: Any, why: str) -> None:
    await onecta.judge()
    assert await onecta.ask(**change) == why and onecta.sent == []


async def test_reasons_not_to_change_it(onecta: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    assert onecta.week.public() is None and await onecta.ask() == "no_schedule" and await onecta.week.check() is False
    await onecta.judge()
    onecta.left = 3
    assert await onecta.ask() == "quota"
    onecta.left, onecta.offline = None, True
    assert await onecta.ask() == "offline"
    row = onecta.hass.data[cloud.KEY][TANK]
    row.claimed, row.wanted = time.time(), True
    assert await onecta.ask() == "smart"                      # Smart hot water is about to move a run
    row.wanted, row.held = False, True
    assert await onecta.ask() == "smart" and onecta.week.public()["reason"] == "smart"
    row.held = False
    monkeypatch.setattr(onecta.usage, "schedule_current", lambda: False)
    assert await onecta.ask() == "off"
    monkeypatch.setattr(onecta.week, "_place", lambda: (_ for _ in ()).throw(ValueError("db")))
    from custom_components.daikin_cycle_ml import dhw_usage
    monkeypatch.setattr(dhw_usage, "DB_ERRORS", (ValueError,))
    assert await onecta.ask(seen="x") == "offline"
    onecta.connection.user.permissions.check_entity.return_value = False
    assert await onecta.ask(seen="x") == "unauthorized" and onecta.sent == []


async def test_what_is_learned_from(onecta: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    week, usage = onecta.week, onecta.usage
    monkeypatch.setattr(unit_curve, "_bridge", AsyncMock(return_value=("x", "sensor.bridge0_")))
    onecta.hass.states.async_set("sensor.bridge0_fieldsettings_6_0b_7432_tank_storage_eco", "40")
    await week.async_learn([], [], 0)
    assert week.learned is None and week.eco_c == 40.0
    monkeypatch.setattr(usage, "_conn", lambda: None)
    monkeypatch.setattr(dw.ds, "dhw_cycles", AsyncMock(return_value=[]))
    monkeypatch.setattr(usage, "tank_entity", lambda: "sensor.x_dhw_tank_temp_r5t")
    monkeypatch.setattr(dw, "documented_layout", lambda *_: True)
    read = AsyncMock(return_value=[NS(start=0.0, low=50.0)])
    monkeypatch.setattr(dw, "_statistics", read)
    await week.async_learn([(0.0, 50.0, 0)], [], 60)
    assert week.learned == {"gaps": [], "spare": []}
    assert read.await_args.args[1] == "sensor.x_2nd_domestic_hot_water_temperature"
    assert companion_entity(onecta.hass, "sensor.other") is None and companion(onecta.hass, "sensor.none") is None


@pytest.mark.parametrize("why,start", [(None, 8), ("smart", 8), ("off", None), ("no_schedule", None)])
def test_the_next_eco_run_is_only_shown(onecta: Any, freezer: Any, why: Any, start: Any) -> None:
    """#2039: the Eco run on Sunday comes before the full run on Monday."""
    freezer.move_to("2026-01-10 13:00:00+00:00")        # a Saturday
    now, zone = dw.time.time(), dw.dt_util.get_default_time_zone()
    onecta.week.eco_c = 40.0
    rows = [{"weekday": "sunday", "eco": [8 * 3600]}, {"weekday": "monday", "eco": []}]
    found = onecta.week._next_eco({"ts": now, "current": {"enabled": True}}, rows, why)
    if start is None:
        assert found is None
        return
    at = dw.dt_util.utc_from_timestamp(found["start_ts"]).astimezone(zone)
    assert (at.weekday(), at.hour, found["target_c"], found["as_of"]) == (6, start, 40.0, now)
    assert onecta.week._next_eco({"ts": now - 7 * 3600}, rows, why) is None
    assert onecta.week._next_eco({"ts": now}, rows[1:], why) is None
