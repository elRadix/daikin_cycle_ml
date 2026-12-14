"""Regression cases for the heating-curve advice tracker (#695)."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.daikin_cycle_ml.const import ATTR_LW_SETPOINT, ATTR_OUTDOOR_AIR_R1T
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot, DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.engine.cop_analyzer import CopSample, analyze_stooklijn, bucket_summary

NOW = 1_798_000_000.0


def _samples(lwt=30.0, outdoor=0.5):
    return [CopSample(cop=4.0, lwt=lwt, outdoor=outdoor, mode="heating",
                      data_quality="Good", ts=NOW - 60 - i) for i in reversed(range(20))]


def _advice(samples, **options):
    return analyze_stooklijn(samples, now=NOW, **options)


@pytest.mark.parametrize("outdoor", [None, float("inf"), True, 18.0])
def test_unknown_or_unmatched_weather_cannot_recommend_an_override(outdoor):
    advice = _advice(_samples(), live_outdoor=outdoor, indoor_avg=22.0,
                     setpoint_lwt=39.0, overheat_k=1.0, rt_setpoint=20.0)
    assert advice.state == "no_data"
    assert advice.delta_c == advice.besparing_cop_pct == 0.0


def test_only_paired_temperature_rows_make_weather_advice_ready():
    rows = _samples(None)
    rows[-1] = replace(rows[-1], lwt=30.0)
    rows[0] = replace(rows[0], lwt=float("inf"))
    rows[1] = replace(rows[1], lwt=True)
    rows[2] = replace(rows[2], cop=float("nan"))
    rows_and_unknown = rows + _samples(outdoor=None)
    summary = bucket_summary(rows_and_unknown)
    assert summary["0-2"] == {"n": 19, "n_paired": 1, "cop": 4.0, "lwt": 30.0}
    assert summary["unknown"]["n"] == 20 and summary["unknown"]["n_paired"] == 0
    advice = _advice(rows_and_unknown, live_outdoor=0.5, indoor_avg=22.0, setpoint_lwt=40.0, tracking_lwt=None)
    assert advice.samples == 1 and advice.betrouwbaarheid == 0.1 and advice.step_c == 0
    assert _advice(_samples(outdoor=None), live_outdoor=None, indoor_avg=22.0,
                   setpoint_lwt=40.0).step_c == 0
    recovered = _advice(rows + _samples(), live_outdoor=0.5, indoor_avg=22.0, setpoint_lwt=40.0, tracking_lwt=None)
    assert recovered.samples == 21 and recovered.betrouwbaarheid == 1 and recovered.delta_c == -3


@pytest.mark.parametrize(("path", "room", "expected"), [
    ("default", 20.34, -1), ("default", 20.19, 0), ("default", 20.4, -2),
    ("overheat", 20.34, -1), ("overheat", 20.19, 0), ("overheat", None, 0),
    ("fallback_lower", 20.34, -1), ("fallback_lower", 20.19, 0), ("fallback_lower", None, 0),
    ("fallback_raise", 23.66, 1), ("fallback_raise", 23.81, 0),
    ("raise", 23.66, 1), ("raise", 23.81, 0),
    ("room_hot", 20.34, -1), ("room_hot", 20.19, 0),
    ("room_cool", 23.66, 1), ("room_cool", 23.81, 0),
])
def test_every_quantized_recommendation_respects_the_final_comfort_cap(path, room, expected):
    rows = _samples()
    options = dict(live_outdoor=0.5, indoor_avg=room, setpoint_lwt=40.0, tracking_lwt=None)
    if path == "overheat":
        options.update(setpoint_lwt=30.0, overheat_k=0.52)
    elif path.startswith("fallback"):
        rows[-1] = replace(rows[-1], lwt=42.0 if path.endswith("lower") else 24.0)
        options.update(setpoint_lwt=None)
    elif path == "raise":
        options.update(setpoint_lwt=20.0, rt_setpoint=26.0)
    elif path == "room_hot":
        options.update(setpoint_lwt=30.0, rt_setpoint=18.0)
    elif path == "room_cool":
        options.update(setpoint_lwt=30.0, rt_setpoint=26.0, tracking_lwt=30.0)
    advice = _advice(rows, **options)
    assert advice.delta_c == advice.offset_delta_c == expected
    assert advice.step_c == abs(expected)
    assert advice.besparing_cop_pct == max(0, -2 * expected)
    assert advice.comfort_impact == pytest.approx(expected * 0.2)
    if expected and options["setpoint_lwt"] is not None:
        assert advice.doel_setpoint == options["setpoint_lwt"] + expected
    else:
        assert advice.doel_setpoint is None


async def test_production_refresh_uses_current_snapshot_not_historical_or_previous_weather():
    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.options = {}
    c._refresh_cop_today = AsyncMock()
    c._maybe_refresh_cop_hourly = AsyncMock()
    c._maybe_refresh_cop_degradation = AsyncMock()
    c._maybe_refresh_spf = AsyncMock()
    c._room_now = Mock(return_value=22.0)
    # Recent samples came from the mild period; the previous coordinator
    # state is also mild. Neither supplies the new tick's live weather.
    older = [replace(s, ts=s.ts - 3600) for s in _samples(39.0, 0.5)]
    mild = _samples(27.0, 12.5)
    def row(s):
        return vars(s)
    c.db = SimpleNamespace(async_fetch_cop_samples=AsyncMock(return_value=list(map(row, older + mild))))
    c.data = DataSnapshot(mode="heating", attrs={ATTR_OUTDOOR_AIR_R1T: 12.5, ATTR_LW_SETPOINT: 39.0})
    snap = DataSnapshot(mode="heating", attrs={ATTR_OUTDOOR_AIR_R1T: 0.5, ATTR_LW_SETPOINT: 39.0})

    await c._refresh_db_views(NOW, snap)
    assert (c._stooklijn_cache["bucket"], c._stooklijn_cache["delta_c"]) == ("0-2", 0.0)
    c.db.async_fetch_cop_samples.return_value.append(row(replace(older[-1], ts=NOW)))
    await c._maybe_refresh_stooklijn(NOW + 1, force=True, snapshot=snap)
    assert (c._stooklijn_cache["bucket"], c._stooklijn_cache["delta_c"]) == ("0-2", 0.0)

    # A band change within the cache's hour must trigger fresh analysis.
    await c._refresh_db_views(NOW + 2, c.data)
    assert (c._stooklijn_cache["bucket"], c._stooklijn_cache["delta_c"]) == ("12-14", -3.0)

    snap.attrs.pop(ATTR_OUTDOOR_AIR_R1T)
    c.db.async_fetch_cop_samples.side_effect = OSError("synthetic busy DB")
    await c._refresh_db_views(NOW + 3, snap)
    assert (c._stooklijn_cache["bucket"], c._stooklijn_cache["step_c"]) == ("unknown", 0)
    c.db.async_fetch_cop_samples.side_effect = None
    await c._refresh_db_views(NOW + 4, snap)
    assert c._stooklijn_cache["bucket"] == "unknown" and c._stooklijn_cache["samples"] == 0
    assert c.db.async_fetch_cop_samples.await_count == 5


def test_curve_flatness_requires_paired_weather_and_water_readings():
    from custom_components.daikin_cycle_ml.engine.cop_analyzer import curve_flatness

    rows = _samples(outdoor=-6.0) + _samples(outdoor=0.5) + _samples(lwt=None, outdoor=8.5)
    assert curve_flatness(bucket_summary(rows)) is None
    assert curve_flatness(bucket_summary(rows + _samples(outdoor=8.5))) == {
        "flat": True, "lwt_spread_c": 0.0, "outdoor_span_k": 14,
    }


@pytest.mark.parametrize(("target", "outdoor"), [(True, True), (float("nan"), 0.5)])
async def test_invalid_live_numbers_do_not_become_weather_or_water_targets(target, outdoor):
    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.options = {}
    c._room_now = Mock(return_value=22.0)
    c.data = DataSnapshot(mode="heating", attrs={ATTR_OUTDOOR_AIR_R1T: outdoor, ATTR_LW_SETPOINT: target})
    c.db = SimpleNamespace(async_fetch_cop_samples=AsyncMock(return_value=[vars(s) for s in _samples()]))

    await c._maybe_refresh_stooklijn(NOW)
    assert c._stooklijn_cache["setpoint_lwt"] is None
    assert c._stooklijn_cache["step_c"] == 0
    assert c._stooklijn_cache["bucket"] == ("unknown" if outdoor is True else "0-2")
