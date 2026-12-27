"""Stable backports: a failed read is not an empty database."""
from __future__ import annotations

from copy import deepcopy
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.daikin_cycle_ml.const import MODEL_STATE_ADAPTIVE
from custom_components.daikin_cycle_ml.coordinator import _forecast_day
from custom_components.daikin_cycle_ml.ml.adaptive_thresholds import AdaptiveThresholds
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline
from tests.test_52e_coordinator_coverage import _mk
from tests.test_547_weather_forecast import T0, _forecast_coord


@pytest.mark.asyncio
async def test_failed_model_restore_never_replaces_existing_checkpoint(monkeypatch):
    c = _mk()
    baseline = BehaviourBaseline()
    adaptive = AdaptiveThresholds(min_samples=20)
    for _ in range(24):
        baseline.update("heating", {"cop_avg": 4.0})
        adaptive.observe_cycle("heating", 720, 360)
    records = {"baseline_state": baseline.to_dict(), MODEL_STATE_ADAPTIVE: adaptive.to_dict()}
    original = deepcopy(records)
    outage = True

    async def read(key, **_kwargs):
        if outage:
            raise OSError("temporarily unavailable")
        return deepcopy(records.get(key))

    async def write(key, value):
        records[key] = deepcopy(value)
    c.db.async_get_model_state = AsyncMock(side_effect=read)
    c.db.async_set_model_state = AsyncMock(side_effect=write)
    c.db.async_ensure_cluster_column = AsyncMock()
    for name in (
        "_restore_detector_once", "_restore_runtime_acc", "_restore_energy_acc",
        "_restore_forecast_acc", "_maybe_backfill_daily_summary",
        "_maybe_repair_midnight_heat", "_maybe_backfill_reports",
        "_maybe_rebuild_building", "_maybe_fill_room_statistics",
        "_load_kmeans_state", "_heal_ml_state", "_maybe_rollup_cop_hourly",
    ):
        setattr(c, name, AsyncMock())
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.async_track_time_interval", MagicMock())
    await c.async_setup_baseline_persistence()
    await c._async_baseline_save_callback(None)
    assert records == original
    assert not await c.async_save_baseline_state()
    assert not await c.async_save_adaptive_state()
    assert not await c._maybe_relearn_off_samples()
    assert not await c._maybe_ml_v2_relearn()
    assert (await c.async_relearn_models())["reason"] == "stored_learning_unread"
    outage = False
    await c._async_baseline_save_callback(None)
    assert records == original
    assert c.baseline.total_samples() == 24
    assert c.adaptive.total_samples() == adaptive.total_samples()
    c.baseline.update("heating", {"cop_avg": 5.0})
    c.adaptive.observe_cycle("heating", 900, 600)
    assert await c.async_save_baseline_state()
    assert await c.async_save_adaptive_state()
    assert BehaviourBaseline.from_dict(records["baseline_state"]).total_samples() == 25
    assert AdaptiveThresholds.from_dict(records[MODEL_STATE_ADAPTIVE]).total_samples() > adaptive.total_samples()


@pytest.mark.asyncio
async def test_forecast_retry_preserves_prior_day_progress(monkeypatch):
    now = T0 + 3600
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.time.time", lambda: now)
    c = _forecast_coord({}, zone="UTC")
    day = _forecast_day(c.hass, now)
    c._forecast_start = None
    original = {
        "start": day.today, "zone": day.zone_key,
        "totals": {"el": 12.5, "th": 40.0, "dhw": 1.0, "cooling": 0.0},
        "hours": {"0": {"el": 12.5, "th": 40.0, "out_s": 3600.0, "out_sum": 36000.0}},
        "from_midnight": True,
    }
    c.db.async_get_model_state = AsyncMock(side_effect=OSError("database busy"))
    await c._restore_forecast_acc(now)
    c._forecast_acc(day)["el"] = 0.2
    await c._persist_forecast_acc()
    c.db.async_set_model_state.assert_not_awaited()
    c.db.async_get_model_state.side_effect = None
    c.db.async_get_model_state.return_value = deepcopy(original)
    await c._persist_forecast_acc()
    key, payload = c.db.async_set_model_state.await_args.args
    assert key == "forecast_acc"
    assert payload["totals"]["el"] == 12.5
    assert payload["hours"] == original["hours"]
    assert not payload["from_midnight"]  # the intervening unsaved gap is not complete
    c._forecast_acc(day)["el"] += 0.1
    await c._persist_forecast_acc()
    assert c.db.async_set_model_state.await_args.args[1]["totals"]["el"] == pytest.approx(12.6)


