"""BUH during a defrost (and the 15 minutes the water needs to recover)
belongs to the defrost: the unit protects the water, nothing to act on.

prod-1 (v1.37.0, 2026-12-05): the backup heater ran 9 min today, all of it
inside 3 defrosts; the Efficiency card said "Backup heater in use / keep the
water below 55 °C" while the defrosts were within the datasheet limits."""
from __future__ import annotations

from typing import Any

import pytest

from custom_components.daikin_cycle_ml import coordinator as coord_mod
from custom_components.daikin_cycle_ml import sensor as sensor_mod
from custom_components.daikin_cycle_ml.const import DEFROST_BUH_RECOVERY_S
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.engine import quality_scorer as qs
from custom_components.daikin_cycle_ml.engine import report_compare as rc
from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector
from custom_components.daikin_cycle_ml.storage.db import CycleDB

BUH, DFR = "BUH Step1", "Defrost Operation"


def _coord() -> Any:
    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.db = None
    c.options = {}
    c._last_runtime_tick_ts = 1_000_000.0
    return c


def test_coordinator_splits_buh_in_and_outside_defrost() -> None:
    c = _coord()
    t = 1_000_000.0
    seq = [  # (BUH, defrost) every 30 s
        (1, 1), (1, 1),                       # during the defrost: 60 s
        (1, 0), (1, 0),                       # recovery right after: 60 s
    ]
    for i, (b, d) in enumerate(seq, start=1):
        c._tick_buh_and_defrost({BUH: b, DFR: d}, t + 30.0 * i)
    assert c._buh_total_s == 120.0 and c._buh_defrost_s == 120.0
    later = t + 120.0 + DEFROST_BUH_RECOVERY_S + 60.0               # long after: real BUH use
    c._last_runtime_tick_ts = later - 30.0
    c._tick_buh_and_defrost({BUH: 1, DFR: 0}, later)
    assert c._buh_total_s == 150.0 and c._buh_defrost_s == 120.0
    c._last_runtime_tick_ts = later
    c._tick_buh_and_defrost({BUH: 1, DFR: "unavailable"}, later + 30.0)  # unknown: last known (off)
    assert c._buh_defrost_s == 120.0
    snap = c.runtime_snapshot
    assert snap["buh_defrost_s"] == 120.0


def test_sensor_attrs_carry_the_split() -> None:
    assert sensor_mod._buh_defrost_split({"buh_defrost_s": 540.0}, 541, 541) == {
        "defrost_s": 540, "outside_defrost_s": 1}
    # a native total in minutes: the computed share is applied to it
    assert sensor_mod._buh_defrost_split({"buh_defrost_s": 300.0}, 1200, 600) == {
        "defrost_s": 600, "outside_defrost_s": 600}
    assert sensor_mod._buh_defrost_split({}, 60, 0) == {"defrost_s": 0, "outside_defrost_s": 60}


def test_alert_ratio_leaves_defrost_buh_out() -> None:
    rows = [{"day": "2026-12-05", "total_duration_s": 6000.0}]
    ev = {"2026-12-05": {"buh_min": 9.0, "buh_defrost_min": 9.0}}
    assert coord_mod._buh_time_ratio(rows, ev) == 0.0
    ev = {"2026-12-05": {"buh_min": 30.0, "buh_defrost_min": 10.0}}
    assert coord_mod._buh_time_ratio(rows, ev) == pytest.approx(0.2)
    assert coord_mod._buh_time_ratio(rows, {"2026-12-05": {"buh_min": 10.0}}) == 0.1  # older rows


def test_detector_scores_no_buh_inside_a_defrost() -> None:
    d = CycleDetector({})
    d._tick_dt = 30.0
    for i, (b, df) in enumerate([(1, 1), (1, 1), (1, 0)]):
        d._now = 1000.0 + 30.0 * i
        d._accumulate({BUH: b, DFR: df})
    assert d._buh_s == 0.0 and not d._buh_used and d._defrost_s == 60.0
    d._now = 1060.0 + DEFROST_BUH_RECOVERY_S + 1
    d._accumulate({BUH: 1, DFR: 0})
    assert d._buh_s == 30.0 and d._buh_used


async def test_db_events_by_day_have_the_defrost_minutes(tmp_path: Any) -> None:
    db = CycleDB(str(tmp_path / "b.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        await db.async_set_model_state("runtime_acc.2026-12-05", {"buh_total_s": 541.0, "buh_defrost_s": 600.0,
                                                                  "defrost_count": 3})
        await db.async_set_model_state("runtime_acc.2026-12-04", {"buh_total_s": 120.0})
        ev = await db.async_runtime_events_by_day()
    finally:
        await db.async_close()
    assert ev["2026-12-05"] == {"buh_min": 9.0, "buh_defrost_min": 9.0, "defrost_events": 3}
    assert ev["2026-12-04"]["buh_defrost_min"] == 0.0


def test_reports_grade_only_buh_outside_defrost() -> None:
    days = [{"data": {"runtime_s": 3600, "buh_min": 9.0, "buh_defrost_min": 9.0}},
            {"data": {"runtime_s": 3600, "buh_min": 6.0, "buh_defrost_min": 1.0}}]
    agg = pr.aggregate(days, n_days_in_period=2)
    assert agg["buh_min"] == 15.0 and agg["buh_defrost_min"] == 10.0
    d = rc.derived({"runtime_h": 10.0, "buh_min": 15.0, "buh_defrost_min": 10.0}, "mode")
    assert d["buh_share_pct"] == pytest.approx(round(100 * 5 / 600, 1))
    assert rc.derived({"runtime_h": 10.0, "buh_min": 9.0, "buh_defrost_min": 9.0}, "mode")["buh_share_pct"] == 0.0


def test_quality_estimate_skips_defrost_buh() -> None:
    import time
    ts = time.mktime((2026, 12, 5, 10, 0, 0, 0, 0, -1))
    rows = [{"id": 1, "start_ts": ts, "duration_s": 3600.0, "buh_used": True}]
    assert qs._estimate_buh_s(rows, {"2026-12-05": {"buh_min": 9.0, "buh_defrost_min": 9.0}}) == {1: 0.0}
    assert qs._estimate_buh_s(rows, {"2026-12-05": {"buh_min": 9.0, "buh_defrost_min": 4.0}}) == {1: 300.0}
