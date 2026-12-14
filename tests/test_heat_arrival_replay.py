"""Offline heat-arrival comparison; no equipment access or real fixture claims."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine.heat_arrival import compare_arrival


def _window(day: int, tau: float, step: int = 1800) -> dict[str, Any]:
    room = 20.0
    outdoor = 3.0 + day * 0.5
    step_h = step / 3600
    inventory = 0.0  # energy waiting to arrive, kWh
    periods = []
    for t in range(0, 10 * 3600, step):
        heat = 5.0 if 2 * 3600 <= t < 7 * 3600 else 0.0
        after = (inventory * math.exp(-step_h / tau)
                 + heat * tau * (1 - math.exp(-step_h / tau))) if tau else 0.0
        room_end = room + (heat * step_h + inventory - after
                           - (room - outdoor) * .15 * step_h + .2 * step_h) / 9.0
        periods.append({"offset_s": t, "room_start_c": room, "room_end_c": room_end,
                        "outdoor_mean_c": outdoor, "heat_kw": heat})
        room, inventory = room_end, after
    return {"start_ts": 86400 * day, "paired_and_unconfounded": True, "intervals": periods}


def _data(taus: tuple[float, ...], step: int = 1800) -> dict[str, Any]:
    return {"evidence": "synthetic", "step_s": step, "ua_w_k": 150.0,
            "capacity_kwh_k": 9.0, "gains_w": 200.0,
            "windows": [_window(day, tau, step) for day, tau in enumerate(taus)]}


@pytest.mark.parametrize("step", [900, 1800, 3600])
def test_delay_improves_both_later_windows(step: int) -> None:
    data = _data((2.0,) * 4, step)
    data["windows"].reverse()
    result = compare_arrival(data)
    assert result["candidate_delay_h"] == 2.0
    assert result["candidate_mae_k"] == 0.0
    assert result["immediate_mae_k"] > .45
    assert result["train_windows"] == result["validation_windows"] == 2
    assert result["outcome"] == "candidate_improved_all_validation_windows"
    assert result["input_evidence"] == "synthetic" and result["basis"] == "modeled"


@pytest.mark.parametrize("taus", [(0.0,) * 4, (2., 2., 2., 0.)])
def test_no_delay_or_nonrepeating_delay_is_not_published(taus: tuple[float, ...]) -> None:
    result = compare_arrival(_data(taus))
    assert result["outcome"] == "no_demonstrated_gain"
    assert result["candidate_delay_h"] is None


@pytest.mark.parametrize("damage", ["tag", "step", "fit", "fast_house", "gap", "duplicate", "weather", "window_type", "stamp", "row_type",
                                     "negative_heat", "nan", "confounded", "heating_at_start",
                                     "no_heat", "discontinuous", "short", "not_enough_windows"])
def test_missing_or_unfit_inputs(damage: str) -> None:
    data = _data((2.0,) * 4)
    windows = data["windows"]
    rows = windows[0]["intervals"]
    if damage == "tag":
        data["evidence"] = "guess"
    elif damage == "step":
        data["step_s"] = 1800.0
    elif damage == "fit":
        data["capacity_kwh_k"] = False
    elif damage == "fast_house":
        data.update(capacity_kwh_k=0.5, ua_w_k=3000.0)
    elif damage == "gap":
        rows.pop(8)
    elif damage == "duplicate":
        windows[1]["start_ts"] = windows[0]["start_ts"]
    elif damage == "window_type":
        windows[0] = None
    elif damage == "stamp":
        windows[0]["start_ts"] = True
    elif damage == "row_type":
        rows[1] = None
    elif damage == "weather":
        del rows[0]["outdoor_mean_c"]
    elif damage == "negative_heat":
        rows[0]["heat_kw"] = -1
    elif damage == "nan":
        rows[0]["heat_kw"] = float("nan")
    elif damage == "confounded":
        windows[0]["paired_and_unconfounded"] = False
    elif damage == "heating_at_start":
        rows[0]["heat_kw"] = 2
    elif damage == "no_heat":
        for row in rows:
            row["heat_kw"] = 0
    elif damage == "discontinuous":
        rows[1]["room_start_c"] += .25
    elif damage == "short":
        del rows[12:]
    else:
        windows.pop()
    result = compare_arrival(data)
    assert result["outcome"] == "insufficient_evidence"
    assert result["candidate_delay_h"] is None


def test_cli_is_read_only(tmp_path: Path) -> None:
    source = tmp_path / "synthetic.json"
    payload = json.dumps(_data((2.0,) * 4))
    source.write_text(payload, encoding="utf-8")
    run = subprocess.run([sys.executable, "scripts/heat_arrival_replay.py", str(source)],
                         check=True, capture_output=True, text=True)
    assert json.loads(run.stdout)["candidate_delay_h"] == 2
    assert source.read_text(encoding="utf-8") == payload


def test_compare_missing_all_data() -> None:
    assert compare_arrival(None)["outcome"] == "insufficient_evidence"
