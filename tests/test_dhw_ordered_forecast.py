"""Synthetic, chronological regression scenarios for consecutive draw forecasts."""

from datetime import UTC, date, datetime

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_learning as v

TODAY = date(2026, 12, 21)


def test_day_assignment_preserves_consecutive_draws_and_rejects_distant_events():
    # The first draw is nearer to the second cluster. That greedy choice
    # leaves the actual second draw unmatched and destroys its routine.
    assert v._assign_draws([420, 480], [(452, 1.2), (510, 2), (840, 0.4)]) == {0: 0, 1: 1}
    # When a single draw is missing, choose the actual nearest cluster.
    assert v._assign_draws([420, 480], [(470, 1.2)]) == {0: 1}
    assert v._assign_draws([420, 480], [(839, 1.2)]) == {}
    assert v._assign_draws([], [(420, 1.2)]) == {}
    assert v._assign_draws([420, 480], []) == {}
    assert v._assign_draws([420, 480], [(450, 1.2), (450, 2)]) == {0: 0, 1: 1}


def daily(i, scenario):
    if scenario == "fixed":
        return [(420, 1.2), (460, 2)]
    jitter = [-20, 0, 30][i % 3]
    result = [(420 + jitter, 1.2), (460 + jitter, 2)]
    if scenario in ("mixed", "occasional") and i % 3 == 2:
        result.append((840, 0.4))
    if scenario == "occasional" and i % 7 in (2, 3):
        return []
    return result


def train(scenario):
    return {TODAY - v.ONE * i: daily(i, scenario) for i in range(35, 0, -1)}


@pytest.mark.parametrize("scenario", ["fixed", "variable", "mixed", "occasional"])
def test_held_out_days_use_only_prior_observations_and_preserve_reserve(scenario):
    history = train(scenario)
    report = v.learn(history, TODAY)
    baseline, candidate = report["baseline"], report["candidate"]
    previous = {}
    scores = []
    for day, actual in sorted(history.items()):
        if sum(bool(rows) for rows in previous.values()) >= v.profile.MIN_DAYS:
            shadow, _ = v.adaptive(day, previous, ordered_matching=True)
            scores.append(v.match(shadow, actual)[0])
        previous[day] = actual
    shadow = v.metrics(scores[-14:])
    assert baseline["days"] == candidate["days"] == shadow["days"] == 14
    assert baseline["draws"] == candidate["draws"] == shadow["draws"]
    assert report["reserve_kwh"] >= v.comfort.BUFFER_KWH
    if scenario == "fixed":
        assert baseline["precision"] == candidate["precision"] == shadow["precision"] == 1
        assert baseline["recall"] == candidate["recall"] == shadow["recall"] == 1
    if scenario == "mixed":
        # Improvement on this synthetic scenario is not field qualification.
        # A separate shadow score never changes the incumbent model or reserve.
        assert not report["adaptive"]
        assert shadow["hits"] >= 27 and shadow["predictions"] <= 31
        assert shadow["precision"] > candidate["precision"]
        assert shadow["recall"] > candidate["recall"]
        assert shadow["mae"] < candidate["mae"]
        assert v.learn(history, TODAY) == report
    if scenario == "occasional":
        # No-draw days are genuine negatives, not dropped from scoring.
        assert shadow["draws"] < v.learn(train("mixed"), TODAY)["candidate"]["draws"]
    history[TODAY] = [(90, 8)]
    history[TODAY + v.ONE] = [(600, 4)]
    assert v.learn(history, TODAY) == report
    replay = v.Replay()
    v.learn(history, TODAY, replay)
    assert v.learn(history, TODAY + v.ONE, replay) == v.learn(history, TODAY + v.ONE)


def test_later_refill_revises_historical_draw_and_is_not_as_of_evidence():
    start = datetime(2026, 1, 1, tzinfo=UTC).timestamp()
    midnight = start + 86400
    day = date(2026, 1, 2)
    samples = [
        (start + i * 60, 52. if i < 21 * 60 or i >= 30 * 60 else 50.,
         v.tank.OBSERVED | (v.tank.HEATING if i <= 60 or 29 * 60 <= i <= 30 * 60 else 0))
        for i in range(2 * 1440)
    ]
    runs = [dict(start_ts=start, end_ts=start + 3600, kwh=6., compressor_only=True),
            dict(start_ts=midnight + 5 * 3600, end_ts=midnight + 6 * 3600, kwh=2., compressor_only=True)]
    before = [row for row in samples if row[0] < midnight]
    raw = v.facts(before, v.tank.draws(before, 230.), day, UTC)
    matured = balance.reconcile(v.tank.draws(samples, 230.), samples, runs, 230., .2)
    retrospective = v.facts(samples, matured, day, UTC)
    assert raw == {day - v.ONE: [(21 * 60, .53)]}
    assert retrospective == {day - v.ONE: [(21 * 60, 1.76)]}
    # The report must not claim that the retrospectively resized label was
    # available to a forecast frozen before the next day's refill.
    assert v.learn(retrospective, day)["evaluation_basis"] == "retrospective_inferred_draws"
