"""v1.6.0-C5 sensor tests: runtime, BUH, defrost, duty."""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import MagicMock

import pytest

from custom_components.daikin_cycle_ml import sensor as s_mod
from custom_components.daikin_cycle_ml.coordinator import (
    DaikinCycleMLCoordinator,
    DataSnapshot,
)

# #443: wall-clock independent ("now - 1 h" is yesterday between 00:00 and 02:00)
pytestmark = pytest.mark.usefixtures("at_noon")

C5_KEYS = {
    "runtime_compressor_today",
    "runtime_buh_today",
    "compressor_starts_today",
    "defrost_count_today",
    "defrost_duration_today",
    "duty_cycle_today",
}


def _mk_coord(**overrides: Any) -> DaikinCycleMLCoordinator:
    """Minimal coordinator stub for sensor value_fn calls (R245)."""
    c = MagicMock()
    c.store = MagicMock()
    c.store.cycles_today.return_value = overrides.get("cycles", [])
    c.store.cycles_intersecting.return_value = overrides.get("intersecting", [])
    c.entry = MagicMock()
    c.entry.data = {"model": overrides.get("model", "EPRA08")}
    rt = overrides.get(
        "runtime",
        {
            "buh_step1_s": 0.0,
            "buh_step2_s": 0.0,
            "defrost_count": 0.0,
            "defrost_duration_s": 0.0,
            "last_defrost_ts": 0.0,
        },
    )
    c.runtime_snapshot = rt
    c.energy_snapshot = {}
    return c


def _mk_snap(**overrides: Any) -> DataSnapshot:
    s = DataSnapshot()
    s.state = overrides.get("state", "idle")
    s.cycle_start_ts = overrides.get("cycle_start_ts", 0.0)
    return s


def test_sensor_defs_contains_all_c5_keys():
    keys = {d["key"] for d in s_mod.SENSOR_DEFS}
    assert keys >= C5_KEYS


def test_c5_sensors_have_value_and_attr_fn():
    for d in s_mod.SENSOR_DEFS:
        if d["key"] in C5_KEYS:
            assert "value_fn" in d, f"{d['key']} missing value_fn"
            assert "attr_fn" in d, f"{d['key']} missing attr_fn"
            assert d["name"], f"{d['key']} missing name"


def test_runtime_compressor_today_sums_cycles():
    """v1.22.8: uses cycles_intersecting overlap (not duration_s sum)."""
    now = time.time()
    c = _mk_coord(
        intersecting=[
            {"start_ts": now - 3600, "end_ts": now - 3500, "mode": "heating",
             "is_transient": 0},
            {"start_ts": now - 1800, "end_ts": now - 1750, "mode": "dhw",
             "is_transient": 0},
        ]
    )
    s = _mk_snap()
    assert s_mod._value_runtime_compressor_today_s(s, c) == 150


def test_runtime_compressor_today_adds_live_elapsed():
    """v1.22.8: open-cycle contribution computed from cycle_start_ts."""
    now = time.time()
    c = _mk_coord(
        intersecting=[
            {"start_ts": now - 3600, "end_ts": now - 3500, "mode": "heating",
             "is_transient": 0},
        ]
    )
    s = _mk_snap(state="running", cycle_start_ts=now - 60)
    v = s_mod._value_runtime_compressor_today_s(s, c)
    assert v >= 160  # 100 (closed) + ~60 (open)


def test_runtime_buh_today_walltime():
    """v1.22.7: wall-time counter (max 1x per tick, not step1+step2).

    Old behavior: step1_s + step2_s = 60 (double-counted).
    New behavior: buh_total_s = 30 (wall-time), or fallback max(30,30).
    """
    c = MagicMock()
    c.runtime_snapshot = {
        "buh_step1_s": 30.0,
        "buh_step2_s": 30.0,
        "buh_total_s": 30.0,  # v1.22.7: wall-time (was double-count 60)
        "defrost_count": 0.0,
        "defrost_duration_s": 0.0,
        "last_defrost_ts": 0.0,
        "defrost_start_ts": None,
        "prev_defrost": False,
        "defrost_prior_s": None,
    }
    c.last_attrs = {}
    snap = DataSnapshot(attrs={})
    # Wall-time: 30s (not 60s sum)
    assert s_mod._value_runtime_buh_today_s(snap, c) == 30



