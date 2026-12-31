"""Prospective clean-policy evidence and room timing advice never authorize hardware."""
from __future__ import annotations

import datetime as dt

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_forecast_evidence as evidence
from custom_components.daikin_cycle_ml.engine import dhw_learning as learning
from custom_components.daikin_cycle_ml.engine import dhw_room_advice as room


def stamp(day: dt.date, hour: int = 0) -> float:
    return dt.datetime.combine(day, dt.time(hour), dt.UTC).timestamp()


def report(day: dt.date, **extra):
    incumbent = [(600, 1., 1.)]
    baseline = [(900, 2., 1.)]
    adaptive = [(600, 1., 1.)]
    return {"date": day.isoformat(), "days": 14, "adaptive": True, "reserve_kwh": 2.,
            "week": [incumbent] * 7, "observation_cutoff": stamp(day, 1),
            "prospective_adaptive_pair": {"baseline": baseline, "adaptive": adaptive}, **extra}


def score_days(days: int, *, confounded: bool = False, promote: bool = True):
    state = evidence.restore(None)
    source = "a" * 64
    day = dt.date(2026, 1, 1)
    actual = {}
    labels = []
    outcomes = {}
    for i in range(days + 1):
        today = day + dt.timedelta(days=i)
        now = stamp(today, 1)
        if i:
            actual[today] = [(600, 1.)]
            labels.append(today.isoformat())
            outcomes[today.isoformat()] = "confounded" if confounded else "clean"
        r = report(today, pair_labels=labels, policy_outcomes=outcomes)
        if not promote:
            r.pop("prospective_adaptive_pair")
        state = evidence.update(state, now=now, zone=dt.UTC, source=source, report=r, observations=actual)
        state = evidence.restore(state)
    # Complete the full maturation horizon without retroactively issuing earlier predictions.
    today = day + dt.timedelta(days=days + 4)
    state = evidence.update(state, now=stamp(today, 1), zone=dt.UTC, source=source,
        report=report(today, pair_labels=labels, policy_outcomes=outcomes), observations=actual)
    return evidence.summarize(evidence.restore(state), as_of=stamp(today, 1))


@pytest.mark.parametrize(("days", "confounded", "promote", "expected"), [
    (6, False, True, False), (7, False, True, True), (8, True, True, False), (12, False, False, False),
])
def test_adaptive_steering_needs_mature_clean_comparisons(days, confounded, promote, expected):
    summary = score_days(days, confounded=confounded, promote=promote)
    assert summary["adaptive_promotion_ready"] is expected
    assert summary["current_epoch"]["days"] >= days  # physical forecast scores are retained


def test_source_switch_cannot_reuse_prospective_control_evidence():
    source = "a" * 64
    today = dt.date(2026, 1, 1)
    state = evidence.update(evidence.restore(None), now=stamp(today, 1), zone=dt.UTC,
                            source=source, report=report(today), observations={})
    assert "adaptive_forecasts" in state["rows"][0]
    state = evidence.observe(state, "b" * 64, stamp(today, 2))
    assert "adaptive_forecasts" not in state["rows"][0]
    assert not evidence.summarize(state)["adaptive_promotion_ready"]


def test_prospective_adaptive_pair_is_same_history_and_future_day():
    today = dt.date(2026, 1, 20)
    history = {today - dt.timedelta(days=i): [(600, 1.)] for i in range(1, 15)}
    replay = learning.Replay(dt.UTC)
    learning.learn(history, today, replay)
    pair = replay.next_adaptive_pair
    tomorrow = today + dt.timedelta(days=1)
    assert pair == {"baseline": learning.civil_forecast(learning.baseline(tomorrow, replay.prior), tomorrow, dt.UTC),
                    "adaptive": learning.civil_forecast(learning.adaptive(tomorrow, replay.prior)[0], tomorrow, dt.UTC)}


