"""M7.5: an install upgrading from v1.40.2 keeps its working automations.

The comfort trim, turnover guard and start / stop of v1.40.2 wrote to the
heat pump without an act gate. Updating such a blueprint to the beta
version must not put it back in Advise for 14 days: an automation that
acted before it ever reported an advice is grandfathered. A new automation
(it starts by reporting advice) still waits for readiness, its backtest
and 14 scored days. The act gate book also has to survive a restart:
control_tracker.normalize dropped it, so the 14 days started over at
every Home Assistant restart.
"""
from __future__ import annotations

import json

import pytest
from typing import Any

from custom_components.daikin_cycle_ml.engine import control_budget as cb
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.engine import readiness as rd
from tests.test_653_act_gate import _tracker

DAY = 86400.0
NOW = 100 * DAY
OLD = {"automation.trim": "damped_lwt_comfort_trim", "automation.guard": "mild_weather_turnover_guard",
       "automation.room": "room_temp_climate_start_stop"}
NEW = {"automation.solar": "solar_boost", "automation.preheat": "cheap_hours_preheat",
       "automation.dhw": "smart_hot_water", "automation.trim2": "damped_lwt_comfort_trim"}


def _v1402_state() -> dict[str, Any]:
    """What a v1.40.2 control store holds: controllers that wrote, no advise book."""
    state = ct.new_state()
    for auto, bp in OLD.items():
        ct.record_action(state, now=NOW - 40 * DAY, automation=auto, blueprint=bp,
                         entity="number.hp_offset", old=0, new=1)
    return state


def _inst() -> dict[str, dict[str, Any]]:
    return {a: {"blueprint": bp} for a, bp in {**OLD, **NEW}.items()}


def test_existing_automations_keep_acting_new_ones_start_in_advise() -> None:
    state = _v1402_state()
    assert all(state["controllers"][a]["actions"] for a in OLD)
    gate, changed = rd.gates(state, _inst(), {}, NOW)           # readiness not complete yet
    assert changed
    for auto in OLD:
        assert gate[auto] == {"allowed": True, "reasons": [], "gated": True, "grandfathered": True,
                              "advise_days": 14, "need_days": 14}, auto
        assert state["advise"][auto]["grandfathered"] is True
    for auto in NEW:
        assert not gate[auto]["allowed"] and "advise_days" in gate[auto]["reasons"], auto
        assert "grandfathered" not in gate[auto]
    # the latch holds: nothing changes on the next check
    again, changed = rd.gates(state, _inst(), {}, NOW + DAY)
    assert not changed and again["automation.trim"]["grandfathered"]


def test_an_automation_that_started_in_advise_is_not_grandfathered() -> None:
    state = ct.new_state()
    rd.note_advise(state, "automation.trim2", "damped_lwt_comfort_trim", NOW - 3 * DAY)
    # an action after its first advice (a manual run in Act): still gated
    ct.record_action(state, now=NOW - DAY, automation="automation.trim2", blueprint="damped_lwt_comfort_trim",
                     entity="number.hp_offset", old=0, new=1)
    gate, _ = rd.gates(state, {"automation.trim2": {"blueprint": "damped_lwt_comfort_trim"}}, {}, NOW)
    assert not gate["automation.trim2"]["allowed"]
    # a controller record without actions is no proof it acted
    state = ct.new_state()
    state["controllers"]["automation.trim"] = {"first_ts": NOW - DAY, "actions": []}
    gate, _ = rd.gates(state, {"automation.trim": {"blueprint": "damped_lwt_comfort_trim"}}, {}, NOW)
    assert not gate["automation.trim"]["allowed"]


def test_an_automation_that_acted_before_its_first_advice_is_grandfathered() -> None:
    state = _v1402_state()
    rd.note_advise(state, "automation.trim", "damped_lwt_comfort_trim", NOW - DAY)   # updated, ran once in Advise
    gate, _ = rd.gates(state, {"automation.trim": {"blueprint": "damped_lwt_comfort_trim"}}, {}, NOW)
    assert gate["automation.trim"]["grandfathered"]
    assert state["advise"]["automation.trim"]["since"] == NOW - DAY


def test_grandfathered_automations_still_respect_the_season() -> None:
    state = _v1402_state()
    rd.gates(state, _inst(), {}, NOW)
    state["season"] = {"season": "summer"}
    held = cb.held_back(state, NOW, {a: {"blueprint": bp, "enabled": True} for a, bp in OLD.items()}, {})
    assert {held[a]["reason"] for a in OLD} == {"season"}


def test_the_act_gate_book_survives_a_restart() -> None:
    state = ct.new_state()
    rd.note_advise(state, "automation.solar", "solar_boost", NOW - 10 * DAY)
    state["advise"]["automation.bad"] = "x"                       # repaired away
    back = ct.normalize(json.loads(json.dumps(state)))
    assert back["advise"] == {"automation.solar": {"blueprint": "solar_boost", "since": NOW - 10 * DAY,
                                                   "seen": NOW - 10 * DAY}}
    assert rd.advise_days(back, "automation.solar", NOW) == 10
    assert "advise" not in ct.normalize({"advise": []})


