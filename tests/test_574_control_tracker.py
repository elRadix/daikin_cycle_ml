"""#574: who controls the heat pump, verdicts, suggestions, arbitration (pure)."""
from __future__ import annotations

from custom_components.daikin_cycle_ml.engine import control_tracker as ct

H = 3600.0
D = 86400.0
T0 = 1_800_000_000.0
TRIM = "automation.trim"


def _act(st, ts, kind="step", old=0, new=1, auto=TRIM, bp="damped_lwt_comfort_trim", **kw):
    return ct.record_action(st, now=ts, automation=auto, blueprint=bp, version="1.1.0", kind=kind,
                            entity=kw.pop("entity", "number.off"), old=old, new=new, **kw)


def test_normalize_repairs_bad_data() -> None:
    assert ct.normalize(None) == ct.new_state()
    st = ct.normalize({"controllers": {"a": {"x": 1}, "b": "bad"}, "changes": [{"ts": 1}, 5], "rooms": "x"})
    assert st["controllers"] == {"a": {"x": 1}} and st["changes"] == [{"ts": 1}] and st["rooms"] == []
    assert ct.normalize({"controllers": []})["controllers"] == {}


def test_val_and_num() -> None:
    assert ct._val("2.0") == 2 and ct._val(1.234) == 1.23 and ct._val(None) is None
    assert ct._val("heat/2") == "heat/2" and ct._num(True) is None and ct._num("x") is None
    assert ct._num(float("nan")) is None


def test_record_action_keeps_role_last_and_limits() -> None:
    st = ct.new_state()
    _act(st, T0, cooldown_h=3, target=21, reason="r" * 300)
    ctrl = st["controllers"][TRIM]
    assert ctrl["role"] == "lwt_offset" and ctrl["first_write_ts"] == T0 and ctrl["last"]["step"] == T0
    assert ctrl["cooldown_h"] == 3 and ctrl["target"] == 21 and len(ctrl["actions"][0]["reason"]) == 200
    for i in range(70):
        _act(st, T0 + i, entity=f"number.e{i % 8}")
    assert len(ctrl["actions"]) == ct.MAX_ACTIONS and len(ctrl["entities"]) == 6
    _act(st, T0, auto="automation.x", bp="other", kind="refused", entity=None)
    assert st["controllers"]["automation.x"]["role"] == "other"
    assert "first_write_ts" not in st["controllers"]["automation.x"]


def test_pause_and_resume_remember_what_was_paused() -> None:
    st = ct.new_state()
    _act(st, T0, kind="pause", auto="automation.lg", bp="learning_phase_guard", paused=["automation.a"])
    _act(st, T0, kind="pause", auto="automation.lg", bp="learning_phase_guard", paused=["automation.b"])
    assert st["controllers"]["automation.lg"]["paused"] == ["automation.a", "automation.b"]
    _act(st, T0, kind="resume", auto="automation.lg", bp="learning_phase_guard")
    assert st["controllers"]["automation.lg"]["paused"] == []


def test_changes_resolve_user_blueprint_and_external() -> None:
    st = ct.new_state()
    _act(st, T0, entity="number.off")
    ct.record_change(st, now=T0 - 2, entity="number.off", old=0, new=1, by="pending")      # the blueprint's write
    ct.record_change(st, now=T0 + 10, entity="number.q", old="a", new="b", by="user", user_id="u1")
    ct.record_change(st, now=T0 + 20, entity="number.q", old="a", new="b", by="pending")    # echo of the user
    ct.record_change(st, now=T0 + 30, entity="number.x", old=1, new=2, by="pending")
    ct.resolve_changes(st, T0 + 60)
    assert [c["by"] for c in st["changes"]] == ["user", "pending"]
    ct.resolve_changes(st, T0 + 30 + ct.MATCH_S)
    assert [c["by"] for c in st["changes"]] == ["user", "external"]
    assert st["changes"][0]["user_id"] == "u1"
    for i in range(50):
        ct.record_change(st, now=T0, entity="e", old=i, new=i, by="user")
    assert len(st["changes"]) == ct.MAX_CHANGES


