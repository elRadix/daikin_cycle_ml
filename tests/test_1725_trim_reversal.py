"""Comfort Trim advice waits for the room's response, not an actual actuator."""
from dataclasses import replace
from types import SimpleNamespace as NS

from custom_components.daikin_cycle_ml import native_decisions as nd
from custom_components.daikin_cycle_ml import native_profiles as p
from custom_components.daikin_cycle_ml import native_runtime as nr
from custom_components.daikin_cycle_ml.engine import trim_advice_cooldown as cd
from tests.test_1086_nc4_plan import FRAME
from tests.test_1086_profiles import native

NOW = 100_000.
SCOPE = "scope-one"
TRIM = native(p.TRIM, target_temp=20.5, deadband=0.3, cooldown_hours=0.5)


def decide(room: float, when: float, item=TRIM, *, previous=None, scope=SCOPE, frame=None, **kwargs):
    frame = frame or replace(FRAME, room_c=room, observed=when)
    defaults = dict(blocked=frozenset(), advice={"room": "keep_native"}, auto={}, day={}, water={},
                    hybrid={}, curve=(), joint_reason="joint_model_unverified")
    return nd.review(frame, when, (item,), **(defaults | kwargs),
                     trim_scope=scope, previous_trim=previous)


def remember(result, when=NOW, *, previous=None, scope=SCOPE, observed=None, auto=None):
    return cd.remember(previous, scope, when, when if observed is None else observed, result, auto or {})


def test_comfort_trim_does_not_reverse_after_23_minutes():
    first = decide(20.0, NOW)
    assert first["decisions"][p.TRIM] == "room_cold"
    prior = remember(first)
    assert prior == cd.Advice(SCOPE, "room_cold", 20.5, NOW, NOW)
    second = decide(20.82, NOW + 23 * 60, previous=prior)
    assert second["decisions"][p.TRIM] == "trim_reverse_wait"
    assert second["priority"] == "keep_native"
    assert "step_k" not in second["trim"]
    assert second["trim"]["reverse_until"] == NOW + 3600
    assert remember(second, NOW + 23 * 60, previous=prior) == prior
    assert decide(20.82, NOW + 3599, previous=prior)["decisions"][p.TRIM] == "trim_reverse_wait"
    released = decide(20.82, NOW + 3600, previous=prior)
    assert released["decisions"][p.TRIM] == "room_warm"
    reversed_prior = remember(released, NOW + 3600, previous=prior)
    assert reversed_prior == cd.Advice(SCOPE, "room_warm", 20.5, NOW + 3600, NOW + 3600)
    assert decide(20.0, NOW + 3601, previous=reversed_prior)["decisions"][p.TRIM] == "trim_reverse_wait"
    three_hours = native(p.TRIM, target_temp=20.5, deadband=0.3, cooldown_hours=3)
    assert decide(20.82, NOW + 6 * 3600 - 1, three_hours, previous=prior)["decisions"][p.TRIM] == "trim_reverse_wait"
    assert decide(20.82, NOW + 6 * 3600, three_hours, previous=prior)["decisions"][p.TRIM] == "room_warm"


def test_repeated_and_neutral_advice_do_not_restart_the_window():
    prior = remember(decide(20., NOW))
    same = decide(20., NOW + 100, previous=prior)
    assert remember(same, NOW + 100, previous=prior) == prior
    neutral = decide(20.5, NOW + 200, previous=prior)
    assert neutral["decisions"][p.TRIM] == "inside_deadband"
    assert remember(neutral, NOW + 200, previous=prior) == prior
    for changes, reason in (({"defrost": True}, "defrost"), ({"manual": True}, "protected_or_stale"),
                            ({"learning": True}, "learning"), ({"protections_clear": False}, "protected_or_stale")):
        frame = replace(FRAME, room_c=20.82, observed=NOW + 300, **changes)
        protected = decide(20.82, NOW + 300, previous=prior, frame=frame)
        assert protected["decisions"][p.TRIM] == reason
        assert remember(protected, NOW + 300, previous=prior) == prior
    # Another prior controller must still have priority.
    blocked = decide(20.82, NOW + 400, previous=prior, blocked={TRIM.instance})
    assert blocked["decisions"][p.TRIM] == "existing_owner"


def test_changed_target_and_scope_reset_but_not_ask_or_act():
    prior = remember(decide(20., NOW))
    when = NOW + 120
    target = native(p.TRIM, target_temp=20., deadband=.3, cooldown_hours=.5)
    moved = decide(20.82, when, target, previous=prior)
    assert moved["decisions"][p.TRIM] == "room_warm"
    assert remember(moved, when, previous=prior).target == 20.
    # A real target change while within the new band also invalidates old advice.
    neutral = decide(20., when, target, previous=prior)
    assert remember(neutral, when, previous=prior) is None
    other = decide(20.82, when, previous=prior, scope="other")
    assert other["decisions"][p.TRIM] == "room_warm"
    assert remember(other, when, previous=prior, scope="other").scope == "other"
    for profile in ({"mode": "ask", "effective": "advise"}, {"mode": "act", "effective": "advise"},
                    {"mode": "off", "effective": "off"}, {"mode": "advise", "effective": "off"},
                    {"mode": "advise", "effective": "advise", "scope": 1},
                    {"mode": "advise", "effective": "advise", "scope": ""}):
        profile.setdefault("scope", SCOPE)
        scope = cd.advice_scope(profile)
        assert scope is None
        assert decide(20.82, when, previous=prior, scope=scope)["decisions"][p.TRIM] == "room_warm"
        assert remember(other, when, previous=prior, scope=scope) is None
    assert cd.advice_scope(dict(mode="advise", effective="advise", scope=SCOPE)) == SCOPE
    # A new runtime/restart has no prior, rather than borrowing a stale log record.
    assert decide(20.82, when)["decisions"][p.TRIM] == "room_warm"