@pytest.mark.parametrize(("count", "ready", "lead", "expected"), [
    (2, "07:00", 30, "insufficient_room_evidence"),
    (3, None, 30, "no_protected_window"),
    (3, "07:00", 30, "room_safe"),
    (3, "07:00", 0, "no_protected_window"),
])
def test_room_advice_uses_observations_and_protects_warm_up(count, ready, lead, expected):
    today = dt.date(2026, 1, 1)
    original = {"ts": stamp(today, 12), "why": None, "cost": 3.}
    cheap = {"ts": stamp(today, 5), "why": None, "cost": 1.}
    safe = {"ts": stamp(today, 9), "why": None, "cost": 2.}
    rows = [cheap, safe]
    before = [dict(row) for row in rows]
    response = room.recommend(rows, original, cheap, 1., room={"runs": [
        {"status": "recovered", "loss_k": .4, "recovery_min": 60} for _ in range(count)]},
        night={"ready": ready, "lead_min": lead}, zone=dt.UTC,
        hygiene={"legionella": {"status": "off", "last_hot_ts": stamp(today)-3600, "scheduled": {"enabled": 0}}},
        pick=lambda candidates, _: min(candidates, key=lambda x: x["cost"], default=None))
    assert response["mode"] == "advice" and response["status"] == expected
    assert rows == before  # native candidates and schedule are untouched
    if expected == "room_safe":
        assert response["recommended_ts"] == safe["ts"]

def test_room_advice_never_suggests_unknown_disinfection():
    today = dt.date(2026, 1, 1)
    usual = {"ts": stamp(today, 12), "why": None}
    result = room.recommend([], usual, None, 1., room={"runs": [
        {"status": "recovered", "loss_k": .4, "recovery_min": 60} for _ in range(3)]},
        night={"ready": "07:00", "lead_min": 30}, zone=dt.UTC, hygiene={},
        pick=lambda *_: None)
    assert result["status"] == "disinfection_guard" and result["recommended_ts"] is None

@pytest.mark.parametrize("extra_unowned", [False, True])
async def test_actual_learning_only_qualifies_wholly_attributed_control_day(hass, monkeypatch, extra_unowned):
    """The actual HA learning report must withhold mixed-owner days."""
    import time
    from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
    from custom_components.daikin_cycle_ml.engine import dhw_tank as physical
    from tests.test_574_blueprint_support import _setup
    from tests.test_651_dhw_profile import _day

    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    tank = entry.runtime_data.dhw_tank
    monkeypatch.setattr(tank, "tank_entity", lambda: "sensor.tank_test")
    now = time.time()
    today = dt.datetime.fromtimestamp(now, dt.UTC).date()
    midnight = stamp(today)
    selected = midnight - 8 * 86400
    day = dt.datetime.fromtimestamp(selected, dt.UTC).date().isoformat()
    samples = [(ts, temp, f | physical.OBSERVED |
                (physical.HEATING if extra_unowned and selected + 12 * 3600 <= ts < selected + 12 * 3600 + 600 else 0))
               for i in range(14, 0, -1) for ts, temp, f in _day(midnight - i * 86400, [(7., 4.), (19., 3.)])]
    await ds.insert(tank._conn(), samples)
    # A confirmed automatic run was observed at 02:00, with a successful
    # independently confirmed return. No such receipt exists for the noon run.
    await tank.follow._save(policy_outcomes={day: "clean"}, policy_marks=[{
        "at": selected + 3 * 3600 + 60, "run": selected + 2 * 3600,
        "heat_start": selected + 2 * 3600, "outcome": "clean"}])
    rows = physical.observed_reheats(samples, selected, selected + 86400 - 1)
    labels = [r["control_outcome"] for r in tank.follow.label_reheats(rows)]
    assert labels == (["confirmed_automatic", "unattributed"] if extra_unowned else ["confirmed_automatic"])
    reports = []
    original = tank._observe_forecast_source

    async def capture(*args, **kwargs):
        if len(args) > 2 and isinstance(args[2], dict):
            reports.append(args[2])
        return await original(*args, **kwargs)

    monkeypatch.setattr(tank, "_observe_forecast_source", capture)
    await tank.async_learn(now)
    assert tank.profile["days"] >= 7 and tank.learner.report and reports
    outcome = reports[-1]["policy_outcomes"].get(day)
    assert outcome == ("unattributed" if extra_unowned else "clean")