def test_record_room_every_30_min_for_7_days() -> None:
    st = ct.new_state()
    assert not ct.record_room(st, T0, None, 21)
    assert ct.record_room(st, T0, 20.0, 21) and not ct.record_room(st, T0 + 60, 20.0, 21)
    assert ct.record_room(st, T0 + 8 * D, 20.0, None)
    assert len(st["rooms"]) == 1


def test_suggestions_per_heating_system() -> None:
    s = ct.suggestions({}, None)
    assert s["basis"] == "default" and s["cooldown_h"] == 3.0 and s["turnover_c"] == 6.0
    assert not s["turnover_learned"]
    assert ct.suggestions({"heating_system": "underfloor", "screed_thickness_cm": 8}, 7.26)["cooldown_h"] == 4.5
    thin = ct.suggestions({"heating_system": "mixed", "screed_thickness_cm": 3}, 7.26)
    assert thin["cooldown_h"] == 1.5 and thin["turnover_c"] == 7.3 and thin["turnover_learned"]
    mid = ct.suggestions({"heating_system": "underfloor", "screed_thickness_cm": 5})
    assert mid["cooldown_h"] == 3.5
    rad = ct.suggestions({"heating_system": "radiators"})
    assert rad["cooldown_h"] == 1.5 and rad["min_lwt_c"] == 30 and rad["basis"] == "home_profile"


def _ctrl(st, auto=TRIM):
    return st["controllers"][auto]


def test_verdict_idle_hunting_and_stabilizing() -> None:
    st = ct.new_state()
    _act(st, T0, old=0, new=1, cooldown_h=1)
    assert ct.verdict(_ctrl(st), [], T0 + 8 * D)["verdict"] == "idle"
    assert ct.verdict(_ctrl(st), [], T0 + H)["reason"] == "first_48h"
    for i, (o, n) in enumerate(((1, 2), (2, 1), (1, 2), (2, 2), (2, 1))):
        _act(st, T0 + (i + 1) * H, old=o, new=n)
    v = ct.verdict(_ctrl(st), [], T0 + 6 * H)
    assert v["verdict"] == "act" and v["reason"] == "hunting" and v["reversals_48h"] == 3


def test_verdict_settling_at_limit_and_room_error() -> None:
    st = ct.new_state()
    _act(st, T0 - 3 * D, cooldown_h=2, target=21)
    _act(st, T0, old=2, new=3, at_limit=True)
    assert ct.verdict(_ctrl(st), [], T0 + H)["reason"] == "settling"
    assert ct.verdict(_ctrl(st), [], T0 + D + H)["reason"] == "at_limit"
    _act(st, T0 + 2 * D, kind="hold", entity=None)   # not a step: room judged
    now = T0 + 2 * D + 5 * H
    rooms = [[now - i * 1800, 21.2, None] for i in range(20)]
    assert ct.verdict(_ctrl(st), rooms, now)["reason"] == "on_target"
    rooms = [[now - i * 1800, 21.8, 21.0] for i in range(20)]
    assert ct.verdict(_ctrl(st), rooms, now)["reason"] == "near_target"
    rooms = [[now - i * 1800, 19.5, 21.0] for i in range(20)]
    assert ct.verdict(_ctrl(st), rooms, now)["verdict"] == "act"
    assert ct.verdict(_ctrl(st), rooms[:3], now)["reason"] == "few_room_samples"
    assert ct._room_error([[now, 20.0]], now - 1, now, None) == (None, 0)


def test_verdict_flapping_refused_no_writes_and_working() -> None:
    st = ct.new_state()
    for i in range(8):
        _act(st, T0 + i * 600, kind="stop" if i % 2 else "start", auto="automation.r",
              bp="room_temp_climate_start_stop")
    v = ct.verdict(_ctrl(st, "automation.r"), [], T0 + 2 * H)
    assert v["verdict"] == "act" and v["reason"] == "flapping" and v["switches_24h"] == 8
    assert ct.verdict(_ctrl(st, "automation.r"), [], T0 + 1.5 * D)["switches_24h"] == 0
    st = ct.new_state()
    for i in range(3):
        _act(st, T0 + i, kind="refused")
    assert ct.verdict(_ctrl(st), [], T0 + 10)["reason"] == "refused"
    st = ct.new_state()
    _act(st, T0, kind="notify", auto="automation.g", bp="learning_phase_guard")
    assert ct.verdict(_ctrl(st, "automation.g"), [], T0)["reason"] == "no_writes_needed"
    _act(st, T0 - 3 * D, kind="pause", auto="automation.s", bp="p1p2_curve_sync")
    _act(st, T0 - 3 * D, kind="sync", auto="automation.s", bp="p1p2_curve_sync")
    assert ct.verdict(_ctrl(st, "automation.s"), [], T0)["reason"] == "working"