@pytest.mark.parametrize("unread_key", ["baseline_state", MODEL_STATE_ADAPTIVE])
async def test_failed_model_does_not_block_independent_healthy_checkpoint(unread_key):
    c = _mk()
    c._baseline_unread = unread_key == "baseline_state"
    c._adaptive_unread = unread_key == MODEL_STATE_ADAPTIVE
    c.db.async_get_model_state = AsyncMock(side_effect=OSError("still busy"))
    c.db.async_set_model_state = AsyncMock()
    assert await c.async_save_baseline_state() is (unread_key != "baseline_state")
    assert await c.async_save_adaptive_state() is (unread_key != MODEL_STATE_ADAPTIVE)
    c.db.async_set_model_state.assert_awaited_once()
    assert c.db.async_set_model_state.await_args.args[0] != unread_key
    c.db.async_get_model_state.side_effect = None
    c.db.async_get_model_state.return_value = None
    assert await c._restore_unread_learning()  # a successful missing-row read is safe
    assert await c.async_save_baseline_state()
    assert await c.async_save_adaptive_state()


async def test_unread_models_pause_learning_but_do_not_discard_durable_cycles():
    from tests.test_v1193_adaptive_data_availability import _mk_coord, _rec, _run_process

    c = _mk_coord()
    c._baseline_unread = True
    c.db.async_get_model_state = AsyncMock(side_effect=OSError("busy"))
    await _run_process(c, _rec())
    c.db.async_insert_cycle.assert_awaited_once()
    c._maybe_rollup_day.assert_awaited_once()
    c.adaptive.observe_cycle.assert_not_called()
    c.async_run_maintenance = AsyncMock(return_value={})
    c.async_build_reports = AsyncMock()
    c._report_day = MagicMock(return_value="2026-12-26")
    c.db.async_daily_summary.return_value = [{"day": "2026-12-26", "cycles": 2}]
    await c._async_maintenance_callback(None)
    c.adaptive.observe_day.assert_not_called()
    c.db = None
    assert not await c._restore_unread_learning()


@pytest.mark.parametrize("stored_day", ["missing", "yesterday"])
async def test_forecast_recovers_without_overwriting_new_day_progress(monkeypatch, stored_day):
    now = T0 + 3600
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.time.time", lambda: now)
    c = _forecast_coord({}, zone="UTC")
    day = _forecast_day(c.hass, now)
    c._forecast_start = None
    c.db.async_get_model_state = AsyncMock(side_effect=OSError("busy"))
    await c._restore_forecast_acc(now)
    c._forecast_acc(day)["el"] = 0.2
    c.db.async_get_model_state.side_effect = None
    c.db.async_get_model_state.return_value = (
        {"start": day.today - 86400, "zone": day.zone_key, "totals": {"el": 12.5}}
        if stored_day == "yesterday" else None
    )
    await c._persist_forecast_acc()
    assert c.db.async_set_model_state.await_args.args[1]["totals"]["el"] == pytest.approx(0.2)


async def test_adaptive_save_retries_actual_sqlite_checkpoint(monkeypatch):
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(":memory:")
    await db.async_open()
    try:
        await db.async_initialize()
        c = _mk()
        c.db = db
        historical = AdaptiveThresholds(min_samples=20)
        historical.observe_cycle("heating", 1800, 900)
        await db.async_set_model_state(MODEL_STATE_ADAPTIVE, historical.to_dict())
        read = db.async_get_model_state
        monkeypatch.setattr(db, "async_get_model_state", AsyncMock(side_effect=OSError("busy")))
        assert not await c.async_load_adaptive_state()
        assert not await c.async_save_adaptive_state()
        assert await read(MODEL_STATE_ADAPTIVE) == historical.to_dict()
        monkeypatch.setattr(db, "async_get_model_state", read)
        assert await c.async_save_adaptive_state()
        assert c.adaptive.to_dict() == historical.to_dict()
        assert await read(MODEL_STATE_ADAPTIVE) == historical.to_dict()
    finally:
        await db.async_close()
