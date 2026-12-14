"""Finite samples and partial model-state recovery."""

import math

from custom_components.daikin_cycle_ml.ml.adaptive_thresholds import AdaptiveThresholds
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline


def test_adaptive_observations_and_restore_preserve_only_real_samples():
    a = AdaptiveThresholds()
    assert not a.observe_cycle("heating", math.inf, math.inf)
    assert a.observe_cycle("heating", None, 0)
    payload = a.to_dict()
    payload.update(run_min={"heating": [4, math.inf, "bad"]},
                   off_min={"heating": [0, -1, True]}, daily_cycles=[0, None, 2.5, 3])
    restored = AdaptiveThresholds.from_dict(payload).to_dict()
    assert restored["run_min"] == {"heating": [4]}
    assert restored["off_min"] == {"heating": [0]}
    assert restored["daily_cycles"] == [0, 3]


def test_behaviour_restore_rejects_bad_dimension_without_losing_valid_sibling():
    b = BehaviourBaseline()
    for _ in range(25):
        b.observe("heating", {"cop_avg": 4.0, "lwt_avg": 35.0})
    payload = b.to_dict()
    payload["groups"]["heating"]["cop_avg"] = [25, math.nan, 0]
    restored = BehaviourBaseline.from_dict(payload)
    score, _ = restored.observe("heating", {"cop_avg": 4.0, "lwt_avg": 35.0}, learn=False)
    assert score.z == {"lwt_avg": 0.0}
    assert not restored.update("heating", {"lwt_avg": math.inf})


def test_malformed_state_and_out_of_range_values_are_not_observations():
    b = BehaviourBaseline()
    payload = b.to_dict()
    payload.update(alpha=0, groups=["not a mapping"], streak=["not a mapping"])
    assert BehaviourBaseline.from_dict(payload).alpha == BehaviourBaseline().alpha
    assert not b.update("heating", {"cop_avg": 10**400})
    a = AdaptiveThresholds.from_dict({"min_samples": "bad", "run_min": ["not a mapping"]})
    assert not a.observe_cycle("heating", 10**400, True)
    assert not a.observe_day(True)
    assert a.observe_day(0)
    assert a.replace_off_samples({"heating": [0, math.nan, math.inf]}) == 1
    assert a.replace_run_samples({"heating": [0, 60, math.inf]}) == 1
