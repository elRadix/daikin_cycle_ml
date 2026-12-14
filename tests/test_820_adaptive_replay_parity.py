"""Use the closed cycle's mode and only earlier runs in the replay window."""
import time
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.ml.adaptive_thresholds import AdaptiveThresholds
from tests.test_443_ml_v2_wiring import _coord, _rec
from tests.test_443_ml_v2_wiring import db as db

_SETTINGS = {
    "adaptive_thresholds_enabled": True,
    "adaptive_min_samples": 20,
    "short_run_threshold_min": 20,
}


def _seed_cutoff(c, mode, minutes):
    for _ in range(20):
        c.adaptive.observe_cycle(mode, minutes * 60)


@pytest.mark.parametrize("snapshot_mode", ["heating", "dhw", "unknown"])
def test_scoring_uses_closed_cycle_mode_not_current_mode(snapshot_mode):
    c = _coord(options=_SETTINGS)
    _seed_cutoff(c, "heating", 30)
    _seed_cutoff(c, "dhw", 60)
    c.data = SimpleNamespace(mode=snapshot_mode, last_record={"mode": "dhw"})
    rec = _rec(time.time() - 3_600, 45, mode="heating")
    c._ml_score_cycle(rec, "heating", cop_avg=4.0, lwt_avg=35.0)
    assert c.baseline._groups["heating"]["duration_s"].n == 1
    rec = _rec(time.time() - 3_600, 45, mode="dhw")
    c._ml_score_cycle(rec, "dhw", cop_avg=4.0, lwt_avg=35.0)
    assert "duration_s" not in c.baseline._groups["dhw"]


async def test_relearn_duration_uses_only_earlier_runs_in_selected_window(db):
    c = _coord(db, options=_SETTINGS)
    c.adaptive = AdaptiveThresholds(min_samples=20)
    # This loaded model is from later runs, not valid evidence for the first
    # row in a chronological replay.
    _seed_cutoff(c, "heating", 60)
    c.adaptive.observe_cycle("heating", None, 420)
    c.adaptive.observe_day(12)
    before = c.adaptive.to_dict()
    c.data = SimpleNamespace(mode="heating")
    start = time.time() - 5 * 86_400
    values = [45] + [60] * 19 + [40, 70]
    for i, minutes in enumerate(values):
        await db.async_insert_cycle(_rec(start + i * 7_200, minutes))
    live = _coord(options=_SETTINGS)
    live.data = SimpleNamespace(mode="heating")
    for i, minutes in enumerate(values):
        rec = _rec(start + i * 7_200, minutes)
        live._ml_score_cycle(rec, "heating", cop_avg=4.0, lwt_avg=None)
        live.adaptive.observe_cycle("heating", rec["duration_s"])
    await c.async_relearn_models(days=7)
    actual = c.baseline._groups["heating"]["duration_s"]
    expected = live.baseline._groups["heating"]["duration_s"]
    assert c.adaptive.to_dict()["run_min"]["heating"] == values
    for key in ("off_min", "daily_cycles"):
        assert c.adaptive.to_dict()[key] == before[key]
    assert actual.to_list() == expected.to_list()
    assert actual.n == 21
