"""Chronological integrity for the frozen v2 benchmark."""
import json
import subprocess
import sys

import pytest

from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline, behaviour_values
from tools import replay_ml_v2 as runner


def test_replay_does_not_consult_future_cycles_or_labels():
    rows = runner.synthetic()
    full = runner.replay(rows)
    prefix = runner.replay(rows[:68])
    assert full[:len(prefix)] == prefix
    modified = [{**row, "label": "changed"} for row in rows]
    assert [r["z"] for r in runner.replay(modified)] == [r["z"] for r in full]
    assert [r["alert"] for r in runner.replay(modified)] == [r["alert"] for r in full]


def test_walk_forward_scores_before_each_update():
    rows = runner.synthetic()[:64]
    actual = runner.replay(rows)
    model = BehaviourBaseline()
    for i, row in enumerate(rows):
        values = behaviour_values(row)
        before = model.score(row["mode"], values, row["outdoor"])
        if i >= runner.WARMUP:
            replayed = actual[i-runner.WARMUP]
            assert replayed["seen_before"] == model.sample_count(row["mode"])
            assert replayed["z"] == pytest.approx(round(before.max_abs_z, 3))
        model.update(row["mode"], values, row["outdoor"])
        if i == 62:
            after = model.score(row["mode"], values, row["outdoor"])
            assert after.max_abs_z < before.max_abs_z
    assert {r["seen_before"] for r in runner.replay(rows, walk_forward=False)} == {runner.WARMUP}


def test_bad_chronology_is_rejected():
    rows = runner.synthetic()
    with pytest.raises(ValueError, match="strictly increasing"):
        runner.replay([rows[1], rows[0]], warmup=0)
    with pytest.raises(ValueError, match="strictly increasing"):
        runner.replay([rows[0], rows[0]], warmup=0)
    with pytest.raises(ValueError, match="warmup"):
        runner.replay(rows, warmup=-1)


def test_cli_exposes_reproducible_synthetic_and_recorded_metrics_separately():
    output = subprocess.check_output([sys.executable, "-m", "tools.replay_ml_v2"], text=True)
    data = json.loads(output)
    for result in (data["synthetic_walk_forward"], data["synthetic_frozen"]):
        assert result["cycles"] == 96 and result["fault_cycles"] == 10
        assert result["true_alerts"] == 10 and result["false_alerts"] == 0
    assert data["recorded"]["cycles_with_positive_cop"] == 263
    assert data["recorded"]["fault_truth_labels"] is False
    assert data["recorded"]["prediction_error"] is None