def test_summary_who_controls() -> None:
    st = ct.new_state()
    assert ct.summary(st, T0)["state"] == "manual"
    ct.record_change(st, now=T0, entity="climate.x", old="heat", new="off", by="pending")
    assert ct.summary(st, T0 + ct.MATCH_S)["state"] == "external"
    st = ct.new_state()
    _act(st, T0)
    out = ct.summary(st, T0 + 60, {"heating_system": "radiators"}, 7.0)
    assert out["state"] == "blueprint" and out["verdict"] == "stabilizing" and out["active"] == [TRIM]
    assert out["controlled_entities"] == {"number.off": TRIM}
    assert out["controllers"][TRIM]["recent"][0]["new"] == 1
    assert out["suggestions"]["cooldown_h"] == 1.5
    ct.record_change(st, now=T0 + 120, entity="number.off", old=1, new=3, by="user", user_id="u")
    out = ct.summary(st, T0 + 180)
    assert out["state"] == "mixed" and out["manual_changes_24h"] == 1
    assert ct.summary(st, T0 + 9 * D)["verdict"] == "none"


def test_summary_lists_blueprint_instances_and_blocked() -> None:
    st = ct.new_state()
    _act(st, T0)
    inst = {
        TRIM: {"blueprint": "damped_lwt_comfort_trim", "enabled": True, "since": 1,
               "targets": {"number.off"}},
        "automation.room": {"blueprint": "room_temp_climate_start_stop", "enabled": True, "since": 2},
        "automation.trim2": {"blueprint": "damped_lwt_comfort_trim", "enabled": True, "since": 2.5,
                             "targets": {"number.off"}},
        "automation.off": {"blueprint": "learning_phase_guard", "enabled": False, "since": 3},
        "automation.lg": {"blueprint": "learning_phase_guard", "enabled": True, "since": 4},
    }
    out = ct.summary(st, T0 + 60, instances=inst)
    bps = out["blueprints"]
    assert bps[TRIM]["verdict"] == "stabilizing" and bps[TRIM]["reason_verdict"] == "first_48h"
    assert bps["automation.trim2"]["verdict"] == "blocked" and bps["automation.trim2"]["blocked_by"] == [TRIM]
    assert bps["automation.room"]["verdict"] == "waiting"   # #663: runs together with the trim
    assert bps["automation.off"]["verdict"] == "off" and bps["automation.lg"]["verdict"] == "waiting"
    assert bps["automation.lg"]["reason_verdict"] is None
    assert out["blocked"] == ["automation.trim2"]


def test_alert_states_manual_and_hunting() -> None:
    st = ct.new_state()
    states, ctx = ct.alert_states(st, T0)
    assert states == {"blueprint_manual_change": False, "blueprint_hunting": False} and ctx == {}
    _act(st, T0, old=0, new=1)
    ct.record_change(st, now=T0 + 60, entity="number.off", old=1, new=4, by="user", user_id="u")
    ct.record_change(st, now=T0 + 60, entity="number.other", old=1, new=4, by="user", user_id="u")
    states, ctx = ct.alert_states(st, T0 + 120)
    assert states["blueprint_manual_change"] and ctx["blueprint_manual_change"]["new"] == 4
    assert ctx["blueprint_manual_change"]["blueprint"] == "damped_lwt_comfort_trim"
    assert not ct.alert_states(st, T0 + 60 + ct.MANUAL_ALERT_S + 1)[0]["blueprint_manual_change"]
    for i, (o, n) in enumerate(((1, 2), (2, 1), (1, 2), (2, 1))):
        _act(st, T0 + (i + 1) * H, old=o, new=n)
    states, ctx = ct.alert_states(st, T0 + 5 * H)
    assert states["blueprint_hunting"] and ctx["blueprint_hunting"]["count"] == 3



