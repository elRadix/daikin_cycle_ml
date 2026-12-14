"""Settled room advice needs measured coverage, not an old point's age."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_INDOOR_AMBIENT_R1T, ATTR_INV_FREQUENCY_RPS, ATTR_LW_SETPOINT, ATTR_OUTDOOR_AIR_R1T,
)
from custom_components.daikin_cycle_ml.engine.cop_analyzer import CopSample
from custom_components.daikin_cycle_ml.engine.lwt_tracking import TimeMean
from tests.test_623_advice_dynamics import R1T, _coord

POLL = 30
NOW = 10_000


@pytest.mark.parametrize("final", [22.0, None])
def test_sparse_endpoints_never_become_thirty_minutes(final):
    mean = TimeMean()
    mean.record(NOW - 1800, 22.0)
    for elapsed in range(POLL, 1800, POLL):
        mean.record(NOW - 1800 + elapsed, None)
    mean.record(NOW, final)
    assert mean.mean(NOW) is None


def test_long_gap_begins_new_measured_intervals():
    mean = TimeMean()
    mean.record(NOW - 1800, 15.0)
    for elapsed in range(0, 1801, POLL):
        mean.record(NOW + elapsed, 22.0)
        if elapsed < 1800:
            assert mean.mean(NOW + elapsed) is None
    assert mean.mean(NOW + 1800) == (22.0, 30)
    assert mean.mean(NOW + 1800 + 3600) is None


def test_supported_incidents_are_weighted_and_clipped_to_rolling_hour():
    mean = TimeMean()
    for elapsed in range(0, 901, POLL):
        mean.record(NOW + elapsed, 20.0)
    mean.record(NOW + 930, None)
    for elapsed in range(1020, 1921, POLL):
        mean.record(NOW + elapsed, 22.0)
    assert mean.mean(NOW + 1920) == (21.0, 30)
    assert mean.mean(NOW + 3600) == (21.0, 30)
    assert mean.mean(NOW + 3601) is None


def test_interval_weight_does_not_depend_on_poll_frequency():
    mean = TimeMean()
    for elapsed in range(0, 1201, 60):   # 20 minutes observed at 20 C
        mean.record(NOW + elapsed, 20.0)
    mean.record(NOW + 1230, None)
    for elapsed in range(1260, 1861, 30):  # 10 minutes observed at 26 C
        mean.record(NOW + elapsed, 26.0)
    assert mean.mean(NOW + 1860) == (22.0, 30)


def test_dense_readings_hold_just_below_threshold():
    tm = TimeMean()
    for elapsed in range(0, 1800, POLL):
        tm.record(NOW + elapsed, 22.0)
    assert tm.mean(NOW + 1800) is None  # the unobserved tail supplies no minutes
    tm.record(NOW + 1800, 22.0)
    assert tm.mean(NOW + 1800) == (22.0, 30)


def test_nonfinite_and_clock_rewind_do_not_supply_room_evidence():
    tm = TimeMean()
    for elapsed in range(0, 1801, POLL):
        tm.record(NOW + elapsed, 22.0 if elapsed != 900 else float("nan"))
    assert tm.mean(NOW + 1800) is None
    tm.record(NOW + 1800, float("inf"))
    tm.record(NOW, 21.0)
    assert tm.mean(NOW + 1800) is None


@pytest.mark.parametrize(("dense", "state", "reason", "minutes"), [
    (False, "keep", "within_deadband", None),
    (True, "lower_lwt", "room_above_setpoint", 30),
])
async def test_real_curve_refresh_uses_only_supported_room_evidence(dense, state, reason, minutes):
    attrs = {R1T: 30.0, ATTR_LW_SETPOINT: 30.0, ATTR_OUTDOOR_AIR_R1T: 11.0,
             ATTR_INV_FREQUENCY_RPS: 60, "Defrost Operation": "OFF", "RT setpoint": 20.5}
    c = _coord(attrs)
    c.options = {"comfort_min_c": 19.0, "comfort_max_c": 24.0}
    samples = [vars(CopSample(cop=3.0, lwt=30.0, outdoor=11.0, flow_lmin=12.0,
                              mode="heating", data_quality="Good", power_stable=True,
                              ts=NOW - 30 * i)) for i in reversed(range(1, 21))]
    c.db = SimpleNamespace(async_fetch_cop_samples=AsyncMock(return_value=samples))
    for elapsed in range(0, 1801, POLL):
        if dense or elapsed in (0, 1800):
            attrs[ATTR_INDOOR_AMBIENT_R1T] = 22.0
        else:
            attrs.pop(ATTR_INDOOR_AMBIENT_R1T, None)
        c._record_lwt_motion(NOW - 1800 + elapsed)
    await c._maybe_refresh_stooklijn(NOW, force=True)
    view = c._stooklijn_cache
    assert (view["state"], view["reason"]) == (state, reason)
    assert view["room_window"] == {"room_c": 22.0, "collected_min": minutes}