def test_day_qualification_retains_card_limit_and_rejects_ambiguous_or_missing_activity():
    from custom_components.daikin_cycle_ml.dhw_follow import Follow
    from custom_components.daikin_cycle_ml.engine import dhw_tank as physical
    from homeassistant.util import dt as dt_util

    follow = Follow(None)
    day = dt.date(2026, 1, 1)
    start = dt_util.as_utc(dt.datetime.combine(day, dt.time(12), dt_util.get_default_time_zone())).timestamp()
    name = day.isoformat()
    later = (day + dt.timedelta(days=1)).isoformat()
    follow.state = {"policy_outcomes": {name: "clean", later: "confounded"}, "policy_marks": [
        {"at": start + 120, "run": start, "heat_start": start, "outcome": "clean"}]}
    samples = [(start + i * 3600, 50., physical.OBSERVED | physical.HEATING) for i in range(8)]
    rows = physical.observed_reheats(samples, start, start + 8 * 3600, all_events=True)
    assert len(rows) == 8
    assert physical.observed_reheats(samples, start, start + 8 * 3600) == rows[-6:]
    assert follow.policy_outcomes(rows[:1]) == {name: "clean", later: "confounded"}
    assert follow.policy_outcomes([]) == {name: "unattributed", later: "confounded"}
    assert follow.policy_outcomes(rows) == {name: "unattributed", later: "confounded"}
    crossing = {"first_ts": start, "last_ts": start + 86400, "auxiliary": False}
    assert follow.policy_outcomes([rows[0], crossing]) == {name: "unattributed", later: "confounded"}


def test_late_reconciliation_and_rollback_cannot_qualify():
    source = "a" * 64
    day = dt.date(2026, 1, 1)
    target = day + dt.timedelta(days=1)
    state = evidence.update(evidence.restore(None), now=stamp(day, 1), zone=dt.UTC,
                            source=source, report=report(day), observations={})
    later = day + dt.timedelta(days=9)
    scored = stamp(later, 2)
    result = evidence.update(state, now=scored, zone=dt.UTC, source=source,
                             report=report(later, pair_labels=[target.isoformat()],
                                           policy_outcomes={target.isoformat(): "clean"}),
                             observations={target: [(600, 1.)]})
    row = result["rows"][0]
    assert evidence.summarize(result, as_of=scored)["adaptive_days"] == 1
    assert evidence.summarize(result, as_of=scored - 1)["adaptive_days"] == 0
    assert evidence.summarize(result, as_of=scored + 57 * 86400)["adaptive_days"] == 0
    for invalid in ({"adaptive_cutoff": row["end"]}, {"adaptive_scored_at": None},
                    {"adaptive_cutoff": scored + 1}, {"adaptive": False}):
        assert not evidence._eligible({**row, **invalid}, scored)
    for invalid in ({"policy_outcome": "manual"}, {"policy_outcome": "confounded"},
                    {"adaptive_scores": {}}, {"adaptive_forecasts": {}}):
        assert not evidence.restore({**result, "rows": [{**row, **invalid}]})["rows"]


def test_forecast_pair_must_match_the_actual_incumbent():
    today = dt.date(2026, 1, 1)
    for key in ("adaptive", "baseline"):
        r = report(today, adaptive=key == "adaptive")
        r["prospective_adaptive_pair"][key] = []
        state = evidence.update(evidence.restore(None), now=stamp(today, 1), zone=dt.UTC,
                                source="a" * 64, report=r, observations={})
        assert "adaptive_forecasts" not in state["rows"][0]


