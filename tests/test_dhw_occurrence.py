"""DHW use, count and timing must remain separate from control authority."""
import datetime as dt
import json
from zoneinfo import ZoneInfo

from custom_components.daikin_cycle_ml.engine import dhw_forecast_evidence as evidence
from custom_components.daikin_cycle_ml.engine import dhw_learning as v
from tests.test_dhw_prospective_evidence import DAY, OTHER, _paired_report, save, stamp

TARGET = DAY + v.ONE
UTC = dt.UTC


def _weekly(*counts):
    return {TARGET - dt.timedelta(weeks=i): [(420 + 25 * n, 2.) for n in range(k)]
            for i, k in enumerate(counts, 1)}


def _freeze(history):
    return save(fitted=_paired_report(pair_labels=list(map(str, history))), actual=history)


def test_hurdle_counts_quiet_but_never_missing_or_future():
    assert v.occurrence(TARGET, _weekly(2, 1), UTC, []) is None
    quiet = v.occurrence(TARGET, _weekly(0, 0, 0), UTC, [])
    assert quiet == v.Outlook(.125, .125, [])
    assert v.occurrence(TARGET, _weekly(0, 0, 1), UTC, []) == v.Outlook(.375, .375, [])
    history = _weekly(0, 0, 2, 2)
    prediction = v.occurrence(TARGET, history, UTC, [])
    assert prediction == v.Outlook(.5, 1., [(420, 2., .5), (445, 2., .5)])
    extra = {TARGET: [(120, 10.)], TARGET + v.ONE: [], TARGET - 57 * v.ONE: [],
             TARGET - v.ONE: [], TARGET - 2 * v.ONE: []}
    assert v.occurrence(TARGET, history | extra, UTC, []) == prediction
    assert v.occurrence(TARGET, _weekly(0, 1, 33), UTC, []) is None
    assert v.occurrence(TARGET, history, UTC, [(1, 2., .1)] * 33) is None


def test_timing_tolerance_and_distinct_draws():
    assert v._assign_draws([420., 480.], [(470, 1.), (525, 1.)], tolerance=30) == {0: 1}
    history = {d: [(470, 1.), (525, 1.)] for d in _weekly(1, 1, 1)}
    anchors = [(420, 1., .8), (480, 1., .9)]
    result = v.occurrence(TARGET, history, UTC, anchors)
    assert result.events == [(480, 1., 1.), (525, 1., 1.)]
    spread = _weekly(1, 1, 1, 2)
    assert len(v.occurrence(TARGET, spread, UTC, [(420, 1., .8), (445, 1., .9)]).events) == 1
    assert len(v.occurrence(TARGET, _weekly(2, 2, 2), UTC, anchors[:1]).events) == 2


def test_impossible_civil_time_and_duplicate_minutes():
    zone = ZoneInfo("Europe/Brussels")
    for day, expected in ((dt.date(2026, 3, 29), []), (dt.date(2026, 10, 25), [(140, 2., 1.)])):
        history = {day - dt.timedelta(weeks=i): [(140, 1.), (140, 1.)] for i in range(1, 5)}
        assert v.occurrence(day, history, zone, []).events == expected


def test_historical_pair_denominators_and_no_change_to_control():
    history = {TARGET - i * v.ONE: [(480, 2.)] for i in range(1, 15)}
    before = v.learn(history, TARGET)
    shadow = v.window_shadow(history, TARGET, UTC)
    counts = shadow["occurrence"]
    assert counts["days"] + counts["unavailable"] == shadow["scores"]["aligned"]["days"]
    assert counts["unavailable"] > 0
    assert counts["events"]["draws"] == counts["aligned"]["draws"] == counts["days"]
    assert v.learn(history, TARGET) == before
    assert v.count_metrics([])["brier"] is None


def test_count_only_trains_on_eligible_unconfounded_days():
    history = _weekly(1, 1, 1)
    original = _freeze(history)["rows"][0]["count_forecast"]
    extra = {TARGET - dt.timedelta(weeks=i): [(450, 3.)] for i in range(4, 9)}
    assert save(fitted=_paired_report(pair_labels=list(map(str, history))),
                actual=history | extra)["rows"][0]["count_forecast"] == original
    report = _paired_report(pair_labels=list(map(str, history | extra)),
                            policy_outcomes=dict.fromkeys(map(str, extra), "confounded"))
    tested = save(fitted=report, actual=history | extra)
    assert tested["rows"][0]["count_forecast"] == original
    assert "count_forecast" not in _freeze(_weekly(1, 1))["rows"][0]


