"""Co-fire provenance stays attached to merged measurements used for training."""
from __future__ import annotations

import time

import pytest

from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline
from custom_components.daikin_cycle_ml.ml.kmeans_v2 import train
from custom_components.daikin_cycle_ml.storage.db import CycleDB

COUNTERS = ("boiler_contribution_samples", "boiler_heat_samples", "boiler_dhw_samples")


@pytest.fixture
async def db(tmp_path):
    database = CycleDB(tmp_path / "cofire.db")
    await database.async_open()
    await database.async_initialize()
    try:
        yield database
    finally:
        await database.async_close()


def _cycle(start, *, mode="heating", seconds=1800, thermal_kw=5.0, counts=(0, 0, 0), transient=False):
    return {
        "start_ts": start, "end_ts": start + seconds, "duration_s": seconds,
        "mode": mode, "thermal_kw_avg": thermal_kw, "is_transient": transient,
        **dict(zip(COUNTERS, counts, strict=True)),
    }


@pytest.mark.parametrize(("first_counts", "second_counts"), [
    ((0, 0, 0), (8, 8, 0)),
    ((8, 8, 0), (0, 0, 0)),
    ((2, 1, 1), (8, 6, 2)),
    ((0, 0, 0), (0, 0, 0)),
])
async def test_adjacent_merge_preserves_eligibility(db, first_counts, second_counts):
    start = time.time() - 5000
    for i in range(11):
        assert await db.async_insert_cycle(_cycle(start - 43200 + i * 3600))
    keep_id = await db.async_insert_cycle(_cycle(start, counts=first_counts))
    new_id = await db.async_insert_cycle(_cycle(start + 1830, thermal_kw=16.0, counts=second_counts))
    assert keep_id and new_id
    assert await db.async_merge_cycle_forward(new_id) == 1
    rows = await db.async_fetch_cycles_for_relearn()
    keeper = next(row for row in rows if row["id"] == keep_id)
    expected = tuple(sum(counts) for counts in zip(first_counts, second_counts, strict=True))
    assert len(rows) == 12 and keeper["duration_s"] == 3630 and keeper["thermal_kw_avg"] == 10.5
    assert tuple(keeper[name] for name in COUNTERS) == expected
    model = train(rows)
    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.options = {}
    c.baseline = BehaviourBaseline()
    result = c._ml_score_cycle(keeper, "heating", cop_avg=None, lwt_avg=None)
    if expected[0]:
        assert model["modes"] == {}  # only eleven pure observations available
        assert result.details == {"reason": "co_fire"}
        assert c.baseline.sample_count("heating") == 0
    else:
        assert model["modes"]["heating"]["n"] == 12
        assert c.baseline.sample_count("heating") == 1


@pytest.mark.parametrize(("bridge_mode", "expected"), [
    ("dhw", (0, 0, 0)), ("heating", (4, 1, 3)),
])
async def test_bridge_only_counts_contributing_mode(db, bridge_mode, expected):
    start = time.time() - 5000
    keeper_id = await db.async_insert_cycle(_cycle(start))
    bridge_id = await db.async_insert_cycle(_cycle(start + 1810, mode=bridge_mode, seconds=30,
                                                   counts=(4, 1, 3), transient=True))
    newest = await db.async_insert_cycle(_cycle(start + 1850))
    assert keeper_id and bridge_id and newest
    if bridge_mode == "heating":
        assert await db.async_merge_cycle_forward(newest) == 2
    else:
        # Forward selection already rejects this bridge. Exercise the
        # shared merge primitive too, to verify consistent mode filtering.
        assert await db.async_merge_cycle_forward(newest) == 0
        assert await db._apply_merge(
            keeper_id, start, start + 3650, [bridge_id, newest], conn=db._require(),
        ) == 2
    keeper = await db.async_get_cycle_by_start_ts(start)
    assert keeper is not None
    assert tuple(keeper[name] for name in COUNTERS) == expected


@pytest.mark.parametrize(("legacy", "expected"), [
    ("no_columns", None), ("only_total", 8), ("unknown", (8, None, None)),
    ("unknown_and_no_evidence", (None, None, None)),
])
async def test_merge_skips_absent_legacy_counters_without_reconstructing_missing_evidence(db, legacy, expected):
    start = time.time() - 5000
    assert await db.async_insert_cycle(_cycle(start))
    counts = (8, 0, 0) if legacy in ("only_total", "unknown") else (0, 0, 0)
    new_id = await db.async_insert_cycle(_cycle(start + 1830, counts=counts))
    assert new_id
    conn = db._require()
    if legacy in ("no_columns", "only_total"):
        for name in COUNTERS if legacy == "no_columns" else COUNTERS[1:]:
            await conn.execute(f"ALTER TABLE cycles DROP COLUMN {name}")
    else:
        await conn.execute(
            "UPDATE cycles SET boiler_contribution_samples=NULL, boiler_heat_samples=NULL, boiler_dhw_samples=NULL "
            "WHERE start_ts=?", (start,),
        )
    await conn.commit()
    assert await db.async_merge_cycle_forward(new_id) == 1
    keeper = await db.async_get_cycle_by_start_ts(start)
    assert keeper is not None
    if legacy == "no_columns":
        assert all(name not in keeper for name in COUNTERS)
    elif legacy == "only_total":
        assert keeper[COUNTERS[0]] == expected
        assert all(name not in keeper for name in COUNTERS[1:])
    else:
        assert tuple(keeper[name] for name in COUNTERS) == expected
