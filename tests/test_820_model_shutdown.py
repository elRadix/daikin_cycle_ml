"""Graceful shutdown must keep model observations since the last checkpoint."""
import sqlite3
import time
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.daikin_cycle_ml.ml.adaptive_thresholds import AdaptiveThresholds
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline
from tests.test_443_ml_v2_wiring import _coord, _rec
from tests.test_443_ml_v2_wiring import db as db
from tests.test_v1120_db_first_cycle import _make_coord, _FakeSnap


async def test_graceful_shutdown_saves_model_observations_since_checkpoint(db):
    c = _make_coord()
    c.db = db
    c.adaptive = AdaptiveThresholds()
    c.baseline = BehaviourBaseline()
    c._maybe_rollup_cop_hourly = AsyncMock()
    # Reuse the production shutdown orchestration. Non-ML accumulator
    # state is irrelevant to this SQLite persistence check.
    async def nothing():
        pass

    c._persist_runtime_acc = nothing
    c._persist_energy_acc = nothing
    c._persist_detector_state = nothing
    await c.async_save_baseline_state()
    await c.async_save_adaptive_state()
    rec = _rec(time.time() - 3_600, 45, mode="heating")
    await c._process_new_cycle(rec, _FakeSnap())
    assert (c.baseline.total_samples(), c.adaptive.total_samples()) == (1, 1)
    assert await db.async_get_cycle_by_start_ts(rec["start_ts"]) is not None
    await c._async_handle_shutdown()
    await c._async_flush_accumulators()  # config-entry unload can follow STOP
    await db.async_close()
    await db.async_open()

    restored = _coord(db)
    restored.baseline = BehaviourBaseline.from_dict(await db.async_get_model_state("baseline_state"))
    assert await restored.async_load_adaptive_state()
    assert await db.async_get_cycle_by_start_ts(rec["start_ts"]) is not None
    assert (restored.baseline.total_samples(), restored.adaptive.total_samples()) == (1, 1)


async def test_idle_flush_does_not_replace_checkpoint(db):
    c = _coord(db)
    c.async_save_baseline_state = AsyncMock()
    c.async_save_adaptive_state = AsyncMock()
    c._persist_runtime_acc = AsyncMock()
    c._persist_energy_acc = AsyncMock()
    c._persist_detector_state = AsyncMock()
    await c._async_flush_accumulators()
    c.async_save_baseline_state.assert_not_awaited()
    c.async_save_adaptive_state.assert_not_awaited()


async def test_adaptive_flush_still_runs_when_baseline_save_raises(db):
    c = _coord(db)
    c._ml_cycle_seen = True
    c._persist_runtime_acc = AsyncMock()
    c._persist_energy_acc = AsyncMock()
    c._persist_detector_state = AsyncMock()
    c.async_save_baseline_state = AsyncMock(side_effect=RuntimeError("test failure"))
    c.async_save_adaptive_state = AsyncMock()
    await c._async_flush_accumulators()
    c.async_save_adaptive_state.assert_awaited_once()


async def test_busy_database_at_start_does_not_empty_the_learned_models(db):
    """#1738: a failed first read left empty models, which the next save stored."""
    learned = _coord(db)
    learned.baseline.update("heating", {"cop_avg": 4.0})
    learned.adaptive.observe_cycle("heating", 2_700.0)
    assert await learned.async_save_baseline_state() and await learned.async_save_adaptive_state()

    c = _coord(db)
    c.hass = MagicMock()
    c._baseline_save_unsub = None
    with patch.object(db, "async_get_model_state", side_effect=sqlite3.OperationalError("database is locked")):
        with patch("custom_components.daikin_cycle_ml.coordinator.async_track_time_interval"):
            await c.async_setup_baseline_persistence()
    assert await c.async_save_baseline_state() and await c.async_save_adaptive_state()

    again = _coord(db)
    again.baseline = BehaviourBaseline.from_dict(await db.async_get_model_state("baseline_state"))
    assert await again.async_load_adaptive_state()
    assert (again.baseline.total_samples(), again.adaptive.total_samples()) == (1, 1)
