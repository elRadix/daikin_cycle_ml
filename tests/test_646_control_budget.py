"""#646 §2 + §3: one write budget per backend and one priority order.

Conflicting blueprints: a safety guard that holds an entity beats the
comfort trim that writes the same entity; a blueprint that spent its
share of a backend's budget waits; the fail-safe release keeps a reserve.
The loser gets an advice line, not a silent skip.
"""
from __future__ import annotations

from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import control_budget as cb
from custom_components.daikin_cycle_ml.engine import control_hold as ch
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _eid, _fake_component, _refresh

TRIM = "damped_lwt_comfort_trim"
GUARD = "learning_phase_guard"
SS = "room_temp_climate_start_stop"
NOW = 1_800_000_000.0
OFFSET = "number.hp_offset"
BACKENDS = {OFFSET: "p1p2", "climate.hp_room": "onecta"}


def _inst(**rows: str) -> dict[str, dict[str, Any]]:
    return {f"automation.{k}": {"blueprint": bp, "enabled": True, "since": 0} for k, bp in rows.items()}


def _write(state: dict[str, Any], auto: str, bp: str, entity: str, now: float = NOW,
           kind: str = "step", **kw: Any) -> None:
    ct.record_action(state, now=now, automation=auto, blueprint=bp, kind=kind, entity=entity,
                     old=0, new=1)
    ch.register(state, now=now, automation=auto, blueprint=bp, kind=kind, entity=entity,
                old=0, new=1, **kw)
    cb.note(state, now=now, backend=BACKENDS.get(entity), automation=auto)


def test_rank_backends_and_normalize() -> None:
    assert cb.rank(GUARD) < cb.rank("comfort_limits") < cb.rank("capacity_peak_guard") \
        < cb.rank("solar_boost") < cb.rank("cheap_hours_preheat") < cb.rank(TRIM) < cb.rank("smart_hot_water")
    assert cb.rank("unknown") == cb.rank(TRIM)
    ctl = {"p1p2": {"lwt_offset": OFFSET, "bad": 3, "x": "noentity"}, "onecta": {"room": "climate.hp_room"},
           "espaltherma_v2": None, "backends": ["p1p2"]}
    assert cb.backend_map(ctl) == BACKENDS
    # ESPAltherma rate-limits its own memory writes: no budget, its writes are not counted
    assert cb.backend_map({"espaltherma_v2": {"lwt_target": "number.esp_lwt"}}) == {}
    st0: dict[str, Any] = {}
    cb.note(st0, now=NOW, backend="espaltherma_v2", automation="automation.trim")
    assert st0 == {} and "espaltherma_v2" not in cb.LIMITS
    assert cb.backend_map(None) == {}
    assert cb.normalize("x") == []
    assert cb.normalize([[1, "p1p2", "a"], ["x", "p1p2", "a"], [1, 2], "y"]) == [[1.0, "p1p2", "a"]]
    assert len(cb.normalize([[1, "p1p2", "a"]] * (cb.MAX_LOG + 5))) == cb.MAX_LOG
    st = ct.normalize({"writes": [[1, "p1p2", "a"]], "held_back_seen": {"a": "budget:p1p2"}})
    assert st["writes"] == [[1.0, "p1p2", "a"]] and st["held_back_seen"] == {"a": "budget:p1p2"}
    assert ct.normalize({"held_back_seen": 3})["held_back_seen"] == {}


def test_note_counts_per_backend_in_a_rolling_day() -> None:
    st = ct.new_state()
    cb.note(st, now=NOW, backend=None, automation="automation.trim")      # not a known backend
    cb.note(st, now=NOW, backend="other", automation="automation.trim")
    assert st["writes"] == []
    cb.note(st, now=NOW - cb.WINDOW_S - 1, backend="p1p2", automation="automation.trim")
    cb.note(st, now=NOW, backend="p1p2", automation="automation.trim")
    assert st["writes"] == [[NOW, "p1p2", "automation.trim"]]             # a day old: gone


