"""Shadow timing changes only the independent forecast comparison (#1987)."""
import datetime as dt
import json
from zoneinfo import ZoneInfo

from custom_components.daikin_cycle_ml.engine import dhw_forecast_evidence as evidence
from custom_components.daikin_cycle_ml.engine import dhw_learning as learning
from tests.test_dhw_prospective_evidence import DAY, OTHER, _paired_report, save, stamp

ONE = dt.timedelta(days=1)


def test_timing_tolerates_jitter_and_matches_distinct_draws():
    # The median at 420 misses a late draw. A shift to 430 covers both
    # extremes without borrowing an observation from the next shower.
    history = {DAY - 7 * i * ONE: [(minute, 2.), (520, 3.)] for i, minute in enumerate(
        (400, 420, 420, 460, 420), 1)}
    history[DAY - 42 * ONE] = []
    anchors = [(420, 2., .9), (520, 2., .8)]
    predicted = learning.aligned(DAY, history, anchors)
    assert predicted == [(430, 2.5, 5/6), (520, 2.5, 5/6)]
    assert learning.match(anchors, [(460, 1.), (520, 4.)])[0][:3] == (2, 2, 1)
    assert learning.match(predicted, [(460, 1.), (520, 4.)])[0] == (2, 2, 2, 0.)
    assert learning.aligned(DAY, history | {DAY: [(970, 200.)], DAY + ONE: [],
                                          DAY - 57 * ONE: [(480, 200.)]}, anchors) == predicted
    assert learning.aligned(DAY, dict(reversed(list(history.items()))), anchors) == predicted


def test_timing_bounds_quiet_days_and_duplicate_centers():
    history = {DAY - 7 * i * ONE: [(60, 2.)] for i in range(1, 4)}
    # One observation on a day can only support one of two nearby anchors.
    assert len(learning.aligned(DAY, history, [(50, 1., 1.), (70, 1., 1.)])) == 1
    assert len(learning.aligned(DAY, history, [(60, 1., 1.)] * 3)) == 1
    assert not learning.aligned(DAY, history, [(480, 1., .7)])
    assert not learning.aligned(DAY, {}, [])
    assert not learning.aligned(DAY, history, [(60, 1., 1.)] * 33)
    assert not learning.aligned(DAY, {DAY - ONE: [(60, 1.)] * 33}, [(60, 1., 1.)])
    assert not learning.aligned(DAY, {DAY - i * ONE: [(60, 1.)] * 32 for i in range(1, 20)}, [])
    assert learning.aligned(DAY, history | {DAY-7*i*ONE: [] for i in range(4, 8)},
                            [(60, 2., .6)]) == [(60, 2., 3/7)]