def test_zero_freezes_then_scores_once_no_promotion():
    state = _freeze(_weekly(0, 0, 0))
    row = state["rows"][0]
    assert row["count_forecast"] == [.125, .125, []]
    assert evidence.summarize(state, as_of=stamp())["occurrence_shadow"]["next_day"] == {
        "probability": .125, "expected": .125, "scheduled": 0}
    assert evidence.summarize(state, as_of=row["start"])["occurrence_shadow"]["next_day"] is None
    frozen = evidence.restore(json.loads(json.dumps(state)))
    assert save(frozen, now=stamp(hour=18), fitted=_paired_report(), actual=_weekly(3, 3, 3)) == state
    assert "count_forecast" not in evidence.observe(frozen, OTHER)["rows"][0]
    draft = {**state, "rows": [{**row, "status": "draft"}]}
    assert "count_forecast" not in evidence.expire_drafts(draft, row["start"])["rows"][0]
    due = row["end"] + evidence.balance.MAX_PERIOD_S
    actual = {TARGET: [(525, 1.)]}
    labels = {"pair_labels": [str(TARGET)], "observation_cutoff": due}
    assert save(frozen, now=due, actual=actual, fitted={**labels, "observation_cutoff": due-1}) == frozen
    mature = save(frozen, now=due, actual=actual, fitted=labels)
    assert "count_forecast" not in mature["rows"][0]
    assert mature == evidence.restore(json.loads(json.dumps(mature)))
    summary = evidence.summarize(mature, as_of=due)
    result = summary["occurrence_shadow"]
    assert result["days"] == result["active_days"] == result["events"]["draws"] == 1
    assert result["predicted_active_days"] == result["events"]["hits"] == 0
    assert result["scheduled_count_mae"] == 1 and result["expected_count_mae"] == .875
    assert result["brier"] == .7656
    assert not summary["adaptive_promotion_ready"] and summary["adaptive_days"] == 0
    assert evidence.summarize(mature, as_of=due-1)["occurrence_shadow"]["days"] == 0
    for report, observations in (({}, actual), (labels, {}), ({**labels, "policy_outcomes": {
            str(TARGET): "confounded"}}, actual)):
        other = save(frozen, now=due, actual=observations, fitted=report)
        assert evidence.summarize(other, as_of=due)["occurrence_shadow"]["days"] == 0
    for key, original, broken in (("count_result", mature, [.5, 1., [1, 2, 1, 1.]]),
                                  ("count_forecast", frozen, [.2, 0., []]),
                                  ("count_forecast", frozen, [.2, .5, [[1440, 3., 1.]]])):
        corrupt = json.loads(json.dumps(original))
        corrupt["rows"][0][key] = broken
        repaired = evidence.restore(corrupt)
        assert repaired["rows"] == [{k:v for k,v in original["rows"][0].items() if k != key}]


def test_optional_failure_preserves_the_original_pair(monkeypatch):
    hist = _weekly(1, 1, 1)
    before = save(fitted=_paired_report(), actual=hist)
    def broken(*args):
        raise RuntimeError("count unavailable")
    monkeypatch.setattr(v, "occurrence", broken)
    assert _freeze(hist) == before
    monkeypatch.setattr(v, "occurrence", lambda *_: v.Outlook(float("nan"), 1., []))
    assert _freeze(hist) == before


def test_preserve_supported_routines_on_variable_days_without_inventing_extra_draws():
    anchors = [(420, 1., .8), (445, 1., .8)]
    history = _weekly(1, 1, 1, 2, 2)
    assert len(v.occurrence(TARGET, history, UTC, anchors).events) == 2
    # Mutually exclusive routines never require a two-draw day.
    alternating = _weekly(1, 1, 1, 1)
    for d in list(alternating)[:2]:
        alternating[d] = [(530, 2.)]
    choice = v.occurrence(TARGET, alternating, UTC, [(420, 1., .5), (530, 1., .5)])
    assert len(choice.events) == 1