def test_shares_follow_the_priority_and_the_reserve_grows_with_held_values() -> None:
    st = ct.new_state()
    inst = _inst(guard=GUARD, trim=TRIM, off=TRIM)
    inst["automation.off"]["enabled"] = False
    assert cb.usage(st, NOW, inst, BACKENDS) == {}                         # nobody writes yet
    _write(st, "automation.trim", TRIM, OFFSET)
    _write(st, "automation.guard", GUARD, OFFSET, kind="hold")
    _write(st, "automation.off", TRIM, OFFSET, kind="sync")
    use = cb.usage(st, NOW + 60, inst, BACKENDS)["p1p2"]
    assert use["used"] == 3 and use["limit"] == cb.LIMITS["p1p2"]
    assert use["reserve"] == cb.RESERVE_MIN and use["left"] == use["limit"] - 3
    assert use["by"] == {"automation.trim": 1, "automation.guard": 1, "automation.off": 1}
    assert set(use["shares"]) == {"automation.guard", "automation.trim"}   # enabled ones only
    assert use["shares"]["automation.guard"] > use["shares"]["automation.trim"]   # safety first
    assert use["next_free_ts"] == NOW + cb.WINDOW_S
    st["held"].update({f"number.x{i}": {"automation": "a"} for i in range(5)})
    assert cb.reserve(st, "p1p2", {**BACKENDS, **{f"number.x{i}": "p1p2" for i in range(5)}}) == 6


def test_safety_guard_holds_back_the_comfort_trim_until_its_hold_ends() -> None:
    st = ct.new_state()
    inst = _inst(guard=GUARD, trim=TRIM, ss=SS)
    _write(st, "automation.trim", TRIM, OFFSET)
    assert cb.held_back(st, NOW, inst, BACKENDS) == {}
    _write(st, "automation.guard", GUARD, OFFSET, kind="hold", max_hold_h=2)
    back = cb.held_back(st, NOW + 60, inst, BACKENDS)
    assert back == {"automation.trim": {"reason": "priority", "by": ["automation.guard"],
                                        "until": NOW + 7200}}
    # an equal rank (start / stop is efficiency too) is the old arbitration's job
    st["held"][OFFSET]["automation"] = "automation.ss"
    assert cb.held_back(st, NOW + 60, inst, BACKENDS) == {}
    # the guard off or not a blueprint instance: it does not hold anyone back
    st["held"][OFFSET]["automation"] = "automation.guard"
    st["held"][OFFSET]["max_until"] = None
    assert cb.held_back(st, NOW, inst, BACKENDS)["automation.trim"]["until"] is None
    inst["automation.guard"]["enabled"] = False
    assert cb.held_back(st, NOW, inst, BACKENDS) == {}
    st["held"][OFFSET]["automation"] = "automation.gone"
    assert cb.held_back(st, NOW, inst, BACKENDS) == {}

    # the control sensor: the trim is blocked, with who and until when
    inst["automation.guard"]["enabled"] = True
    st["held"][OFFSET].update(automation="automation.guard", max_until=NOW + 7200)
    out = ct.summary(st, NOW + 60, {}, None, inst, BACKENDS)
    row = out["blueprints"]["automation.trim"]
    assert row["verdict"] == "blocked" and row["reason"] == "priority"
    assert row["blocked_by"] == ["automation.guard"] and row["until"] == NOW + 7200
    assert "automation.trim" in out["blocked"] and out["held_back"]["automation.trim"]["reason"] == "priority"
    assert out["budget"]["p1p2"]["used"] == 2
    assert ct.summary(ct.new_state(), NOW)["budget"] == {}


def test_a_spent_share_and_the_reserve_hold_back() -> None:
    st = ct.new_state()
    inst = _inst(trim=TRIM, guard=GUARD)
    limit = cb.LIMITS["onecta"]
    _write(st, "automation.guard", GUARD, "climate.hp_room", now=NOW - 3600, kind="sync")
    for i in range(8):
        _write(st, "automation.trim", TRIM, "climate.hp_room", now=NOW + i, kind="sync")
    share = cb.usage(st, NOW + 60, inst, BACKENDS)["onecta"]["shares"]["automation.trim"]
    assert share == 8 == (limit - cb.RESERVE_MIN) * 2 // 9      # weights 7 (safety) and 2
    back = cb.held_back(st, NOW + 60, inst, BACKENDS)
    assert back == {"automation.trim": {"reason": "budget", "by": ["onecta"], "until": NOW + cb.WINDOW_S}}
    # the day is nearly spent: only the reserve for the fail-safe release is left
    for i in range(limit - cb.RESERVE_MIN - 9):
        cb.note(st, now=NOW + 10 + i, backend="onecta", automation="automation.guard")
    back = cb.held_back(st, NOW + 60, inst, BACKENDS)
    assert back["automation.guard"] == {"reason": "reserve", "by": ["onecta"],
                                        "until": NOW - 3600 + cb.WINDOW_S}
    assert back["automation.trim"]["reason"] == "reserve"