def test_comparison_is_frozen_matured_and_separate_from_promotion():
    target = DAY + ONE
    history = {DAY - i * ONE: [(470, 1.)] for i in range(1, 10)}
    state = save(fitted=_paired_report(), actual=history | {DAY: [], target: [(430, 100.)]})
    row = state["rows"][0]
    assert row["aligned_forecast"] == [[460, 1., 1.]]
    assert row["pair_forecasts"]["candidate"] == [[430, 3., .9]]
    assert row["forecast"] == [[420, 2., .8]]
    frozen = evidence.restore(json.loads(json.dumps(state)))
    assert save(frozen, now=stamp(hour=18), fitted=_paired_report(), actual={}) == state
    assert "aligned_forecast" not in evidence.observe(frozen, OTHER)["rows"][0]
    draft = {**state, "rows": [{**row, "status": "draft"}]}
    assert "aligned_forecast" not in evidence.expire_drafts(draft, row["start"])["rows"][0]
    due = row["end"] + evidence.balance.MAX_PERIOD_S
    actual = {target: [(470, 1.)]}
    labels = {"pair_labels": [str(target)], "observation_cutoff": due}
    assert save(frozen, now=due, actual=actual, fitted={**labels, "observation_cutoff": due-1}) == frozen
    mature = save(frozen, now=due, actual=actual, fitted=labels)
    assert "aligned_forecast" not in mature["rows"][0]
    restored = evidence.restore(json.loads(json.dumps(mature)))
    assert restored == mature
    result = evidence.summarize(restored, as_of=due)
    assert result["timing_shadow"]["aligned"]["hits"] == 1
    assert result["timing_shadow"]["ordered"]["hits"] == 0
    assert result["adaptive_promotion_ready"] is False
    assert result["adaptive_days"] == 0
    assert evidence.summarize(restored, as_of=due-1)["timing_shadow"]["days"] == 0
    assert evidence.summarize(evidence.observe(restored, OTHER), as_of=due)["timing_shadow"]["days"] == 0
    for report, observations in (({}, actual), (labels, {}), ({**labels, "policy_outcomes": {
            str(target): "confounded"}}, actual)):
        other = save(frozen, now=due, actual=observations, fitted=report)
        assert evidence.summarize(other, as_of=due)["timing_shadow"]["days"] == 0
    for key, original, broken in (("aligned_score", mature, [1, 2, 1, 1.]),
                                  ("aligned_forecast", frozen, [[1440, 3., 1.]]),
                                  ("aligned_forecast", frozen, [[300, 3., 1.], [300, 1., 1.]])):
        corrupt = json.loads(json.dumps(original))
        corrupt["rows"][0][key] = broken
        repaired = evidence.restore(corrupt)
        assert repaired["rows"] == [{k:v for k,v in original["rows"][0].items() if k != key}]


def test_shadow_civil_clock_and_no_control_changes():
    zone = ZoneInfo("Europe/Brussels")
    day = dt.date(2026, 3, 29)
    history = {day - i * ONE: [(140, 2.), (430, 3.)] for i in range(1, 22)}
    predicted = learning.aligned(day, history, [(140, 2., .9), (430, 3., .9)])
    assert [row[0] for row in learning.civil_forecast(predicted, day, zone)] == [430]
    before = learning.learn(history, day)
    comparison = learning.window_shadow(history, day, zone)
    assert comparison["scores"]["aligned"]["days"] == comparison["scores"]["ordered_56d"]["days"]
    assert learning.learn(history, day) == before
    assert "aligned" not in before


def test_separate_weekend_routine_and_quiet_days():
    sunday = dt.date(2026, 12, 27)
    days = [sunday - i * ONE for i in range(1, 29)]
    history = {d: [(420, 1.)] if d.weekday() < 5 else [(465, 5.)] for d in days}
    weekend = [(465, 5., 1.)]
    assert learning.aligned(sunday, history, weekend) == weekend
    assert learning.aligned(sunday+ONE, history, [(420, 1., 1.)]) == [(420, 1., 1.)]
    history[sunday - ONE] = []
    assert learning.aligned(sunday, history, weekend) == [(465, 5., 7/8)]
    assert learning.aligned(sunday, {sunday-2*ONE: [(465, 3.)]}, weekend) == []


def test_optional_timing_failure_cannot_lose_frozen_pair(monkeypatch):
    prior = {DAY - ONE: [(60, 1.)]}
    before = save(fitted=_paired_report())
    def broken(*args):
        raise RuntimeError("comparison unavailable")
    monkeypatch.setattr(learning, "aligned", broken)
    assert save(fitted=_paired_report(), actual=prior) == before
    for bad in ([(0, float("nan"), 1.)], [(0, float("inf"), 1.)],
                [(10, 1., 1.), (5, 1., 1.)], [(i, 1., 1.) for i in range(33)]):
        monkeypatch.setattr(learning, "aligned", lambda *_, result=bad: result)
        assert save(fitted=_paired_report(), actual=prior) == before
    assert save(fitted=_paired_report(), actual={DAY-ONE: [(60, 1.)]*33}) == before
