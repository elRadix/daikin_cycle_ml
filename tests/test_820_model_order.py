"""Deterministic probes for gaps outside the completed-observation checkpoint."""

import asyncio
from unittest.mock import AsyncMock
import pytest

from custom_components.daikin_cycle_ml.const import MODEL_STATE_ADAPTIVE
from custom_components.daikin_cycle_ml.ml.adaptive_thresholds import AdaptiveThresholds
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline
from tests.test_443_ml_v2_wiring import _rec
from tests.test_443_ml_v2_wiring import db as db
from tests.test_v1120_db_first_cycle import _FakeSnap, _make_coord

FIRST = 1767952800.0
LATER = FIRST + 7200


def _live(db):
    c = _make_coord()
    c.db = db
    c.adaptive = AdaptiveThresholds()
    c.baseline = BehaviourBaseline()
    c._maybe_rollup_cop_hourly = AsyncMock()
    return c


async def test_paused_relearn_does_not_overwrite_later_live_checkpoint(db, monkeypatch):
    c = _live(db)
    await c._process_new_cycle(_rec(FIRST), _FakeSnap())
    c.async_run_kmeans = AsyncMock(return_value={})
    # Limit the retained replay to its initial input; no clock dependence.
    original_fetch = db.async_fetch_cycles_for_relearn
    monkeypatch.setattr(db, "async_fetch_cycles_for_relearn",
                        AsyncMock(return_value=await original_fetch(days=2000)))
    publish = db.async_publish_relearn_models
    entered, resume = asyncio.Event(), asyncio.Event()

    async def hold_first(baseline, adaptive):
        if not entered.is_set():
            entered.set()
            await resume.wait()
        return await publish(baseline, adaptive)

    monkeypatch.setattr(db, "async_publish_relearn_models", hold_first)
    task = asyncio.create_task(c.async_relearn_models())
    await asyncio.wait_for(entered.wait(), 2)
    live = asyncio.create_task(c._process_new_cycle(_rec(LATER), _FakeSnap()))
    try:
        # Without serialization the concurrent live event can reach its own
        # checkpoint while the older replay is waiting for storage.
        with_timeout = asyncio.wait({live}, timeout=0.1)
        await with_timeout
    finally:
        resume.set()
        await asyncio.gather(task, live)
    assert await db.async_get_cycle_by_start_ts(LATER) is not None
    restored = AdaptiveThresholds.from_dict(await db.async_get_model_state(MODEL_STATE_ADAPTIVE))
    assert c.baseline.total_samples() == c.adaptive.total_samples() == restored.total_samples() == 2


async def test_cancelled_relearn_releases_ordering_and_allows_next_cycle(db, monkeypatch):
    first_entry = _live(db)
    second_entry = _live(None)
    await first_entry._process_new_cycle(_rec(FIRST), _FakeSnap())
    original_fetch = db.async_fetch_cycles_for_relearn
    monkeypatch.setattr(
        db, "async_fetch_cycles_for_relearn",
        AsyncMock(return_value=await original_fetch(days=2000)),
    )
    publish = db.async_publish_relearn_models
    entered = asyncio.Event()
    parked = asyncio.Event()

    async def hold_first(baseline, adaptive):
        if not entered.is_set():
            entered.set()
            await parked.wait()
        await publish(baseline, adaptive)

    monkeypatch.setattr(db, "async_publish_relearn_models", hold_first)
    task = asyncio.create_task(first_entry.async_relearn_models())
    try:
        await asyncio.wait_for(entered.wait(), 2)
        assert not second_entry._model_state_lock().locked()
        await asyncio.wait_for(second_entry._process_new_cycle(_rec(LATER), _FakeSnap()), 2)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    await asyncio.wait_for(first_entry._process_new_cycle(_rec(LATER), _FakeSnap()), 2)
    assert first_entry.baseline.total_samples() == first_entry.adaptive.total_samples() == 2
    assert (await db.async_get_model_state(MODEL_STATE_ADAPTIVE)) == first_entry.adaptive.to_dict()
    assert second_entry.baseline.total_samples() == 1
