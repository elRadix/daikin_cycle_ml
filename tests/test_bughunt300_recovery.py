"""Third audit: graceful shutdown and durable learning repair receipts."""
from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock

from custom_components.daikin_cycle_ml import coordinator as coord_mod
from custom_components.daikin_cycle_ml.const import (
    ML_V2_RELEARN_MARKER,
    MODEL_STATE_ADAPTIVE,
    OFF_RELEARN_MARKER,
)
from custom_components.daikin_cycle_ml.ml.adaptive_thresholds import (
    MAX_SAMPLES_PER_MODE,
    AdaptiveThresholds,
)
from tests.test_415_prod1_diag import _relearn_coord
from tests.test_443_ml_v2_wiring import _coord, _rec
from tests.test_443_ml_v2_wiring import db as db
from tests.test_508_period_reports_coordinator import _coord as _forecast_coord
from tests.test_v1120_shutdown_flush import _bare


async def test_shutdown_flush_keeps_forecast_progress_between_periodic_checkpoints(db):
    now = time.time()
    c = _forecast_coord(db)
    c.detector = coord_mod.CycleDetector()
    day = coord_mod._forecast_day(None, now)
    c._forecast_acc(day)["el"] = 4.0
    await c._persist_forecast_acc()
    c._forecast_acc(day)["el"] = 4.25
    c._forecast_from_midnight = True
    await c._async_handle_shutdown()
    await db.async_close()
    await db.async_open()
    restored = _forecast_coord(db)
    await restored._restore_forecast_acc(now)
    assert restored._forecast_acc(day)["el"] == 4.25
    assert restored._forecast_from_midnight


async def test_shutdown_drains_after_background_checkpoint_is_cancelled():
    c = _bare()
    c._persist_forecast_acc = AsyncMock()
    started = asyncio.Event()
    async def hold():
        started.set()
        await asyncio.Event().wait()
    c._persist_task = asyncio.create_task(hold())
    await started.wait()
    flush = asyncio.create_task(c._async_handle_shutdown())
    await asyncio.sleep(0)
    c._persist_task.cancel()
    await flush
    c._persist_runtime_acc.assert_awaited_once()
    c._persist_energy_acc.assert_awaited_once()
    c._persist_detector_state.assert_awaited_once()


async def test_off_relearn_retries_when_checkpoint_write_is_rejected(db):
    c = _relearn_coord(db)
    now = time.time()
    for i in range(2):
        await db.async_insert_cycle(_rec(now - 7200 * (2-i)))
    await c.async_save_adaptive_state()
    before = await db.async_get_model_state(MODEL_STATE_ADAPTIVE)
    conn = db._require()
    await conn.execute(f"""CREATE TRIGGER reject_off_relearn BEFORE INSERT ON model_state
        WHEN NEW.key = '{MODEL_STATE_ADAPTIVE}' BEGIN SELECT RAISE(FAIL, 'test'); END""")
    await conn.commit()
    assert await c._maybe_relearn_off_samples() is False
    assert await db.async_get_model_state(OFF_RELEARN_MARKER) is None
    assert await db.async_get_model_state(MODEL_STATE_ADAPTIVE) == before
    await conn.execute("DROP TRIGGER reject_off_relearn")
    await conn.commit()
    assert await c._maybe_relearn_off_samples() is True
    assert (await db.async_get_model_state(OFF_RELEARN_MARKER))["completed"] is True
    assert await db.async_get_model_state(MODEL_STATE_ADAPTIVE) == c.adaptive.to_dict()


def test_off_relearn_counts_only_retained_observations():
    at = AdaptiveThresholds()
    gaps = [60.0 + n for n in range(MAX_SAMPLES_PER_MODE + 5)]
    result = at.replace_off_samples({"heating": gaps, "dhw": [60.0]})
    assert result == MAX_SAMPLES_PER_MODE + 1
    assert at.sample_count("heating")["off"] == MAX_SAMPLES_PER_MODE
    assert at.to_dict()["off_min"]["heating"][0] == 65.0 / 60.0