def test_future_or_invalid_history_and_actual_limit_do_not_hold():
    prior = remember(decide(20., NOW))
    future = replace(prior, issued=NOW + 1000)
    assert decide(20.82, NOW + 100, previous=future)["decisions"][p.TRIM] == "room_warm"
    invalid = replace(prior, observed=float("nan"))
    assert cd.prior_in_scope(invalid, SCOPE, NOW + 100, NOW + 100) is None
    impossible = replace(prior, observed=NOW + 1)
    assert cd.prior_in_scope(impossible, SCOPE, NOW + 100, NOW + 100) is None
    assert cd.prior_in_scope(prior, SCOPE, NOW + 100, NOW - 1) is None
    assert cd.prior_in_scope(prior, SCOPE, NOW + 100, float("nan")) is None
    assert cd.wait_until(prior, SCOPE, 20.5, "room_warm", 0, NOW + 100, NOW + 100) is None
    assert cd.wait_until(prior, SCOPE, 20.5, "room_warm", float("nan"), NOW + 100, NOW + 100) is None
    assert cd.wait_until(prior, SCOPE, 20.5, "room_warm", 13, NOW + 100, NOW + 100) is None
    # A water-limit explanation says change nothing, not that a step was advised.
    at_limit = decide(20., NOW, auto={"lw_setpoint_c": 90})
    assert remember(at_limit, auto={"lw_setpoint_c": 90}) is None
    opposite_limit = decide(20.82, NOW + 120, previous=prior, auto={"lw_setpoint_c": 5})
    assert opposite_limit["decisions"][p.TRIM] == "room_warm"
    assert remember(opposite_limit, NOW + 120, previous=prior, auto={"lw_setpoint_c": 5}) == prior
    not_published = dict(at_limit, priority="other")
    assert remember(not_published) is None
    no_target = dict(at_limit, trim={"target_c": None})
    assert remember(no_target) is None
    assert remember(dict(at_limit, trim={"target_c": "bad"})) is None
    assert remember(at_limit, NOW + 121, observed=NOW) is None
    assert remember(at_limit, NOW, observed=NOW + 1) is None
    assert remember(at_limit, NOW + 200, observed=0, previous=prior) == prior
    assert remember(at_limit, NOW + 200, observed=float("nan"), previous=prior) == prior


def test_runtime_evaluate_uses_guard_only_for_explicit_scope(monkeypatch):
    """The actual evaluator supplies candidate context, but never commits from a Settings preview."""
    now = [NOW]
    room = [20.]
    coordinator = NS(data=NS(last_sample_ts=NOW), day_plan={"now": NOW}, energy_setup={})
    runtime = NS(entry=NS(entry_id=FRAME.entry), tracker=NS(coordinator=coordinator, state={"changes": []},
        blocked=lambda: ()), transfer=None, hass=NS(), _trim_advice=None, _trim_advice_pending=None)
    monkeypatch.setattr(nr.time, "time", lambda: now[0])
    from custom_components.daikin_cycle_ml import plan_builder
    monkeypatch.setattr(plan_builder, "_joint_heat_reason", lambda *_: "draw_profile_unverified")
    monkeypatch.setattr(nr, "opportunities", lambda *_args, **_kw: {})
    monkeypatch.setattr(nr, "room_learned", lambda *_: FRAME.learned)
    monkeypatch.setattr(nr, "room_setpoint", lambda *_: 20.5)
    monkeypatch.setattr(nr.profiles, "curve_values", lambda *_: ())

    def evaluate(*, scope=SCOPE, capture=False):
        coordinator.data.last_sample_ts = now[0]
        cycle = NS(attributes={"automation": {"room_c": room[0], "outdoor_c": 12., "running": True, "run_min":90,
            "defrost": False, "curve_learning": False, "safe_to_adjust": True, "heating": True}},
            last_updated=NS(timestamp=lambda: now[0]))
        return nr.NativeRuntime.evaluate(runtime, {}, cycle, (TRIM,), native=True,
            trim_scope=scope, capture_trim=capture)["advisory"]["coordination"]

    first = evaluate(capture=True)
    assert first["decisions"][p.TRIM] == "room_cold"
    assert runtime._trim_advice is None  # pending publication, not authority
    runtime._trim_advice = runtime._trim_advice_pending
    now[0] += 23 * 60
    room[0] = 20.82
    assert evaluate()["decisions"][p.TRIM] == "trim_reverse_wait"
    assert evaluate(scope=None)["decisions"][p.TRIM] == "room_warm"
    assert runtime._trim_advice_pending.direction == "room_cold"
    assert evaluate(capture=True)["decisions"][p.TRIM] == "trim_reverse_wait"
    assert runtime._trim_advice_pending == runtime._trim_advice