def _inst(bp, enabled=True, since=1, target="climate.hp"):
    return {"blueprint": bp, "enabled": enabled, "since": since, "entry_id": "hp",
            "target": target, "targets": {target}, "target_changed_ts": 100}


def _hold(target="climate.hp"):
    return {"hold": {"entity": target, "changed_ts": 100}}


def test_conflicts_and_holding() -> None:
    assert ct.conflicts("damped_lwt_comfort_trim", "damped_lwt_comfort_trim")
    assert not ct.conflicts("learning_phase_guard", "learning_phase_guard")
    assert ct.conflicts("room_temp_climate_start_stop", "mild_weather_turnover_guard")
    assert not ct.conflicts("damped_lwt_comfort_trim", "mild_weather_turnover_guard")
    assert not ct.conflicts("room_temp_climate_start_stop", "damped_lwt_comfort_trim")
    inst = _inst("mild_weather_turnover_guard")
    assert not ct.holding(inst, None) and not ct.holding(inst, {"last": {"hold": 5, "release": 3}})
    assert ct.holding(inst, _hold())
    assert not ct.holding(inst, _hold("climate.other"))
    assert not ct.holding({**inst, "since": 101}, _hold())


def test_arbitrate_longest_on_keeps_control_and_trim_waits_for_guard() -> None:
    inst = {
        "automation.room2": _inst("room_temp_climate_start_stop", since=50),
        "automation.room": _inst("room_temp_climate_start_stop", since=10),
        "automation.guard": _inst("mild_weather_turnover_guard", since=20, target="switch.hp"),
        TRIM: _inst("damped_lwt_comfort_trim", since=5, target="number.off"),
        "automation.trim_off": _inst("damped_lwt_comfort_trim", enabled=False),
    }
    arb = ct.arbitrate(inst, {"automation.guard": _hold("switch.hp")})
    # #663: the trim no longer blocks start / stop; the oldest start / stop wins the guard.
    assert arb["automation.room"] == {"allowed": True, "blocked_by": [], "reason": ""}
    assert arb["automation.room2"]["blocked_by"] == ["automation.room"]
    assert arb["automation.guard"]["blocked_by"] == ["automation.room"]
    assert arb["automation.trim_off"]["reason"] == "off"
    assert arb[TRIM]["allowed"] is True   # the guard is blocked, start / stop runs heating
    arb = ct.arbitrate(inst, {"automation.room": _hold()})
    assert arb[TRIM] == {"allowed": False, "blocked_by": ["automation.room"], "reason": "deferred"}
    arb = ct.arbitrate({k: v for k, v in inst.items() if "room" not in k},
                       {"automation.guard": _hold("switch.hp")})
    assert arb[TRIM] == {"allowed": False, "blocked_by": ["automation.guard"], "reason": "deferred"}


def test_663_reporter_setup_start_stop_and_trim_no_conflict() -> None:
    """#663 replay: start / stop on first, then the comfort trim: both write."""
    inst = {"automation.room": _inst("room_temp_climate_start_stop", since=10),
            TRIM: _inst("damped_lwt_comfort_trim", since=20, target="number.off")}
    arb = ct.arbitrate(inst, {"automation.room": {"last": {"start": 9, "stop": 1}}})
    assert arb["automation.room"]["allowed"] and arb[TRIM]["allowed"]
    assert ct.to_turn_off(inst, TRIM) == []


def test_to_turn_off_lists_conflicting_enabled_instances() -> None:
    inst = {
        TRIM: _inst("damped_lwt_comfort_trim", target="number.off"),
        "automation.room": _inst("room_temp_climate_start_stop", enabled=False),
        "automation.trim2": _inst("damped_lwt_comfort_trim", target="number.off"),
        "automation.guard": _inst("mild_weather_turnover_guard"),
    }
    assert ct.to_turn_off(inst, "automation.room") == ["automation.guard"]
    assert ct.to_turn_off(inst, "automation.guard") == []
    assert ct.to_turn_off(inst, "automation.unknown") == []
