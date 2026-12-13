"""Measured cycle statistics survive a merge and defrost alert rendering."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import coordinator as coordinator_module
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.engine.status_report import build_rich_alert
from custom_components.daikin_cycle_ml.ml.features import FEATURE_NAMES
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_v190_i7_pre_1_9_fixes import _coord_for_ctx, _snap

T0 = 1_780_000_000.0


@pytest.fixture
async def measurement_db(tmp_path: Path):
    db = CycleDB(tmp_path / "measurements.db")
    await db.async_open()
    await db.async_initialize()
    try:
        yield db
    finally:
        await db.async_close()


def _cycle(start: float, end: float, **values: Any) -> dict[str, Any]:
    return {
        "start_ts": T0 + start,
        "end_ts": T0 + end,
        "duration_s": end - start,
        "mode": "heating",
        **values,
    }


@pytest.mark.parametrize("raw", ["full", "partial", "none"])
async def test_merge_keeps_mode_appropriate_measurements(
    measurement_db: CycleDB, raw: str,
) -> None:
    db = measurement_db
    first = await db.async_insert_cycle(_cycle(
        0, 900, rps_max=32.0, dT_max=3.0, cop_avg=3.0,
        cop_sample_stdev=0.1, cop_sample_count=4, cop_confidence="high",
    ))
    second = await db.async_insert_cycle(_cycle(
        960, 1860, rps_max=66.0, dT_max=6.0, cop_avg=5.0,
        cop_sample_stdev=0.1, cop_sample_count=4, cop_confidence="high",
    ))
    assert first is not None and second is not None
    await db.async_insert_features(first, [999.0] * len(FEATURE_NAMES))
    await db.async_insert_features(second, [999.0] * len(FEATURE_NAMES))

    if raw in ("full", "partial"):
        for t in (30, 60, 120, 180):
            await db.async_insert_cop_sample({"ts": T0 + t, "cop": 3.0, "mode": "heating"})
        for t, flags in (
            (240, {"mode": "dhw"}),
            (270, {"is_transition_artifact": 1}),
            (300, {"boiler_active": True}),
        ):
            await db.async_insert_cop_sample({"ts": T0 + t, "cop": 8.0, "mode": "heating", **flags})
        # Same-mode data between the measured runs is not either run's sample.
        await db.async_insert_cop_sample({"ts": T0 + 930, "cop": 8.0, "mode": "heating"})
    if raw == "full":
        for t in (990, 1020, 1080, 1140):
            await db.async_insert_cop_sample({"ts": T0 + t, "cop": 5.0, "mode": "heating"})

    assert await db.async_merge_cycle_forward(second) == 1
    keeper = await db.async_get_cycle_by_start_ts(T0)
    assert keeper is not None
    assert keeper["duration_s"] == 1860
    assert keeper["cop_avg"] == 4.0
    assert keeper["cop_sample_count"] == 8
    assert keeper["cop_sample_stdev"] == pytest.approx((1.0 if raw == "full" else 1.01) ** 0.5)
    assert keeper["cop_confidence"] == ("medium" if raw == "full" else "low")
    assert keeper["rps_max"] == 66
    assert keeper["dT_max"] == 6.0
    latest = await db.async_get_latest_feature_vector()
    assert latest is not None
    vector = dict(zip(FEATURE_NAMES, latest["vector"], strict=True))
    assert latest["cycle_id"] == first
    assert vector["cop_avg"] == 4.0
    assert vector["rps_max"] == 66
    assert vector["duration_s"] == 1860


async def test_unknown_stored_cop_weight_does_not_destroy_measurement(
    measurement_db: CycleDB,
) -> None:
    db = measurement_db
    assert await db.async_insert_cycle(_cycle(0, 900, cop_avg=3.0))
    second = await db.async_insert_cycle(_cycle(960, 1860, cop_avg=5.0, cop_sample_count=4))
    assert second is not None
    assert await db.async_merge_cycle_forward(second) == 0
    first = await db.async_get_cycle_by_start_ts(T0)
    assert first is not None and first["cop_avg"] == 3.0
    assert await db.async_get_cycle_by_start_ts(T0 + 960) is not None


def _render_defrost(coord: DaikinCycleMLCoordinator) -> str:
    ctx = coord._build_alert_context(_snap())["defrost_excessive"]
    return build_rich_alert("defrost_excessive", "warning", ctx, emoji_enabled=False)


async def _defrost_rollup(
    db: CycleDB, cutoff: float, monkeypatch: pytest.MonkeyPatch,
) -> DaikinCycleMLCoordinator:
    monkeypatch.setattr(coordinator_module.time, "time", lambda: cutoff + 7 * 86400)
    coord = _coord_for_ctx()
    coord.db = db
    for name in ("_compute_db_retention_stale", "_compute_kmeans_stale", "_compute_energy_daily_anomaly"):
        monkeypatch.setattr(coord, name, AsyncMock(return_value={}))
    for name in ("_persist_energy_baseline", "_compute_avg_duration_7d_min", "_refresh_hmax_learned"):
        monkeypatch.setattr(coord, name, AsyncMock(return_value=None))
    await coord._refresh_7d_rollups()
    return coord


async def test_defrost_alert_renders_only_measured_in_window_seconds(
    measurement_db: CycleDB,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = measurement_db
    cutoff = T0 + 3600
    assert await db.async_insert_cycle(_cycle(
        0, 3900, defrost_used=True, defrost_s=300,
    ))  # timing before/after the cutoff is indeterminate
    assert await db.async_insert_cycle(_cycle(
        4100, 40100, defrost_used=True, defrost_s=360,
    ))
    assert await db.async_insert_cycle(_cycle(42000, 43000, defrost_s=0))
    assert await db.async_insert_cycle(_cycle(44000, 45000, defrost_used=True))
    duration = await db.async_defrost_duration_since(cutoff)
    assert duration == 360
    coord = await _defrost_rollup(db, cutoff, monkeypatch)
    assert "Defrost time (7 days): 6 min" in _render_defrost(coord)


async def test_unknown_legacy_defrost_duration_is_not_rendered(
    measurement_db: CycleDB,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert await measurement_db.async_insert_cycle(_cycle(0, 3600, defrost_used=True))
    duration = await measurement_db.async_defrost_duration_since(T0)
    assert duration is None
    coord = await _defrost_rollup(measurement_db, T0, monkeypatch)
    assert coord._defrost_7d_duration_s is None
    assert "Defrost time (7 days)" not in _render_defrost(coord)


async def test_filtering_known_artifacts_is_not_a_missing_raw_history(
    measurement_db: CycleDB,
) -> None:
    db = measurement_db
    assert await db.async_insert_cycle(_cycle(0, 900, cop_avg=6.0, cop_sample_count=4))
    second = await db.async_insert_cycle(_cycle(960, 1860, cop_avg=4.0, cop_sample_count=4))
    assert second is not None
    for t in (30, 60, 120, 180, 990, 1020, 1080, 1140):
        bad = t in (30, 60)
        await db.async_insert_cop_sample({
            "ts": T0 + t, "cop": 8.0 if bad else 4.0, "mode": "heating",
            "is_transition_artifact": bad,
        })
    assert await db.async_merge_cycle_forward(second) == 1
    keeper = await db.async_get_cycle_by_start_ts(T0)
    assert keeper is not None
    # The original four observations are still present for each segment.
    # Filtering two known artifacts doesn't justify reusing the old average.
    assert keeper["cop_avg"] == 4.0
    assert keeper["cop_sample_count"] == 6


@pytest.mark.parametrize(("count", "confidence"), [(2, "none"), (4, "low")])
async def test_stored_merge_estimate_does_not_invent_deviation(
    measurement_db: CycleDB, count: int, confidence: str,
) -> None:
    db = measurement_db
    assert await db.async_insert_cycle(_cycle(
        0, 900, cop_avg=3.0, cop_sample_count=count - 1, cop_confidence="high",
    ))
    second = await db.async_insert_cycle(_cycle(
        960, 1860, cop_avg=5.0, cop_sample_count=1, cop_sample_stdev=0.1,
    ))
    assert second is not None
    assert await db.async_merge_cycle_forward(second) == 1
    keeper = await db.async_get_cycle_by_start_ts(T0)
    assert keeper is not None
    assert keeper["cop_avg"] == pytest.approx((3.0 * (count - 1) + 5.0) / count)
    assert keeper["cop_sample_stdev"] is None
    assert keeper["cop_confidence"] == confidence


async def test_raw_merge_confidence_recomputes_above_threshold(
    measurement_db: CycleDB,
) -> None:
    db = measurement_db
    assert await db.async_insert_cycle(_cycle(0, 900))
    second = await db.async_insert_cycle(_cycle(960, 1860))
    assert second is not None
    for t in range(30, 390, 30):
        await db.async_insert_cop_sample({"ts": T0 + t, "cop": 4.0, "mode": "heating"})
    assert await db.async_merge_cycle_forward(second) == 1
    keeper = await db.async_get_cycle_by_start_ts(T0)
    assert keeper is not None and keeper["cop_confidence"] == "high"


async def test_merge_weighted_features_and_exact_defrost_boundary(
    measurement_db: CycleDB,
) -> None:
    db = measurement_db
    first = await db.async_insert_cycle(_cycle(
        0, 900, rps_avg=20.0, dT_avg=2.0, thermal_kw_avg=4.0, outdoor_temp=5.0,
        defrost_used=True, defrost_s=60.0,
    ))
    second = await db.async_insert_cycle(_cycle(
        960, 1260, rps_avg=36.0, dT_avg=6.0, thermal_kw_avg=8.0, outdoor_temp=9.0,
        defrost_used=True, defrost_s=120.0,
    ))
    assert first is not None and second is not None
    await db.async_insert_features(first, [-1.0] * len(FEATURE_NAMES))
    assert await db.async_merge_cycle_forward(second) == 1
    assert await db.async_defrost_duration_since(T0) == 180.0
    assert await db.async_defrost_duration_since(T0 + 1) is None
    keeper = await db.async_get_cycle_by_start_ts(T0)
    assert keeper is not None
    assert tuple(keeper[k] for k in ("rps_avg", "dT_avg", "thermal_kw_avg", "outdoor_temp")) == (
        24.0, 3.0, 5.0, 6.0,
    )
    latest = await db.async_get_latest_feature_vector()
    assert latest is not None
    vector = dict(zip(FEATURE_NAMES, latest["vector"], strict=True))
    assert vector["thermal_kw_avg"] == 5.0


async def test_merge_legacy_defrost_flag_and_measured_no_defrost_stays_unknown(
    measurement_db: CycleDB,
) -> None:
    db = measurement_db
    assert await db.async_insert_cycle(_cycle(0, 900, defrost_used=False, defrost_s=0.0))
    second = await db.async_insert_cycle(_cycle(960, 1860, defrost_used=True))
    assert second is not None
    assert await db.async_merge_cycle_forward(second) == 1
    keeper = await db.async_get_cycle_by_start_ts(T0)
    assert keeper is not None
    assert keeper["defrost_used"] == 1
    assert keeper["defrost_s"] is None
    assert await db.async_defrost_duration_since(T0) is None
