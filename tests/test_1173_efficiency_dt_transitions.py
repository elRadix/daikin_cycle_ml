"""#1173: do not compare ΔT during known transient operating conditions."""

from __future__ import annotations

import shutil
from datetime import datetime

import pytest

from tests.test_efficiency_native_card import _case, _run, _set

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _live(*, flow: float = 15, dt: float = 1.91) -> dict:
    case = _case(history={}, config={"target_dt": 5, "min_flow": 11})
    return _set(case, "thermal_power_live", state="2", input_flow_lmin=flow, input_dt_k=dt)


def _ago(case: dict, seconds: int) -> float:
    return datetime.fromisoformat(case["now"]).timestamp() - seconds


def _started(seconds: int, *, flow: float = 15, dt: float = 1.91) -> dict:
    case = _live(flow=flow, dt=dt)
    return _set(case, "current_cycle", started_at=_ago(case, seconds))


def _defrost(seconds: int, *, dt: float = 1.91) -> dict:
    case = _live(dt=dt)
    return _set(case, "defrost_count_today", last_defrost_ts=_ago(case, seconds))


def test_delta_t_comparison_waits_during_known_transitions():
    out = _run({
        "startup": _started(5 * 60),
        "startup_high": _started(5 * 60, dt=11.0),
        "startup_within_band": _started(5 * 60, dt=5.0),
        "just_after_startup_window": _started(10 * 60),
        "recent_defrost": _defrost(7 * 60),
        "older_defrost": _defrost(20 * 60),
        "future_defrost": _defrost(-60),
        "active_defrost": _set(_live(), "defrost_active", state="on"),
        "backup_heater": _set(_live(), "buh_active", state="on"),
        "dhw": _set(_live(), "dhw_active", state="on"),
        "startup_zero": _started(5 * 60, flow=0),
        "startup_below_minimum": _started(5 * 60, flow=10),
    })["cases"]
    for name in ("startup", "startup_high", "startup_within_band", "recent_defrost", "backup_heater"):
        assert out[name]["v"]["water"] == ["info", "w_dt_observed"], name
        assert out[name]["v"]["hydraulics"] == ["info", "h_observed"], name
    for name in ("just_after_startup_window", "older_defrost", "future_defrost"):
        assert out[name]["v"]["water"] == ["info", "w_dt_flow_limit"], name
    assert out["active_defrost"]["v"]["water"] == ["info", "w_defrost"]
    assert out["dhw"]["v"]["water"] == ["info", "w_dhw"]
    assert out["startup_zero"]["v"]["hydraulics"] == ["bad", "h_no_flow"]
    assert out["startup_below_minimum"]["v"]["hydraulics"] == ["bad", "h_below_min"]
