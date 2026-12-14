"""Relearn must not claim completion when a learner cannot be committed."""
import time

import pytest

from custom_components.daikin_cycle_ml.const import ML_V2_RELEARN_MARKER, MODEL_STATE_ADAPTIVE
from custom_components.daikin_cycle_ml.services import _do_recompute_baseline
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_443_ml_v2_wiring import _coord, _rec
from tests.test_443_ml_v2_wiring import db as db


@pytest.mark.parametrize("rejected_key", ["baseline_state", MODEL_STATE_ADAPTIVE])
async def test_relearn_marker_and_learners_are_unchanged_on_write_failure(db, rejected_key):
    c = _coord(db)
    rec = _rec(time.time() - 3_600)
    await db.async_insert_cycle(rec)
    c.adaptive.observe_cycle("heating", None, 420)
    c.adaptive.observe_day(12)
    await c.async_save_baseline_state()
    await c.async_save_adaptive_state()
    keys = ("baseline_state", MODEL_STATE_ADAPTIVE)
    before = [await db.async_get_model_state(key) for key in keys]
    conn = db._require()
    await conn.execute(f"""
        CREATE TRIGGER reject_relearn BEFORE INSERT ON model_state
        WHEN NEW.key = '{rejected_key}' BEGIN
            SELECT RAISE(FAIL, 'test checkpoint save failure');
        END
    """)
    await conn.commit()

    assert await c._maybe_ml_v2_relearn() is False
    manual = await _do_recompute_baseline(c, days=30)
    assert manual == {"computed": False, "reason": "persist_failed", "days": 30, "cycles": 1, "samples": 0}
    assert [c.baseline.to_dict(), c.adaptive.to_dict()] == before
    await db.async_close()
    await db.async_open()
    assert await db.async_get_model_state(ML_V2_RELEARN_MARKER) is None
    assert [await db.async_get_model_state(key) for key in keys] == before

    conn = db._require()
    await conn.execute("DROP TRIGGER reject_relearn")
    await conn.commit()
    assert await c._maybe_ml_v2_relearn() is True
    assert (await db.async_get_model_state(ML_V2_RELEARN_MARKER))["completed"] is True
    baseline, adaptive = [await db.async_get_model_state(key) for key in keys]
    assert baseline == c.baseline.to_dict()
    assert adaptive == c.adaptive.to_dict()
    assert adaptive["run_min"] == {"heating": [45.0]}
    assert adaptive["off_min"] == {"heating": [7.0]}
    assert adaptive["daily_cycles"] == [12]
    assert await c._maybe_ml_v2_relearn() is False


async def test_pair_publication_supports_in_memory_database():
    db = CycleDB(":memory:")
    await db.async_initialize()
    try:
        await db.async_publish_relearn_models({"x": 1}, {"y": 2})
        assert await db.async_get_model_state("baseline_state") == {"x": 1}
        assert await db.async_get_model_state(MODEL_STATE_ADAPTIVE) == {"y": 2}
    finally:
        await db.async_close()
