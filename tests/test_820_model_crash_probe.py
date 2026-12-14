"""Saved learner history and retained raw replay are intentionally different."""
from datetime import datetime
from unittest.mock import AsyncMock

from freezegun import freeze_time

from custom_components.daikin_cycle_ml.const import MODEL_STATE_ADAPTIVE
from custom_components.daikin_cycle_ml.ml.adaptive_thresholds import AdaptiveThresholds
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline
from custom_components.daikin_cycle_ml.storage.store import CycleStore
from tests.test_443_ml_v2_wiring import _coord, _rec
from tests.test_443_ml_v2_wiring import db as db
from tests.test_v1120_db_first_cycle import _make_coord, _FakeSnap


async def test_checkpoint_retains_observations_when_source_cycles_age_out(db):
    c = _make_coord()
    c.db = db
    c.adaptive = AdaptiveThresholds()
    c.baseline = BehaviourBaseline()
    c._maybe_rollup_cop_hourly = AsyncMock()
    c._persist_runtime_acc = AsyncMock()
    c._persist_energy_acc = AsyncMock()
    c._persist_detector_state = AsyncMock()
    old = datetime.fromisoformat("2026-01-01T10:00:00+00:00").timestamp()
    recent = datetime.fromisoformat("2026-01-09T10:00:00+00:00").timestamp()
    for start in (old, recent):
        await c._process_new_cycle(_rec(start), _FakeSnap())
    await c._async_handle_shutdown()
    with freeze_time("2026-01-10T12:00:00Z"):
        await db.async_run_maintenance(cycle_retention_days=2, model_state_retention_days=1, vacuum=False)
        await db.async_close()
        await db.async_open()
        assert await db.async_get_cycle_by_start_ts(old) is None
        assert await db.async_get_cycle_by_start_ts(recent) is not None
        restored = _coord(db)
        restored.baseline = BehaviourBaseline.from_dict(await db.async_get_model_state("baseline_state"))
        assert await restored.async_load_adaptive_state()
        assert restored.baseline.total_samples() == restored.adaptive.total_samples() == 2
        expected = c.adaptive.to_dict()
        assert await db.async_get_model_state(MODEL_STATE_ADAPTIVE) == expected
        result = await restored.async_relearn_models(days=90)
        assert result["cycles"] == result["samples"] == result["adaptive_runs"] == 1


async def test_completed_cycle_observation_survives_without_application_shutdown(db):
    c = _make_coord()
    c.db = db
    c.adaptive = AdaptiveThresholds()
    c.baseline = BehaviourBaseline()
    c._maybe_rollup_cop_hourly = AsyncMock()
    with freeze_time("2026-01-10T12:00:00Z"):
        start = datetime.fromisoformat("2026-01-10T09:00:00+00:00").timestamp()
        await c._process_new_cycle(_rec(start), _FakeSnap())
        assert (c.baseline.total_samples(), c.adaptive.total_samples()) == (1, 1)
        assert await c.async_save_baseline_state()
        assert await c.async_save_adaptive_state()
        later = start + 7_200
        await c._process_new_cycle(_rec(later), _FakeSnap())
        assert (c.baseline.total_samples(), c.adaptive.total_samples()) == (2, 2)
        assert await db.async_get_cycle_by_start_ts(later) is not None
        await c._process_new_cycle(_rec(later), _FakeSnap())
        assert (c.baseline.total_samples(), c.adaptive.total_samples()) == (2, 2)
        # Reopen SQLite without running any coordinator flush or interval save.
        # This models loss of coordinator memory, not a physical power cut.
        await db.async_close()
        await db.async_open()
        restored = _coord(db)
        restored.baseline = BehaviourBaseline.from_dict(
            await db.async_get_model_state("baseline_state")
        )
        assert await restored.async_load_adaptive_state()
        assert (restored.baseline.total_samples(), restored.adaptive.total_samples()) == (2, 2)



async def test_failed_live_checkpoint_keeps_previous_pair_and_raw_cycle(db):
    c = _make_coord()
    c.db = db
    c.adaptive = AdaptiveThresholds()
    c.baseline = BehaviourBaseline()
    c._maybe_rollup_cop_hourly = AsyncMock()
    with freeze_time("2026-01-10T12:00:00Z"):
        start = datetime.fromisoformat("2026-01-10T08:00:00+00:00").timestamp()
        await c._process_new_cycle(_rec(start), _FakeSnap())
        keys = ("baseline_state", MODEL_STATE_ADAPTIVE)
        before = [await db.async_get_model_state(key) for key in keys]
        assert all(before)
        conn = db._require()
        await conn.execute(f"""
            CREATE TRIGGER reject_live_checkpoint BEFORE INSERT ON model_state
            WHEN NEW.key = '{MODEL_STATE_ADAPTIVE}' BEGIN
                SELECT RAISE(FAIL, 'test checkpoint save failure');
            END
        """)
        await conn.commit()

        later = start + 7_200
        await c._process_new_cycle(_rec(later), _FakeSnap())
        assert await db.async_get_cycle_by_start_ts(later) is not None
        assert [await db.async_get_model_state(key) for key in keys] == before
        # A later successful publication can include both in-memory observations.
        await conn.execute("DROP TRIGGER reject_live_checkpoint")
        await conn.commit()
        await c._process_new_cycle(_rec(later + 5_400), _FakeSnap())
        assert [await db.async_get_model_state(key) for key in keys] == [
            c.baseline.to_dict(), c.adaptive.to_dict(),
        ]
        assert (c.baseline.total_samples(), c.adaptive.total_samples()) == (3, 3)


async def test_transient_live_cycle_does_not_checkpoint_models(db):
    c = _make_coord()
    c.db = db
    c.adaptive = AdaptiveThresholds()
    c.baseline = BehaviourBaseline()
    c._maybe_rollup_cop_hourly = AsyncMock()
    with freeze_time("2026-01-10T12:00:00Z"):
        start = datetime.fromisoformat("2026-01-10T08:00:00+00:00").timestamp()
        await c._process_new_cycle(_rec(start, is_transient=True), _FakeSnap())
        assert await db.async_get_cycle_by_start_ts(start) is not None
        assert await db.async_get_model_state("baseline_state") is None
        assert await db.async_get_model_state(MODEL_STATE_ADAPTIVE) is None


async def test_forward_merged_live_cycle_keeps_single_checkpoint(db):
    c = _make_coord()
    c.store = CycleStore()
    c.db = db
    c.adaptive = AdaptiveThresholds()
    c.baseline = BehaviourBaseline()
    c._maybe_rollup_cop_hourly = AsyncMock()
    with freeze_time("2026-01-10T12:00:00Z"):
        start = datetime.fromisoformat("2026-01-10T08:00:00+00:00").timestamp()
        first = _rec(start, cop_sample_count=4)
        await c._process_new_cycle(first, _FakeSnap())
        keys = ("baseline_state", MODEL_STATE_ADAPTIVE)
        before = [await db.async_get_model_state(key) for key in keys]
        second = _rec(first["end_ts"] + 30, cop_sample_count=4)
        await c._process_new_cycle(second, _FakeSnap())
        assert await db.async_get_cycle_by_start_ts(second["start_ts"]) is None
        keeper = await db.async_get_cycle_by_start_ts(start)
        assert keeper is not None and keeper["end_ts"] == second["end_ts"]
        assert [await db.async_get_model_state(key) for key in keys] == before
        assert (c.baseline.total_samples(), c.adaptive.total_samples()) == (1, 1)