async def test_summary_grandfathers_and_saves_the_upgrade(monkeypatch: Any) -> None:
    from custom_components.daikin_cycle_ml import control as control_mod
    inst = {"automation.trim": {"blueprint": "damped_lwt_comfort_trim", "domain": "automation", "enabled": True}}
    t = _tracker(None, inst)
    t.state = _v1402_state()
    monkeypatch.setattr(control_mod, "discover_instances", lambda _h: inst)
    monkeypatch.setattr(control_mod.ct, "summary", lambda *a, **k: {
        "suggestions": {}, "controllers": {}, "blueprints": {"automation.trim": {}}})
    monkeypatch.setattr(control_mod.bt, "per_automation", lambda *a: {})
    monkeypatch.setattr("custom_components.daikin_cycle_ml.blueprint_support.controls_cached", lambda *a: {})
    monkeypatch.setattr(control_mod.backtest_runner, "readiness", lambda *a: {})
    for name, val in (("_room_target_mismatch", None), ("_backends", {}), ("_live", {}), ("_advice", {})):
        monkeypatch.setattr(t, name, lambda v=val: v)
    out = t.summary()
    assert out["act_gate"]["automation.trim"]["allowed"] and out["blueprints"]["automation.trim"]["act"]["grandfathered"]
    t._store.async_delay_save.assert_called_once()


@pytest.mark.parametrize(("kind", "entity", "old", "new"), [
    ("notify", "number.hp_offset", 0, 1),
    ("step", "", 0, 1),
    ("step", "number.hp_offset", 0, None),
    ("step", "number.hp_offset", 1, 1),
    ("release", "number.hp_offset", 1, 0),
])
def test_unproven_old_latch_is_not_grandfathered(kind: str, entity: str, old: Any, new: Any) -> None:
    auto, bp = "automation.trim", OLD["automation.trim"]
    state = ct.new_state()
    ct.record_action(state, now=NOW - 30 * DAY, automation=auto, blueprint=bp, kind=kind,
                     entity=entity, old=old, new=new)
    inst = {auto: {"blueprint": bp}}
    assert not rd.gates(state, inst, {}, NOW)[0][auto]["allowed"]
    state["advise"] = {auto: {"blueprint": bp, "since": NOW - DAY, "grandfathered": True, "done": NOW - DAY}}
    gates, changed = rd.gates(state, inst, {bp: {"complete": True, "backtest": True}}, NOW)
    assert changed and not gates[auto]["allowed"] and "shadow_score" in gates[auto]["reasons"]


def test_replacement_does_not_inherit_grandfathering_or_completed_advice() -> None:
    old, new, auto = OLD["automation.trim"], NEW["automation.solar"], "automation.trim"
    state = _v1402_state()
    assert rd.gates(state, {auto: {"blueprint": old}}, {}, NOW)[0][auto]["allowed"]
    state["advice"] = [{"automation": auto, "blueprint": old, "ts": NOW, "outcome": {"right": True}}]
    current = {auto: {"blueprint": new}}
    ready = {new: {"complete": True, "backtest": True}}
    assert not rd.gates(state, current, ready, NOW)[0][auto]["allowed"]
    rd.note_advise(state, auto, new, NOW)
    assert rd.gates(state, current, ready, NOW + 14 * DAY)[0][auto]["reasons"] == ["shadow_score"]
    state["advice"].append({"automation": auto, "blueprint": new, "ts": NOW, "outcome": {"right": False}})
    assert rd.gates(state, current, ready, NOW + 14 * DAY)[0][auto]["allowed"]


def test_different_legacy_blueprint_cannot_claim_old_write() -> None:
    state = _v1402_state()
    auto, new = "automation.trim", OLD["automation.guard"]
    state["controllers"][auto]["actions"][0].pop("blueprint")   # a persisted pre-beta write
    ct.record_action(state, now=NOW, automation=auto, blueprint=new, kind="notify")
    inst = {auto: {"blueprint": new}}
    assert not rd.gates(state, inst, {}, NOW)[0][auto]["allowed"]
    ct.record_action(state, now=NOW, automation=auto, blueprint=new, kind="step",
                     entity="number.hp_offset", old=0, new=1)
    assert rd.gates(state, inst, {}, NOW)[0][auto]["allowed"]


def test_original_untagged_write_survives_migration_and_history_rollover() -> None:
    auto, bp = "automation.trim", OLD["automation.trim"]
    state = _v1402_state()
    state["controllers"][auto]["actions"][0].pop("blueprint")
    inst = {auto: {"blueprint": bp}}
    assert rd.gates(state, inst, {}, NOW)[0][auto]["allowed"]
    state["controllers"][auto]["actions"].clear()
    state = ct.normalize(json.loads(json.dumps(state)))
    assert rd.gates(state, inst, {}, NOW + DAY)[0][auto]["allowed"]