def test_compressor_starts_counts_cycles():
    c = _mk_coord(cycles=[{"start_ts": 1.0}, {"start_ts": 2.0}])
    s = _mk_snap()
    assert s_mod._value_compressor_starts_today(s, c) == 2


def test_defrost_count_reads_snapshot():
    c = _mk_coord(
        runtime={
            "buh_step1_s": 0.0,
            "buh_step2_s": 0.0,
            "defrost_count": 5.0,
            "defrost_duration_s": 0.0,
            "last_defrost_ts": 0.0,
        }
    )
    s = _mk_snap()
    assert s_mod._value_defrost_count_today(s, c) == 5


def test_defrost_duration_reads_snapshot():
    c = _mk_coord(
        runtime={
            "buh_step1_s": 0.0,
            "buh_step2_s": 0.0,
            "defrost_count": 0.0,
            "defrost_duration_s": 123.4,
            "last_defrost_ts": 0.0,
        }
    )
    s = _mk_snap()
    assert s_mod._value_defrost_duration_today_s(s, c) == 123


def test_duty_cycle_zero_when_no_runtime():
    c = _mk_coord(cycles=[])
    s = _mk_snap()
    assert s_mod._value_duty_cycle_today_pct(s, c) == 0.0


def test_duty_cycle_computes_pct(monkeypatch):
    # Anchor at local midday so elapsed_since_midnight >> runtime (see #97).
    # v1.14.0: mock _now so test is wall-clock independent.
    import datetime as _dt

    now = _dt.datetime.now().replace(hour=12, minute=0, second=0, microsecond=0).timestamp()
    monkeypatch.setattr("custom_components.daikin_cycle_ml.sensor._now", lambda: now)
    # v1.22.8: intersect contract needs start_ts + end_ts
    c = _mk_coord(
        intersecting=[
            {"start_ts": now - 7200, "end_ts": now,
             "mode": "heating", "is_transient": 0},
        ]
    )
    s = _mk_snap()
    pct = s_mod._value_duty_cycle_today_pct(s, c)
    assert 0.0 < pct < 100.0


def test_buh_energy_kwh_est_known_model():
    c = _mk_coord(model="EPRA12")
    v = s_mod._buh_energy_kwh_est(c, 3600.0, 3600.0)
    assert v == pytest.approx(9.0, abs=0.01)


def test_buh_energy_kwh_est_unknown_model_fallback():
    c = _mk_coord(model="UNKNOWN99")
    v = s_mod._buh_energy_kwh_est(c, 3600.0, 0.0)
    assert v == pytest.approx(3.0, abs=0.01)


def test_buh_energy_kwh_est_none_entry():
    c = MagicMock()
    c.entry = None
    assert s_mod._buh_energy_kwh_est(c, 3600.0, 0.0) == pytest.approx(3.0)


def test_local_midnight_is_before_now():
    now = time.time()
    assert s_mod._local_midnight(now) <= now


def test_attrs_runtime_per_mode_split():
    """v1.22.8: per-mode via cycles_intersecting overlap."""
    now = time.time()
    c = _mk_coord(
        intersecting=[
            {"start_ts": now - 3600, "end_ts": now - 3500, "mode": "heating",
             "is_transient": 0},
            {"start_ts": now - 1800, "end_ts": now - 1750, "mode": "dhw",
             "is_transient": 0},
            {"start_ts": now - 900, "end_ts": now - 870, "mode": "cooling",
             "is_transient": 0},
        ]
    )
    s = _mk_snap()
    a = s_mod._attrs_runtime_compressor_today_s(s, c)
    assert a["heating_s"] == 100
    assert a["dhw_s"] == 50
    assert a["cooling_s"] == 30
    assert a["cycle_count"] == 3
    assert a["source"] == "computed"
    assert a["native_min"] is None


def test_attrs_compressor_starts_per_mode():
    c = _mk_coord(
        cycles=[
            {"mode": "heating", "start_ts": 1.0},
            {"mode": "heating", "start_ts": 2.0},
            {"mode": "dhw", "start_ts": 3.0},
        ]
    )
    s = _mk_snap()
    a = s_mod._attrs_compressor_starts_today(s, c)
    assert a["per_mode"]["heating"] == 2
    assert a["per_mode"]["dhw"] == 1


