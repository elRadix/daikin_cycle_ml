"""Read-only DHW evidence diagnostics; never qualify a forecast or change control."""
from __future__ import annotations

import datetime as dt
import json

from custom_components.daikin_cycle_ml.engine import dhw_forecast_evidence as evidence
from custom_components.daikin_cycle_ml.engine import dhw_learning as learning
from custom_components.daikin_cycle_ml.engine import dhw_standing_loss as loss
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from tests.test_dhw_prospective_evidence import DAY, OTHER, UTC, _paired_report, save, stamp


def test_coverage_explains_exclusions_and_keeps_quiet_labels():
    today = dt.date(2026, 12, 31)
    def day(age):
        return today - dt.timedelta(days=age)

    def start(age):
        return dt.datetime.combine(day(age), dt.time(), UTC).timestamp()
    samples = []
    for age in range(1, 8):
        for minute in range(1440):
            if age == 4 and 500 <= minute < 540:
                continue
            flags = tank.HOURLY if age == 3 else tank.OBSERVED
            if age == 5:
                flags |= tank.HOLIDAY
            samples.append((start(age) + minute * 60, 45., flags))
    samples.sort()
    draws = [{"onset_ts": start(1) + 3600, "end_ts": start(1) + 3660, "kwh": 2.},
             {"onset_ts": start(7) + 23 * 3600, "end_ts": start(6) + 3600, "kwh": 2.}]
    facts = learning.facts(samples, draws, today, UTC)
    assert set(facts) == {day(1), day(2)}
    cov = learning.coverage_diagnostics(samples, draws, facts, today, UTC)
    assert cov["window_days"] == 56 and cov["span_days"] == 7 and cov["covered_days"] == 7
    assert cov["hourly_days"] == cov["observed_event_days"] == cov["observed_no_event_days"] == 1
    assert cov["excluded"] == {"missing": 49, "holiday": 1, "retrospective_only": 1,
                               "insufficient": 0, "gaps": 1, "midnight": 2, "other": 0}
    assert sum(cov["excluded"].values()) + len(facts) == 56


def test_ordered_shadow_scores_only_past_prefix_and_never_promotes():
    history = {DAY - dt.timedelta(days=i): [(420, 2.), (1100 + i % 4, 1.)] for i in range(1, 20)}
    before = learning.learn(history, DAY)
    future = {**history, DAY: [(1, 1000.)], DAY + dt.timedelta(days=1): [(2, 1000.)]}
    after = learning.learn(future, DAY)
    assert after == before
    shadow = after["ordered_shadow"]
    assert shadow["incumbent"]["days"] == shadow["candidate"]["days"] == 12
    assert after["reserve_kwh"] >= learning.comfort.BUFFER_KWH


def test_prospective_calibration_is_paired_optional_and_epoch_scoped():
    state = save(fitted=_paired_report())
    row = state["rows"][0]
    day = dt.date.fromisoformat(row["day"])
    due = row["end"] + evidence.balance.MAX_PERIOD_S
    actual = {day: [(420, 3.)]}
    mature = save(state, now=due, actual=actual, fitted={"pair_labels": [day.isoformat()]})
    pair = evidence.summarize(mature)["paired"]
    assert pair["days"] == pair["calibration"]["days"] == 1
    for key in evidence.PAIR_MODELS:
        assert sum(b["predictions"] for b in pair["calibration"][key]) == pair[key]["predictions"]
        assert sum(b["hits"] for b in pair["calibration"][key]) == pair[key]["hits"]
    assert evidence.restore(json.loads(json.dumps(mature))) == mature
    corrupt = json.loads(json.dumps(mature))
    corrupt["rows"][0]["pair_calibration"]["candidate"][0][1] = 100
    restored = evidence.restore(corrupt)
    assert evidence.summarize(restored)["paired"]["days"] == 1
    assert evidence.summarize(restored)["paired"]["calibration"]["days"] == 0
    assert evidence.summarize(evidence.observe(mature, OTHER))["paired"]["calibration"]["days"] == 0
    for fit, facts in (({}, actual), ({"pair_labels": [day.isoformat()]}, {})):
        assert evidence.summarize(save(state, now=due, actual=facts, fitted=fit))["paired"]["calibration"]["days"] == 0


def test_calibration_no_draws_and_one_to_one_hits():
    forecasts = [(420, 1., .4), (425, 1., .6), (430, 1., .9)]
    assert learning.calibration_bins(forecasts, []) == [[1, 0, 400], [1, 0, 600], [1, 0, 900]]
    assert learning.calibration_bins(forecasts, [(425, 2.)]) == [[1, 1, 400], [1, 0, 600], [1, 0, 900]]


def test_standing_loss_reason_does_not_change_qualification():
    window = loss.QuietWindow()
    assert window.observe(stamp(), stamp(), 50., False) is None and window.reason == "not_quiet"
    assert window.observe(stamp()+60, None, 50., True) is None and window.reason == "invalid_or_stale"
    assert window.observe(stamp()+120, stamp()+120, 50., True) is None and window.reason == "settling"
    assert window.observe(stamp()+180, stamp()+120, 50., True) is None and window.reason == "duplicate_report"
    assert not window.points


def test_coverage_fallback_and_insufficient_observations_are_read_only():
    today = dt.date(2026, 12, 31)
    day = today - dt.timedelta(days=1)
    start = dt.datetime.combine(day, dt.time(), UTC).timestamp()
    samples = [(start + i * 60, 45., tank.OBSERVED) for i in range(1440)]
    samples += [(start + 86400, 45., tank.OBSERVED)]
    # A caller withholding an otherwise complete day must not qualify it.
    cov = learning.coverage_diagnostics(samples, [], {}, today, UTC)
    assert cov["excluded"]["other"] == 1
    assert cov["observed_no_event_days"] == 0
    assert cov["covered_days"] == 1
    sparse = learning.coverage_diagnostics(samples[:1], [], {}, today, UTC)
    assert sparse["excluded"]["insufficient"] == 1
    assert sparse["covered_days"] == 0


def test_malformed_calibration_shapes_are_discarded_without_losing_scores():
    state = save(fitted=_paired_report())
    row = state["rows"][0]
    day = dt.date.fromisoformat(row["day"])
    mature = save(state, now=row["end"] + evidence.balance.MAX_PERIOD_S,
                  actual={day: [(420, 3.)]}, fitted={"pair_labels": [day.isoformat()]})
    for invalid in (None, [], [None, [0, 0, 0], [0, 0, 0]],
                    [[False, 0, 0], [0, 0, 0], [0, 0, 0]],
                    [[0, 0, 0], [0, 0, 0], [0, 0, 0]]):
        corrupt = json.loads(json.dumps(mature))
        corrupt["rows"][0]["pair_calibration"]["candidate"] = invalid
        restored = evidence.restore(corrupt)
        paired = evidence.summarize(restored)["paired"]
        assert paired["days"] == 1
        assert paired["calibration"]["days"] == 0