def test_changed_probe_on_same_route_cannot_inherit_control_scores():
    day = dt.date(2026, 1, 1)
    target = day + dt.timedelta(days=1)
    later = day + dt.timedelta(days=10)
    now = stamp(later, 2)
    src = "a" * 64
    state = evidence.update(evidence.restore(None), now=stamp(day, 1), zone=dt.UTC,
                            source=src, report=report(day), observations={}, probe="b" * 64)
    state = evidence.update(state, now=now, zone=dt.UTC, source=src,
                            report=report(later, pair_labels=[target.isoformat()],
                                          policy_outcomes={target.isoformat(): "clean"}),
                            observations={target: [(600, 1.)]}, probe="b" * 64)
    assert evidence.summarize(state, as_of=now)["adaptive_days"] == 1
    swapped = evidence.observe(state, src, now, probe="c" * 64)
    assert swapped["generation"] == state["generation"]
    assert evidence.summarize(swapped, as_of=now)["adaptive_days"] == 0


@pytest.mark.parametrize("ready", ["bad", "25:61", "07:00"])
def test_room_advice_rejects_bad_window_or_overlapping_hygiene(ready, monkeypatch):
    today = dt.date(2026, 1, 1)
    original = {"ts": stamp(today, 12), "why": None}
    guarded = {"ts": stamp(today, 4), "why": None}
    monkeypatch.setattr(room.dhw_comfort, "hygiene_clear", lambda _, start, *a: start == original["ts"])
    result = room.recommend([guarded], original, guarded, 1.,
        room={"runs": [{}] + [{"status": "recovered", "loss_k": .4, "recovery_min": 60}] * 3},
        night={"ready": ready, "lead_min": 30}, zone=dt.UTC, hygiene={}, pick=lambda *_: None)
    assert result["recommended_ts"] == (original["ts"] if ready == "07:00" else None)


def test_room_recommendation_is_separate_from_the_existing_move():
    from tests.test_1581_best_time import plan
    original = plan()
    result = plan(room_advice=lambda *_: {"status": "comfort_conflict"})
    assert result["compare"].pop("room_advice") == {"status": "comfort_conflict"}
    assert original == result


@pytest.mark.parametrize("switch", [False, True])
async def test_adaptive_reserve_is_revoked_on_rebind_during_advice(hass, monkeypatch, switch):
    from tests.test_574_blueprint_support import _setup
    from tests.test_651_dhw_profile import _day
    from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
    from custom_components.daikin_cycle_ml.engine.dhw_tank import OBSERVED
    import time

    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    tank = entry.runtime_data.dhw_tank
    now = time.time()
    today = dt.datetime.fromtimestamp(now, dt.UTC).date()
    selected = ["sensor.original"]
    monkeypatch.setattr(tank, "tank_entity", lambda: selected[0])
    samples = [(ts, temp, flag | OBSERVED) for i in range(35, 0, -1)
               for ts, temp, flag in _day(stamp(today) - i * 86400, [(7 + [-.35, 0, .35][i % 3], 4), (19., 3.)])]
    await ds.insert(tank._conn(), samples)
    # Exercise the integration boundary using prequalified evidence. The journal
    # itself is tested above using real frozen and matured pairs.
    summarize = evidence.summarize
    monkeypatch.setattr(evidence, "summarize", lambda *a, **k: {
        **summarize(*a, **k), "adaptive_promotion_ready": True})
    original = tank.async_advise
    async def delayed(*args):
        advice = await original(*args)
        if switch:
            selected[0] = "sensor.replacement"
        return advice
    monkeypatch.setattr(tank, "async_advise", delayed)
    # Establish the journal before seeding last cycle's reserve. The first
    # source observation also clears the cache and would mask a stale plan.
    assert await tank._observe_forecast_source(now, selected[0])
    tank.profile = {"adaptive_reserve_kwh": 2.}
    tank.follow.days["prior"] = (now, [])
    await tank.async_learn(now)
    assert "prior" not in tank.follow.days
    assert tank.learner.report["adaptive"]
    assert ("adaptive_reserve_kwh" in tank.profile) is not switch