async def test_ml_upgrade_marker_remains_unset_when_clusters_cannot_be_committed(db):
    c = _coord(db)
    now = time.time()
    for i in range(12):
        await db.async_insert_cycle(_rec(now - 7200 * (i + 1)))
    conn = db._require()
    await conn.execute("""CREATE TRIGGER reject_kmeans_relearn BEFORE INSERT ON model_state
       WHEN NEW.key = 'kmeans_state' BEGIN SELECT RAISE(FAIL, 'test'); END""")
    await conn.commit()
    assert await c._maybe_ml_v2_relearn() is False
    assert await db.async_get_model_state(ML_V2_RELEARN_MARKER) is None
    await conn.execute("DROP TRIGGER reject_kmeans_relearn")
    await conn.commit()
    assert await c._maybe_ml_v2_relearn() is True
    assert (await db.async_get_model_state(ML_V2_RELEARN_MARKER))["kmeans"]["ok"] is True


async def test_off_gap_relearn_excludes_future_and_nested_false_pauses(db):
    now = time.time()
    for start, end in ((now - 10000, now - 9000), (now - 9100, now - 9050),
                       (now - 8900, now - 8700), (now - 100, now + 100),
                       (now + 200, now + 400)):
        await db.async_insert_cycle({"start_ts": start, "end_ts": end,
                                     "duration_s": end-start, "mode": "heating", "quality_score": 95,
                                     "is_transient": 0})
    assert await db.async_cycle_off_gaps() == {"heating": [100.0]}


async def test_first_detector_read_failure_cannot_overwrite_running_cycle(db, monkeypatch):
    from custom_components.daikin_cycle_ml.const import DETECTOR_STATE_KEY
    from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector
    from homeassistant.helpers.update_coordinator import UpdateFailed
    from tests.test_417_restart_restore import _coord as running_coord
    from tests.test_417_restart_restore import _running_attrs

    start = time.time() - 1800
    before = CycleDetector({}, dhw_present=True)
    before.update(_running_attrs(), now=start, power_w=1500.0)
    await db.async_set_model_state(DETECTOR_STATE_KEY, before.to_dict())
    c = await running_coord(db, _running_attrs())
    original = db.async_get_model_state
    failed = False
    async def read(key, *args, **kwargs):
        nonlocal failed
        if key == DETECTOR_STATE_KEY and not failed:
            failed = True
            raise OSError("temporary detector read failure")
        return await original(key, *args, **kwargs)
    monkeypatch.setattr(db, "async_get_model_state", read)
    import pytest
    with pytest.raises(UpdateFailed):
        await c._async_update_data()
    assert (await original(DETECTOR_STATE_KEY))["start_ts"] == start
    await c._async_update_data()
    assert c.detector.snapshot()["start_ts"] == start


async def test_capacity_learning_does_not_read_future_cop_samples(db):
    now = time.time()
    sample = {"cop": 3.1, "lwt": 35.0, "outdoor": -7.0, "mode": "heating",
              "flow_lmin": 26.4, "thermal_kw": 9.2, "power_w": 2970.0, "rps": 61.0}
    for stamp in (now - 300, now + 3600):
        assert await db.async_insert_cop_sample({**sample, "ts": stamp})
    rows = await db.async_hmax_samples(now - 3600)
    assert rows == [(now - 300, -7.0, 35.0, 9.2, 61.0, 0)]


async def test_speed_learning_does_not_read_future_runs(db):
    now = time.time()
    conn = db._require()
    for start, end, avg, peak in ((now - 7200, now - 3600, 40, 60), (now - 2000, now + 2000, 80, 120)):
        await conn.execute("INSERT INTO cycles (start_ts,end_ts,duration_s,mode,rps_avg,rps_max,is_transient) "
                           "VALUES (?,?,?,?,?,?,?)", (start,end,end-start,"heating",avg,peak,0))
    await conn.commit()
    assert await db.async_rps_since(now - 86400) == [(40.0, 60.0)]