def test_the_onecta_account_count_caps_the_budget() -> None:
    """Daikin allows 200 calls a day per account; Onecta's own counter
    (``live``) caps what blueprints may still spend, keeping ACCOUNT_KEEP."""
    st = ct.new_state()
    inst = _inst(ss=SS)
    _write(st, "automation.ss", SS, "climate.hp_room", kind="stop")
    free = cb.usage(st, NOW, inst, BACKENDS)["onecta"]
    assert free["account_left"] is None and free["left"] == cb.LIMITS["onecta"] - 1
    plenty = cb.usage(st, NOW, inst, BACKENDS, {"onecta": 132})["onecta"]
    assert plenty["account_left"] == 132 and plenty["left"] == cb.LIMITS["onecta"] - 1
    assert cb.held_back(st, NOW, inst, BACKENDS, {"onecta": 132}) == {}
    low = cb.usage(st, NOW, inst, BACKENDS, {"onecta": cb.ACCOUNT_KEEP + 5})["onecta"]
    assert low["left"] == 5
    back = cb.held_back(st, NOW, inst, BACKENDS, {"onecta": cb.ACCOUNT_KEEP + cb.RESERVE_MIN})
    assert back == {"automation.ss": {"reason": "account", "by": ["onecta"], "until": None}}
    assert cb.usage(st, NOW, inst, BACKENDS, {"onecta": 3})["onecta"]["left"] == 0
    # a live count of another backend changes nothing here
    assert cb.held_back(st, NOW, inst, BACKENDS, {"p1p2": 0}) == {}


@pytest.fixture
def _p1p2(monkeypatch: pytest.MonkeyPatch) -> None:
    bs._cache.clear()
    monkeypatch.setattr(bs, "controls_cached",
                        lambda hass, entry: {"p1p2": {"lwt_offset": OFFSET}, "backends": ["p1p2"]})


async def test_conflicting_blueprints_on_a_real_setup(hass: HomeAssistant, _p1p2: None) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    _fake_component(hass, "automation", {"automation.trim": f"elRadix/{TRIM}.yaml",
                                         "automation.guard": f"elRadix/{GUARD}.yaml"})
    hass.states.async_set("automation.trim", "on", {"friendly_name": "Comfort trim"})
    hass.states.async_set("automation.guard", "on", {"friendly_name": "Learning guard"})
    for auto, bp, kind in (("automation.trim", TRIM, "step"), ("automation.guard", GUARD, "hold")):
        await hass.services.async_call(DOMAIN, "report_action", {
            "automation": auto, "blueprint": bp, "kind": kind, "entity": OFFSET,
            "old": 0, "new": 1, "max_hold_h": 2}, blocking=True)
    assert [r[2] for r in tracker.state["writes"]] == ["automation.trim", "automation.guard"]
    await tracker._on_hold_check()
    await tracker._on_hold_check()                       # same cause: one advice line, not two
    lines = [a for a in tracker.state["advice"] if a["automation"] == "automation.trim"]
    assert len(lines) == 1 and lines[0]["status"] == "none"
    assert lines[0]["reason_none"].startswith("held back by Learning guard until ")
    assert tracker.blocked() == ["automation.trim"]
    await _refresh(hass, entry)
    st = hass.states.get(_eid(hass, entry, "control"))
    assert st.attributes["blueprints"]["automation.trim"]["reason"] == "priority"
    assert st.attributes["budget"]["p1p2"]["used"] == 2

    # the guard lets go (fail-safe release, counted as a write of the reserve)
    async_mock_service(hass, "number", "set_value")
    await tracker.async_release([OFFSET], "service")
    assert tracker.state["writes"][-1][2] == "fail-safe"
    await tracker._on_hold_check()
    assert tracker.state["held_back_seen"] == {} and tracker.blocked() == []


async def test_held_back_line_texts(hass: HomeAssistant, _p1p2: None) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    assert tracker._held_back_line({"reason": "budget", "by": ["p1p2"], "until": None}) \
        == "write budget used on P1/P2"
    assert tracker._held_back_line({"reason": "reserve", "by": ["onecta"], "until": None}) \
        == "write budget reserved for the fail-safe release on Daikin Onecta"
    assert tracker._held_back_line({"reason": "priority", "by": ["automation.x"], "until": None}) \
        == "held back by automation.x"
    assert tracker._held_back_line({"reason": "account", "by": ["onecta"], "until": None}) \
        == "too few calls left today on the account of Daikin Onecta"
    with pytest.MonkeyPatch.context() as mp:                   # not running: no advice yet
        mp.setattr(type(hass), "is_running", property(lambda self: False))
        await tracker._on_hold_check()
    assert tracker.state["held_back_seen"] == {}
    tracker.coordinator = None                                 # no entry: no backends
    assert tracker._backends() == {}