def test_attrs_defrost_count_avg():
    c = _mk_coord(
        runtime={
            "buh_step1_s": 0.0,
            "buh_step2_s": 0.0,
            "defrost_count": 2.0,
            "defrost_duration_s": 600.0,
            "last_defrost_ts": 1234.0,
        }
    )
    s = _mk_snap()
    a = s_mod._attrs_defrost_count_today(s, c)
    assert a["avg_duration_s"] == 300.0
    assert a["last_defrost_ts"] == 1234.0


def test_attrs_defrost_count_zero_none_avg():
    c = _mk_coord(
        runtime={
            "buh_step1_s": 0.0,
            "buh_step2_s": 0.0,
            "defrost_count": 0.0,
            "defrost_duration_s": 0.0,
            "last_defrost_ts": 0.0,
        }
    )
    s = _mk_snap()
    a = s_mod._attrs_defrost_count_today(s, c)
    assert a["avg_duration_s"] is None
    assert a["last_defrost_ts"] is None


def test_attrs_duty_cycle_bands():
    c = _mk_coord(cycles=[])
    s = _mk_snap()
    a = s_mod._attrs_duty_cycle_today_pct(s, c)
    assert a["band"] == "low"
    assert a["runtime_s"] == 0


def test_attrs_duty_cycle_nominal_band(monkeypatch):
    # v1.22.8: deterministic + exact assertion; pct=30% → "nominal" (15<=pct<60)
    fake = 100000.0
    monkeypatch.setattr(s_mod, "_now", lambda: fake)
    monkeypatch.setattr(s_mod, "_local_midnight", lambda _now, _coord=None: fake - 100.0)
    c = _mk_coord(
        intersecting=[
            {"start_ts": fake - 100.0, "end_ts": fake - 70.0,
             "mode": "heating", "is_transient": 0},
        ]
    )
    s = _mk_snap()
    a = s_mod._attrs_duty_cycle_today_pct(s, c)
    assert a["band"] == "nominal"   # exact, not "in (...)"; 30/100 = 30%
    assert a["runtime_s"] == 30


def test_attrs_runtime_buh_includes_energy_est():
    c = _mk_coord(
        model="EPRA12",
        runtime={
            "buh_step1_s": 3600.0,
            "buh_step2_s": 0.0,
            "defrost_count": 0.0,
            "defrost_duration_s": 0.0,
            "last_defrost_ts": 0.0,
        },
    )
    s = _mk_snap()
    a = s_mod._attrs_runtime_buh_today_s(s, c)
    assert a["step1_s"] == 3600
    assert a["buh_energy_kwh_est"] == pytest.approx(3.0, abs=0.01)


def test_attrs_defrost_duration_includes_count():
    c = _mk_coord(
        runtime={
            "buh_step1_s": 0.0,
            "buh_step2_s": 0.0,
            "defrost_count": 3.0,
            "defrost_duration_s": 900.0,
            "last_defrost_ts": 0.0,
        }
    )
    s = _mk_snap()
    a = s_mod._attrs_defrost_duration_today_s(s, c)
    assert a["defrost_count"] == 3
    assert a["avg_duration_s"] == 300.0


def test_buh_energy_kwh_est_swallows_exception():
    c = MagicMock()
    c.entry.data.get = MagicMock(side_effect=RuntimeError("boom"))
    assert s_mod._buh_energy_kwh_est(c, 3600.0, 0.0) is None


def test_attrs_runtime_unknown_mode_skipped(monkeypatch):
    """v1.22.8: unknown-mode cycles skipped from per-mode buckets."""
    # Anchor at local midday: between 00:00 and 01:00 "now - 3600" fell on
    # yesterday, the unknown-mode branch was never reached and the 100 %
    # coverage gate failed for runs in that hour.
    import datetime as _dt

    now = _dt.datetime.now().replace(hour=12, minute=0, second=0, microsecond=0).timestamp()
    monkeypatch.setattr("custom_components.daikin_cycle_ml.sensor._now", lambda: now)
    c = _mk_coord(
        intersecting=[
            {"start_ts": now - 3600, "end_ts": now - 3500, "mode": "unknown",
             "is_transient": 0},
            {"start_ts": now - 1800, "end_ts": now - 1750, "mode": "heating",
             "is_transient": 0},
        ]
    )
    s = _mk_snap()
    a = s_mod._attrs_runtime_compressor_today_s(s, c)
    assert a["heating_s"] == 50
    assert a["dhw_s"] == 0


