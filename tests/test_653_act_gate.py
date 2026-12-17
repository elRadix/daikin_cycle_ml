"""#653: a blueprint acts (or asks) only after its readiness is complete,
its backtest has a figure and it ran 14 days in Advise with a scored
advice. Until then Act / Ask run as Advise: the integration publishes the
gate (control sensor ``act_gate``), the blueprints read it. The engine
part is pure (engine/readiness.py); the blueprints run as real
automations (see test_574_blueprints)."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from custom_components.daikin_cycle_ml import control as control_mod
from custom_components.daikin_cycle_ml.engine import readiness as rd
from homeassistant.core import HomeAssistant
from tests.test_574_blueprints import DCM, GUARD, HASS, ROOM, ROOM_CTL, TRIM, _ctl, _run, _setup, _stop
from tests.test_645_blueprint_advise import CONTROL, _advice, _attrs

DAY = 86400.0
TRIM_BP = "damped_lwt_comfort_trim"
INST = {"automation.trim": {"blueprint": TRIM_BP}, "automation.learn": {"blueprint": "learning_phase_guard"}}
READY = {TRIM_BP: {"complete": True, "backtest": True}}


def _scored(state: dict[str, Any], auto: str = "automation.trim", right: Any = True) -> None:
    state.setdefault("advice", []).append({"automation": auto, "blueprint": TRIM_BP, "ts": state["advise"]["automation.trim"]["since"],
                                                "outcome": {"right": right}})


# ---------- engine ----------

def test_advise_days_count_from_the_first_advice() -> None:
    state: dict[str, Any] = {}
    assert rd.advise_days(state, "automation.trim", 0.0) == 0
    rd.note_advise(state, "automation.trim", TRIM_BP, 1000.0)
    rd.note_advise(state, "automation.trim", TRIM_BP, 1000.0 + 5 * DAY)
    assert state["advise"]["automation.trim"] == {"blueprint": TRIM_BP, "since": 1000.0, "seen": 1000.0 + 5 * DAY}
    assert rd.advise_days(state, "automation.trim", 1000.0 + 13.9 * DAY) == 13
    # silent for longer than 35 days: it starts over
    rd.note_advise(state, "automation.trim", TRIM_BP, 1000.0 + 41 * DAY)
    assert state["advise"]["automation.trim"]["since"] == 1000.0 + 41 * DAY


def test_gate_reasons_in_order_and_the_learning_guard_is_free() -> None:
    state: dict[str, Any] = {}
    gate, changed = rd.gates(state, INST, {}, 0.0)
    assert not changed and "advise" not in state            # reading the gate writes nothing
    assert gate["automation.learn"] == {"allowed": True, "reasons": [], "gated": False}
    assert gate["automation.trim"] == {"allowed": False, "gated": True, "advise_days": 0, "need_days": 14,
                                       "reasons": ["readiness", "backtest", "advise_days", "shadow_score"]}
    rd.note_advise(state, "automation.trim", TRIM_BP, 0.0)
    gate, _ = rd.gates(state, INST, READY, 10 * DAY)
    assert gate["automation.trim"]["reasons"] == ["advise_days", "shadow_score"]
    _scored(state, right=None)                   # unscored outcome: not a score
    _scored(state, "automation.other")           # another automation's score
    gate, changed = rd.gates(state, INST, READY, 14 * DAY)
    assert gate["automation.trim"]["reasons"] == ["shadow_score"] and not changed


def test_gate_opens_and_the_advise_part_stays_done() -> None:
    state: dict[str, Any] = {}
    rd.note_advise(state, "automation.trim", TRIM_BP, 0.0)
    _scored(state, right=False)                  # a wrong advice is still a score
    gate, changed = rd.gates(state, INST, READY, 14 * DAY)
    assert gate["automation.trim"]["allowed"] and changed
    assert state["advise"]["automation.trim"]["done"] == 14 * DAY
    # it acts now: no new advice, the scored records age out; still allowed
    state["advice"] = []
    gate, changed = rd.gates(state, INST, READY, 60 * DAY)
    assert gate["automation.trim"] == {"allowed": True, "reasons": [], "advise_days": 14, "need_days": 14,
                                       "gated": True} and not changed
    # the checklist is checked every time
    gate, _ = rd.gates(state, INST, {TRIM_BP: {"complete": False, "backtest": True}}, 60 * DAY)
    assert gate["automation.trim"]["reasons"] == ["readiness"]


def test_a_gone_automation_is_forgotten_after_35_days() -> None:
    state: dict[str, Any] = {}
    rd.note_advise(state, "automation.old", TRIM_BP, 0.0)
    rd.note_advise(state, "automation.trim", TRIM_BP, 0.0)
    _, changed = rd.gates(state, INST, READY, 30 * DAY)
    assert not changed and "automation.old" in state["advise"]
    _, changed = rd.gates(state, INST, READY, 36 * DAY)
    assert changed and list(state["advise"]) == ["automation.trim"]


def test_an_allowed_gate_without_advice_is_not_latched() -> None:
    """Allowed only with the days counted from an advice: without a record
    nothing is latched (cannot happen: advise_days is 0 then)."""
    state: dict[str, Any] = {"advise": {}}
    gate, changed = rd.gates(state, {"automation.learn": {"blueprint": "learning_phase_guard"}}, READY, 0.0)
    assert gate["automation.learn"]["allowed"] and not changed and state["advise"] == {}


# ---------- integration: summary and report ----------

def _tracker(hass: Any, inst: dict[str, Any]) -> Any:
    t = control_mod.ControlTracker.__new__(control_mod.ControlTracker)
    t.hass = hass
    t.coordinator = MagicMock(entry=MagicMock(), backtest={"blueprints": {}}, options={}, _heat_loss={})
    t.state = {"controllers": {}, "advice": []}
    t._trim_observations = {}
    t._store = MagicMock()
    return t


async def test_summary_publishes_the_gate_and_report_counts_advice(monkeypatch: Any) -> None:
    hass = MagicMock()
    inst = {"automation.trim": {"blueprint": TRIM_BP, "domain": "automation", "enabled": True}}
    t = _tracker(hass, inst)
    monkeypatch.setattr(control_mod, "discover_instances", lambda _h: inst)
    monkeypatch.setattr(control_mod.ct, "summary", lambda *a, **k: {
        "suggestions": {}, "controllers": {}, "blueprints": {"automation.trim": {}, "script.x": {}}})
    monkeypatch.setattr(control_mod.bt, "per_automation", lambda *a: {})
    monkeypatch.setattr("custom_components.daikin_cycle_ml.blueprint_support.controls_cached", lambda *a: {})
    monkeypatch.setattr(control_mod.backtest_runner, "readiness", lambda *a: dict(READY))
    monkeypatch.setattr(t, "_room_target_mismatch", lambda: None)
    monkeypatch.setattr(t, "_backends", lambda: {})
    monkeypatch.setattr(t, "_live", lambda: {})
    monkeypatch.setattr(t, "_advice", lambda: {})
    out = t.summary()
    assert out["act_gate"]["automation.trim"]["reasons"] == ["advise_days", "shadow_score"]
    assert out["blueprints"]["automation.trim"]["act"] == out["act_gate"]["automation.trim"]
    assert "act" not in out["blueprints"]["script.x"]
    t._store.async_delay_save.assert_not_called()
    # a reported advice starts the advise days
    t.report({"kind": "advice", "automation": "automation.trim", "blueprint": TRIM_BP, "action": "x"})
    since = t.state["advise"]["automation.trim"]["since"]
    t.state["advise"]["automation.trim"]["since"] = since - 15 * DAY
    _scored(t.state)
    t._store.async_delay_save.reset_mock()
    out = t.summary()
    assert out["act_gate"]["automation.trim"]["allowed"]
    t._store.async_delay_save.assert_called_once()             # the latch is saved


# ---------- blueprints: Act / Ask run as Advise until allowed ----------

def _gate(hass: HomeAssistant, allowed: bool | None) -> None:
    attrs: dict[str, Any] = {"controllers": {}, "advice": []}
    if allowed is not None:
        attrs["act_gate"] = {"automation.bp": {"allowed": allowed, "reasons": [] if allowed else ["advise_days"]}}
    hass.states.async_set(CONTROL, "blueprint", attrs)


@HASS
async def test_trim_in_act_advises_until_the_gate_opens(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    # Keep the scheduled ten-minute trigger separate from the manual gate check.
    freezer.move_to("2026-12-14T12:01:15+00:00")
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    freezer.tick(7200)
    _gate(hass, False)
    calls = await _setup(hass, tmp_path, TRIM, {"run_mode": "act", "cooldown_hours": 2}, _attrs())
    await _run(hass)
    assert not calls["number.set_value"]
    [adv] = _advice(calls)
    assert adv["action"] == "Water offset 0 → 1 K" and adv["ask"] is False and adv["version"] == "1.9.3"
    _gate(hass, True)
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [1]
    await _stop(hass)


@HASS
async def test_trim_without_a_published_gate_acts_as_before(hass: HomeAssistant, tmp_path: Path,
                                                           freezer: Any) -> None:
    # Keep the scheduled ten-minute trigger separate from the manual gate check.
    freezer.move_to("2026-12-14T12:01:15+00:00")
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    freezer.tick(7200)
    _gate(hass, None)                     # an older Daikin Cycle ML: no act_gate
    calls = await _setup(hass, tmp_path, TRIM, {"run_mode": "act", "cooldown_hours": 2}, _attrs())
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [1] and not _advice(calls)
    await _stop(hass)


@HASS
async def test_trim_ask_is_advise_until_allowed(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    # Keep the scheduled ten-minute trigger separate from the manual gate check.
    freezer.move_to("2026-12-14T12:01:15+00:00")
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    freezer.tick(7200)
    hass.states.async_set(CONTROL, "blueprint", {"controllers": {}, "advice": [], "act_gate": {}})  # not listed yet
    calls = await _setup(hass, tmp_path, TRIM, {"run_mode": "ask", "cooldown_hours": 2}, _attrs())
    await _run(hass)
    [adv] = _advice(calls)
    assert adv["ask"] is False and not calls["number.set_value"]
    await _stop(hass)


@HASS
async def test_room_in_act_advises_until_allowed(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("climate.hp_room", "heat")
    freezer.tick(2 * 3600)
    _gate(hass, False)
    attrs = _attrs(controls=ROOM_CTL, automation={"room_c": 21.6, "outdoor_c": 10.0})
    calls = await _setup(hass, tmp_path, ROOM, {"run_mode": "act"}, attrs)
    await _run(hass)
    assert not calls["climate.set_hvac_mode"]
    assert _advice(calls)[-1]["action"] == "Stop the heating (climate.hp_room)"
    await _stop(hass)


@HASS
async def test_guard_in_act_advises_until_allowed(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("select.hc_quiet_quiet_mode", "Always off")
    hass.states.async_set("number.hc_bridge_write_budget", "90")
    _gate(hass, False)
    attrs = _attrs(controls=_ctl(backends=["p1p2"], p1p2={
        "quiet_mode": "select.hc_quiet_quiet_mode", "write_budget": "number.hc_bridge_write_budget"}),
        automation={"room_c": 21.8, "outdoor_c": 11.0})
    calls = await _setup(hass, tmp_path, GUARD, {"run_mode": "act"}, attrs)
    freezer.tick(3600)
    await _run(hass)
    assert not calls["select.select_option"]
    assert _advice(calls)[-1]["action"] == "Hold the heat pump back (quiet_mode)"
    hass.states.async_set(DCM, "running", attrs)
    await _stop(hass)
