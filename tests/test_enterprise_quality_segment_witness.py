"""Historical quality re-score must use current persisted split evidence."""
from datetime import UTC, datetime

import pytest

from custom_components.daikin_cycle_ml.engine.quality_scorer import (
    CURRENT_QUALITY_VERSION,
    LEGACY_QUALITY_VERSION,
    rescore_history,
    score_cycle,
)
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from custom_components.daikin_cycle_ml.storage.quality_now import scores_now

T = datetime(2026, 12, 12, 12, tzinfo=UTC).timestamp()


def day_at(ts):
    return datetime.fromtimestamp(ts, UTC).date().isoformat()


def row(i, *, version=CURRENT_QUALITY_VERSION, split=False, gap=60):
    start = T + i * (600 + gap)
    return dict(id=i+1, start_ts=start, end_ts=start+600, duration_s=600, mode="heating",
                dT_max=6.0, quality_version=version, is_run_segment=int(split))


@pytest.mark.parametrize(("version", "split", "expected"), [
    (CURRENT_QUALITY_VERSION, False, (57, 38)),
    (CURRENT_QUALITY_VERSION, True, (100, 100)),
    # ALTER TABLE default 0 in a legacy DB is unknown evidence: keep original
    # contiguous-run reconstruction rather than invent a real historical stop.
    (LEGACY_QUALITY_VERSION, False, (100, 100)),
])
async def test_rescore_two_real_database_rows(version, split, expected):
    db = CycleDB(":memory:", report_tz=UTC)
    await db.async_initialize()
    try:
        # Valid production storage API; no fabricated telemetry or private data.
        for i in range(2):
            r=row(i, version=version, split=split)
            if version == CURRENT_QUALITY_VERSION:
                live = score_cycle(r, segment=split, off_time_s=None if split or i==0 else 60,
                                   short_cycle_ratio=0 if split else 100)
                assert live == expected[i]
            r["quality_score"]=expected[i]
            assert await db.async_insert_cycle(r) is not None
        stats=await db.async_rescore_all_cycles(lambda records, events: rescore_history(records, {}, events, day_at=day_at))
        assert stats["completed"] and stats["cycles"]==2
        async with db._require().execute("SELECT quality_score FROM cycles ORDER BY start_ts") as cursor:
            observed=tuple(r[0] for r in await cursor.fetchall())
        assert observed==expected
        assert stats["changed"]==0
    finally:
        await db.async_close()


def test_single_retained_current_segment_still_not_short_run():
    r=row(0, split=True)
    assert rescore_history([r], day_at=day_at)[1] == score_cycle(r,segment=True,short_cycle_ratio=0)==100


def test_unknown_current_flag_keeps_legacy_gap_inference():
    rows=[row(i) for i in range(2)]
    for r in rows:
        del r["is_run_segment"]
    assert rescore_history(rows,day_at=day_at)=={1:100,2:100}


def test_current_independent_stop_before_a_real_segment():
    rows=[row(0),row(1,split=True)]
    assert rescore_history(rows,day_at=day_at)=={1:57,2:71}


def test_legacy_positive_segment_is_evidence_without_a_neighbor():
    r=row(0, version=LEGACY_QUALITY_VERSION, split=True)
    assert rescore_history([r], day_at=day_at)[1] == 100


def test_display_rule_upgrade_does_not_invent_legacy_stops():
    runs=[row(i,version=LEGACY_QUALITY_VERSION) | {"dT_max":2.0,"quality_score":88} for i in range(2)]
    assert rescore_history(runs,day_at=day_at)=={1:88,2:88}
    assert scores_now(runs,{},UTC)=={1:100,2:100}