def test_attrs_starts_unknown_mode_skipped():
    c = _mk_coord(
        cycles=[
            {"mode": "unknown", "start_ts": 1.0},
            {"mode": "heating", "start_ts": 2.0},
        ]
    )
    s = _mk_snap()
    a = s_mod._attrs_compressor_starts_today(s, c)
    assert a["per_mode"]["heating"] == 1


def test_attrs_duty_cycle_high_band(monkeypatch):
    # v1.22.8: intersect contract needs start_ts + end_ts
    fake = 100000.0
    monkeypatch.setattr(s_mod, "_now", lambda: fake)
    monkeypatch.setattr(s_mod, "_local_midnight", lambda _now, _coord=None: fake - 100.0)
    c = _mk_coord(
        intersecting=[
            {"start_ts": fake - 100.0, "end_ts": fake - 30.0,
             "mode": "heating", "is_transient": 0},
        ]
    )
    s = _mk_snap()
    a = s_mod._attrs_duty_cycle_today_pct(s, c)
    assert a["band"] == "high"


def test_attrs_duty_cycle_saturated_band(monkeypatch):
    # v1.22.8: intersect contract needs start_ts + end_ts
    fake = 100000.0
    monkeypatch.setattr(s_mod, "_now", lambda: fake)
    monkeypatch.setattr(s_mod, "_local_midnight", lambda _now, _coord=None: fake - 100.0)
    c = _mk_coord(
        intersecting=[
            {"start_ts": fake - 100.0, "end_ts": fake - 10.0,
             "mode": "heating", "is_transient": 0},
        ]
    )
    s = _mk_snap()
    a = s_mod._attrs_duty_cycle_today_pct(s, c)
    assert a["band"] == "saturated"


def test_idle_state_thermal_power_zero() -> None:
    """Thermal power should be 0.0 when state is idle, even with RPS=13."""
    from custom_components.daikin_cycle_ml.sensor import _value_thermal_power_live

    s = _mk_snap(state="idle")
    s.attrs["INV frequency (rps)"] = 13.0
    assert _value_thermal_power_live(s, None) == 0.0


def test_idle_state_cop_none() -> None:
    """COP sensors should be None when state is idle."""
    from custom_components.daikin_cycle_ml.sensor import (
        _value_cop_normalized_a7w35,
        _value_cop_vs_datasheet_pct,
    )

    s = _mk_snap(state="idle")
    s.cop_normalized_a7w35 = 4.5
    s.cop_vs_datasheet_pct = 100.0
    assert _value_cop_normalized_a7w35(s, None) is None
    assert _value_cop_vs_datasheet_pct(s, None) is None


def test_idle_state_cop_today_keeps_the_day_value() -> None:
    """#523: cop_today is the day's COP: it stays while idle.

    Contract changed: #285 (#310) blanked it with the live values when the
    compressor stopped, so "COP heating today" read unknown between runs
    (reported with 50 samples, COP 2.83). Live values still blank (above).
    """
    from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS

    s = _mk_snap(state="idle")
    s.cop_today = {"cop": 6.55}
    fn = next(d["value_fn"] for d in SENSOR_DEFS if d["key"] == "cop_today")
    assert fn(s, None) == 6.55
    s.cop_today = None
    assert fn(s, None) is None


def test_current_cycle_rps_zero_when_idle() -> None:
    """The current_cycle attrs must show rps=0 when idle."""
    from custom_components.daikin_cycle_ml.sensor import _attrs_current_cycle

    s = _mk_snap(state="idle")
    s.attrs["INV frequency (rps)"] = 13.0
    attrs = _attrs_current_cycle(s, None)
    assert attrs["rps"] == 0
