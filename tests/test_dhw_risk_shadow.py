"""Risk reserve is frozen before the horizon and cannot change control or old evidence."""

import datetime as dt
import json

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_forecast_evidence as v
from custom_components.daikin_cycle_ml.engine import dhw_risk as risk
from tests.test_dhw_prospective_evidence import DAY, OTHER, _paired_report, save, stamp


def _mature_history(days=30):
    start = DAY - dt.timedelta(days=days)
    state = None
    outcomes = {}
    for i in range(days):
        day = start + dt.timedelta(days=i)
        outcomes[day] = [(420, 2. + i % 5)]
        state = save(state, now=stamp(day), fitted=_paired_report(day, pair_labels=[str(d) for d in outcomes]), actual=outcomes)
    return state, outcomes


def test_frozen_candidate_uses_only_mature_prior_labels_and_same_incumbent():
    state, outcomes = _mature_history()
    r = state["rows"][-1]
    assert r["status"] == "pending" and r["reserve_kwh"] == 1.5
    assert r[risk.KEY] >= r["reserve_kwh"]
    prior = [row for row in state["rows"] if row.get("pair_status") == "scored"]
    assert len(prior) >= risk.MIN_DAYS
    assert r[risk.KEY] == risk.candidate(prior, state["generation"], 1.5)
    assert risk.candidate(prior[:risk.MIN_DAYS-1], state["generation"], 1.5) is None
    assert risk.candidate(prior, state["generation"] + 1, 1.5) is None
    assert risk.candidate(prior, state["generation"], 9.) == 9.
    assert v.restore(json.loads(json.dumps(state))) == state
    frozen = save(state, now=r["issued"]+60, fitted=_paired_report(dt.date.fromisoformat(r["day"])-dt.timedelta(days=1), reserve_kwh=9.), actual=outcomes)
    assert frozen["rows"][-1] == r
    due = r["end"] + v.balance.MAX_PERIOD_S
    day = dt.date.fromisoformat(r["day"])
    actual = {**outcomes, day: [(420, 2. + r[risk.KEY] + .1)]}
    mature = save(state, now=due, actual=actual, fitted={"observation_cutoff":due,"pair_labels":[str(d) for d in actual]})
    row = next(item for item in mature["rows"] if item["day"] == str(day))
    assert row[risk.KEY] == r[risk.KEY] and row["reserve_kwh"] == 1.5
    report = v.summarize(mature)["risk_shadow"]
    assert report["mode"] == "comparison_only" and report["evaluated_days"] >= 1
    assert report["candidate_shortfall_days"] <= report["incumbent_shortfall_days"]
    assert report["mean_extra_reserve_kwh"] >= 0
    assert v.summarize(v.observe(mature, OTHER))["risk_shadow"]["evaluated_days"] == 0


@pytest.mark.parametrize("bad", [None, True, "3", float("nan"), float("inf"), 10**400, 1e308, -1, 0.5])
def test_invalid_optional_risk_does_not_discard_incumbent_journal(bad):
    state = save(fitted=_paired_report())
    raw = json.loads(json.dumps(state))
    raw["rows"][0][risk.KEY] = bad
    assert v.restore(raw) == state
    assert risk.candidate([], 0, bad) is None


def test_cold_start_and_missing_or_unreconciled_are_not_training():
    state, _ = _mature_history(10)
    assert all(risk.KEY not in row for row in state["rows"])
    report = v.summarize(state)["risk_shadow"]
    assert report["historical_paired_days"] < report["minimum_training_days"]
    assert report["evaluated_days"] == 0 and report["mean_extra_reserve_kwh"] is None
    # Unqualified incumbent-only and missing scores never train the candidate.
    assert risk.candidate([{"generation":1,"pair_status":"unreconciled", "status":"scored"}] * 30, 1, 1.) is None


def _scored(i, shortage, proposed=3.):
    score = [1, 1, 1, shortage]
    return {"generation":1, "status":"scored", "pair_status":"scored", "observation_cutoff":float(i), "issued":float(i)+1,
            "score":score, "pair_scores":{"incumbent":score,"candidate":score},
            "reserve_kwh":1., risk.KEY:proposed}


