"""The existing quality rescore joins runtime events on the HA calendar."""
import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.engine.quality_scorer import rescore_history
from custom_components.daikin_cycle_ml.storage.db import CycleDB

_ZONE = ZoneInfo("Europe/Brussels")


def _day_at(ts: float) -> str:
    return datetime.fromtimestamp(ts, _ZONE).date().isoformat()


@pytest.mark.parametrize(("month", "day"), [(12, 22), (3, 29), (10, 25)])
async def test_first_quality_rescore_matches_ha_day_and_keeps_finalized_summary(monkeypatch, month, day):
    # Simulate the original UTC host/Brussels HA mismatch, regardless of runner TZ.
    monkeypatch.setattr(time, "localtime", time.gmtime)
    start = datetime(2026, month, day, 0, 20, tzinfo=_ZONE).timestamp()
    current_day = _day_at(start)
    prior_day = _day_at(start - 3600)
    db = CycleDB(":memory:", report_tz=_ZONE)
    await db.async_initialize()
    try:
        # Seed a genuine prior-day rollup, then mark it finalized using the
        # storage guard that protects retained historical summaries.
        earlier = start - 3600
        await db.async_insert_cycle({
            "start_ts": earlier, "end_ts": earlier + 1800, "duration_s": 1800,
            "mode": "heating", "quality_score": 42,
        })
        await db.async_rollup_day(prior_day)
        await db.async_set_model_state("retention.finalized_day." + prior_day, {"completed": True})
        begin = db._require()
        async def finalized_row():
            async with begin.execute("SELECT * FROM daily_summary WHERE day = ?", (prior_day,)) as cur:
                return dict(await cur.fetchone())

        saved_summary = await finalized_row()
        target = await db.async_insert_cycle({
            "start_ts": start, "end_ts": start + 1800, "duration_s": 1800,
            "mode": "heating", "quality_score": 44, "buh_used": True,
        })
        await db.async_set_model_state("runtime_acc." + current_day, {"buh_total_s": 720})
        c = SimpleNamespace(db=db, options={}, _report_day=_day_at)
        assert (await DaikinCycleMLCoordinator.async_rescore_history(c))["completed"]
        actual = await db.async_get_cycle_by_start_ts(start)
        assert target is not None and actual["id"] == target
        assert actual["quality_score"] == 70
        assert await finalized_row() == saved_summary
        await db.async_set_model_state("runtime_acc." + current_day, {"buh_total_s": 1800})
        assert await DaikinCycleMLCoordinator.async_rescore_history(c) == {"skipped": 1}
        assert (await db.async_get_cycle_by_start_ts(start))["quality_score"] == 70
        assert await finalized_row() == saved_summary
    finally:
        await db.async_close()


def test_quality_rescore_short_run_ratio_excludes_previous_ha_day(monkeypatch):
    monkeypatch.setattr(time, "localtime", time.gmtime)
    current = datetime(2026, 12, 22, 0, 20, tzinfo=_ZONE)
    earlier = (current - timedelta(hours=1)).timestamp()
    start = current.timestamp()
    rows = [
        {"id": 1, "start_ts": earlier, "end_ts": earlier + 600, "duration_s": 600, "mode": "heating"},
        {"id": 2, "start_ts": start, "end_ts": start + 1800, "duration_s": 1800, "mode": "heating"},
    ]
    assert rescore_history(rows)[2] == 80  # Legacy host-clock standalone default.
    assert rescore_history(rows, day_at=_day_at)[2] == 90
