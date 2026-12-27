"""Frozen heating challenger, chronological replay, and live issue boundaries."""
from dataclasses import replace
import json

import pytest

from custom_components.daikin_cycle_ml.engine import cop_hourly_shadow as h
from tools import replay_cop_evidence as replay


def tick(state, ts, quality="reported", mode="heating", cop=3.0):
    h.observe(state, {"ts": ts, "mode": mode, "outdoor": 4+ts//3600%4, "cop": cop}, quality)


def hour(state, i, cop=3.0):
    for ts in range(i*3600, (i+1)*3600, 300):
        tick(state, ts, cop=cop)


def test_archive_matches_both_methods_and_keeps_losing_stratum_visible():
    hours = replay.archive_hours()
    result = replay.report(hours)["heating"]["hourly_blend"]
    all_rows = result["all_supported"]
    assert result["holdout_hours"] == 106 and result["unscored_hours"] == 5
    assert result["calibration_pairs"] == 92
    assert all_rows["paired_hours"] == 101
    assert all_rows["paired_candidate"]["mae"] == .3496
    assert all_rows["paired_planner_hourly"]["mae"] == .4132
    assert result["persistence_only"]["mae"] == .3726
    assert result["utc_days"] == 6 and result["day_bootstrap_mae_reduction_95pct"][0] > 0
    subgroup = result["prior_context_support"]
    assert subgroup["paired_hours"] == 17
    assert subgroup["paired_candidate"]["mae"] > subgroup["paired_planner_hourly"]["mae"]
    windows = replay.forward_checks(hours)
    assert sum(w["paired"] for w in windows) == 283
    assert sum(w["blend"]["mae"] < w["planner"]["mae"] for w in windows) == 5
    changed = [*hours[:-1], replace(hours[-1], cop=7.8)]
    assert replay.forward_checks(changed)[:-1] == windows[:-1]
    altered = replay.report(changed)["heating"]["hourly_blend"]
    assert result["candidate_radius"] == altered["candidate_radius"]
    assert result["planner_radius"] == altered["planner_radius"]


def test_forecast_frozen_before_target_hour_and_retained_after_restart():
    state = {}
    for i in range(65):
        hour(state, i, 3 if i < 64 else 4)
    previous = state["pending"]
    assert previous["target"] == 65 and previous["blend"] == (previous["planner"]+4)/2
    original = json.dumps(state)
    for ts in (64*3600, state["last"], state["last"]+1):
        tick(state, ts, cop=7)
    assert json.dumps(state) == original
    for target in (2, 6):
        resumed = json.loads(original)
        hour(resumed, 65, target)
        result = h.summary(resumed)
        assert result["paired_hours"] == 1
        assert result["blend"]["bias"] == pytest.approx(previous["blend"]-target)
        assert result["planner"]["bias"] == pytest.approx(previous["planner"]-target)
        assert result["training_pairs"] == 48 and result["calibration_pairs"] == 16
        assert "outdoor" not in str(result) and "target" not in str(result)
    for i in range(65, 300):
        hour(state, i)
    assert len(state["errors"]) == h.KEEP
    assert state["train"] == json.loads(original)["train"]


@pytest.mark.parametrize("damage", ["dhw", "gap", "quality", "partial", "sparse", "skip"])
def test_unqualified_or_missing_hours_break_the_chain(damage):
    state = {}
    hour(state, 0)
    if damage == "dhw":
        tick(state, 3600, mode="dhw")
    elif damage == "gap":
        tick(state, 3600)
        tick(state, 4200)
    elif damage == "quality":
        tick(state, 3600, "unverified_reports")
    elif damage == "partial":
        tick(state, 3600)
    elif damage == "sparse":
        tick(state, 6900)
    hour(state, 2)
    assert not state["train"]
    assert h.summary(state)["missed_windows_total"] == 1
    assert state["pending"]["target"] == 3


def test_no_baseline_without_enough_hours_per_band():
    state = {"train": [[i*2, 3., 12] for i in range(h.TRAIN)]}
    hour(state, 0)
    hour(state, 1)
    assert state["pending"]["blend"] is None
    assert h.summary(state)["unavailable_total"] == 1
    assert h.summary(state)["blend"]["mae"] is None
    assert replay._day_interval({}) is None


@pytest.mark.parametrize("gap", [300, 360, 900])
def test_boundary_continuity_after_restart(gap):
    state = {}
    hour(state, 0)
    state = json.loads(json.dumps(state))
    for ts in range(3300+gap, 7200, 300):
        tick(state, ts)
    assert len(state["train"]) == int(gap <= 360)
    assert h.summary(state)["missed_windows_total"] == int(gap > 360)
    assert state["pending"]["target"] == 2


def test_sparse_bands_recover_before_freeze():
    state = {}
    for i in range(150):
        t = 2*(i//5)-6 if i < 48 else 6
        for ts in range(i*3600, (i+1)*3600, 300):
            h.observe(state, dict(ts=ts, mode="heating", cop=4, outdoor=t), "reported")
        if i == 70:
            frozen = list(state["train"])
    assert state["train"] == frozen
    assert h.summary(state)["paired_hours"] > 70


def test_mismatched_target_and_started_calibration_preserve_frozen_pairs():
    state = {}
    hour(state, 0)
    state["pending"]["target"] += 1
    hour(state, 1)
    assert state["missed"] == 1 and not state["train"]
    training = [[i*2, 3., 12] for i in range(h.TRAIN)]
    state.update(train=list(training), calibration=[[0., 0.]])
    hour(state, 2)
    assert state["train"] == training


def test_source_break_retires_pending_once_without_erasing_mature_training():
    state = {}
    for i in range(66):
        hour(state, i)
    before = json.loads(json.dumps(state))
    assert before["pending"]["target"] == 66 and before["errors"]
    h.break_continuity(state)
    h.break_continuity(state)
    assert state["missed"] == 1
    assert "pending" not in state and "bucket" not in state
    for key in ("train", "calibration", "errors", "last"):
        assert state[key] == before[key]
    hour(state, 66)
    assert state["pending"]["target"] == 67
    assert state["errors"] == before["errors"]