def test_exact_percentile_and_comparison_not_comfort_prediction():
    rows = [_scored(i, float(i)-10) for i in range(21)]
    assert risk.candidate(rows[:-1], 1, 1.) is None
    assert risk.candidate(rows, 1, 1.) == 8.
    assert risk.candidate(rows, 1, 1., source_since=1.) is None
    report = risk.summarize([_scored(0, 2.), _scored(1, 4.)], 1, None)
    assert report["evaluated_days"] == 2
    assert report["incumbent_shortfall_days"] == 2 and report["candidate_shortfall_days"] == 1
    assert report["mean_extra_reserve_kwh"] == 2.
    assert not risk.paired({**rows[0], "score":[1,1,1,5.]})
    assert not risk.paired(_scored(1, 1e308))
    assert not risk.valid(_scored(0, 2., proposed=1e308))
    assert not risk.valid({"status":"pending", "reserve_kwh":1., risk.KEY:2.})
    assert risk.summarize([_scored(0, 2., proposed=1e308)]*30, 1, None)["mean_extra_reserve_kwh"] is None


def test_same_route_probe_replacement_fences_previous_mature_risk_evidence():
    state, _ = _mature_history()
    same_route = state["source"]
    old_generation = state["generation"]
    changed = v.observe(state, same_route, now=stamp(), probe=OTHER)
    assert changed["generation"] == old_generation
    assert changed["source_since"] == stamp()
    assert risk.candidate(changed["rows"], old_generation, 1., changed["source_since"]) is None
    report = v.summarize(changed)["risk_shadow"]
    assert report["historical_paired_days"] == report["evaluated_days"] == 0


def test_unpaired_optional_value_is_removed_without_discarding_incumbent():
    state = save()
    raw = json.loads(json.dumps(state))
    raw["rows"][0][risk.KEY] = 3.
    assert v.restore(raw) == state


@pytest.mark.parametrize("bad", [None, float("nan"), 2.])
def test_invalid_cutoff_does_not_train_risk(bad):
    row = _scored(0, 2.)
    row["observation_cutoff"] = bad
    assert not risk.paired(row) and not risk.valid(row)
    assert risk.candidate([row]*30, 1, 1.) is None


def test_corrupt_pending_pair_is_not_risk_proof_even_if_score_would_match():
    state = save(fitted=_paired_report())
    raw = json.loads(json.dumps(state))
    row = raw["rows"][0]
    row["pair_forecasts"]["incumbent"] = [[430, 2., .8]]
    row[risk.KEY] = 3.
    restored = v.restore(raw)
    assert restored["rows"][0]["forecast"] == state["rows"][0]["forecast"]
    assert risk.KEY not in restored["rows"][0]


def test_legacy_scored_pair_without_cutoff_preserved_but_not_risk_evidence():
    state, _ = _mature_history()
    row = next(item for item in state["rows"] if item.get("pair_status") == "scored")
    row.pop("observation_cutoff")
    row[risk.KEY] = 3.
    restored = v.restore(json.loads(json.dumps(state)))
    assert restored["rows"] and restored["rows"][0]["score"] == row["score"]
    assert risk.KEY not in restored["rows"][0]
    assert not risk.paired(restored["rows"][0])


@pytest.mark.parametrize("has_actual", [False, True])
def test_frozen_reserve_is_removed_if_mature_outcome_unqualified(has_actual):
    state, outcomes = _mature_history()
    r = state["rows"][-1]
    assert r["status"] == "pending" and risk.KEY in r
    due = r["end"] + v.balance.MAX_PERIOD_S
    day = dt.date.fromisoformat(r["day"])
    actual = {**outcomes, day: [(420, 4.)]} if has_actual else outcomes
    mature = save(state, now=due, actual=actual, fitted={"observation_cutoff":due,"pair_labels":[]})
    row = next(item for item in mature["rows"] if item["day"] == str(day))
    assert risk.KEY not in row
    assert row["pair_status"] == ("unreconciled" if has_actual else "missing")
    assert row["status"] == ("scored" if has_actual else "missing")
    assert v.restore(mature) == mature


def test_clock_rollback_never_trains_on_later_or_delayed_scores():
    state, actual = _mature_history(30)
    day = DAY - dt.timedelta(days=6)
    tomorrow = str(day + dt.timedelta(days=1))
    state["rows"] = [r for r in state["rows"] if r["day"] != tomorrow]

    def issue(at):
        restored = v.restore(json.loads(json.dumps(state)))
        return save(restored, now=stamp(at), fitted=_paired_report(at), actual=actual)["rows"][-1]

    assert risk.KEY not in issue(day)  # 20 mature labels despite more persisted scores
    day += dt.timedelta(days=1)
    state["rows"] = [r for r in state["rows"] if r["day"] != str(day + dt.timedelta(days=1))]
    assert risk.KEY in issue(day)
    first = state["rows"][0]
    first["pair_scored_at"] = stamp(day) + 60
    assert risk.KEY not in issue(day)
    first["pair_scored_at"] = stamp(day)
    first["pair_scored_cutoff"] = stamp(day, 11) + 60
    assert risk.KEY not in issue(day)
    del first["pair_scored_at"]
    assert risk.KEY not in issue(day)