async def test_the_account_sensor_on_a_real_setup(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    bs._cache.clear()
    monkeypatch.setattr(bs, "controls_cached", lambda hass, entry: {
        "onecta": {"room_climate": "climate.hp_room"}, "backends": ["onecta"],
        "onecta_ratelimit": "sensor.altherma_ratelimit_remaining_day"})
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    _fake_component(hass, "automation", {"automation.ss": f"elRadix/{SS}.yaml"})
    hass.states.async_set("automation.ss", "on", {"friendly_name": "Room start/stop"})
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.ss", "blueprint": SS, "kind": "stop", "entity": "climate.hp_room",
        "old": "heat", "new": "off"}, blocking=True)
    assert tracker._live() == {}                                   # sensor not there (yet)
    hass.states.async_set("sensor.altherma_ratelimit_remaining_day", "unavailable")
    assert tracker._live() == {}
    hass.states.async_set("sensor.altherma_ratelimit_remaining_day", "132")
    assert tracker._live() == {"onecta": 132}
    await _refresh(hass, entry)
    st = hass.states.get(_eid(hass, entry, "control"))
    assert st.attributes["budget"]["onecta"]["account_left"] == 132 and st.attributes["held_back"] == {}
    hass.states.async_set("sensor.altherma_ratelimit_remaining_day", "21")
    await _refresh(hass, entry)
    st = hass.states.get(_eid(hass, entry, "control"))
    assert st.attributes["held_back"]["automation.ss"]["reason"] == "account"
    assert st.attributes["budget"]["onecta"]["left"] == 1
    tracker.coordinator = None
    assert tracker._live() == {}


async def test_diagnostics_section(hass: HomeAssistant, _p1p2: None) -> None:
    from custom_components.daikin_cycle_ml.diagnostics import (
        _control_budget_snapshot,
        async_get_config_entry_diagnostics,
    )
    entry = await _setup(hass)
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": TRIM, "kind": "step", "entity": OFFSET,
        "old": 0, "new": 1}, blocking=True)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["control_budget"]["writes_24h"] == 1 and diag["control_budget"]["held_back"] == {}
    entry.runtime_data.control = None
    assert _control_budget_snapshot(entry.runtime_data) is None


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_onecta_schedule_moves_use_the_same_budget_as_real_entities(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    heater = "water_heater.onecta_tank"
    schedule = f"{heater}{ch.SCHEDULE_SUFFIX}"
    owner = "automation.shw"
    schedules = {"heating": {"home": {"actions": {}}}}
    # The schedule is bound by the tank planner, independently of generic
    # Onecta controls, which can resolve to a different device.
    monkeypatch.setattr(bs, "controls_cached", lambda hass, entry: {"onecta": {"dhw": "water_heater.other"}})
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    monkeypatch.setattr(entry.runtime_data.dhw_tank, "_onecta_entity", lambda: heater)

    def report(kind: str, **fields: Any) -> None:
        tracker.report({"automation": owner, "blueprint": "smart_hot_water",
                        "kind": kind, "entity": schedule, **fields})

    hold = {"old": "11:00", "new": "13:00", "restore": {"schedules": schedules}}
    report("hold", **hold)
    assert [row[1:] for row in tracker.state["writes"]] == [["onecta", owner]]
    now = tracker.state["writes"][0][0]
    backends = tracker._backends()
    assert "water_heater.other#schedule" not in backends
    instances = _inst(shw="smart_hot_water")
    assert cb.usage(tracker.state, now, instances, backends)["onecta"]["shares"][owner] > 0
    assert cb.held_back(tracker.state, now, instances, backends,
                        {"onecta": cb.ACCOUNT_KEEP + cb.RESERVE_MIN})[owner]["reason"] == "account"
    reserve_state = {"held": {schedule: {}, "climate.lwt": {}, "climate.room": {}}}
    assert cb.reserve(reserve_state, "onecta", {
        **backends, "climate.lwt": "onecta", "climate.room": "onecta",
    }) == 3

    report("release", old="13:00", new="11:00")  # Blueprint wrote the original schedule.
    assert len(tracker.state["writes"]) == 2
    report("hold", **hold)
    report("release")  # User changed their schedule; blueprint merely dropped the hold.
    assert len(tracker.state["writes"]) == 3
    assert schedule not in tracker.state["held"]

    report("hold", **hold)
    calls = async_mock_service(hass, "daikin_onecta", "set_schedule_data")
    await tracker.async_release([schedule], "disabled")
    assert len(calls) == 1
    assert calls[0].data == {"entity_id": heater, "schedules": schedules}
    assert [row[1:] for row in tracker.state["writes"]] == [
        *([["onecta", owner]] * 4), ["onecta", "fail-safe"],
    ]
    assert schedule not in tracker.state["held"]
