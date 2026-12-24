"""Integration of durable canonical learner events with coordinator restarts."""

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


async def test_restart_after_raw_commit_replays_just_the_exact_enrollment(db, monkeypatch):
    c = _live(db)
    await c._process_new_cycle(_rec(FIRST), _FakeSnap())
    delayed = _rec(LATER, off_s=0, cop_avg=5.0)
    with monkeypatch.context() as m:
        m.setattr(db, "async_insert_features", AsyncMock(side_effect=asyncio.CancelledError))
        with pytest.raises(asyncio.CancelledError):
            await c._process_new_cycle(delayed, _FakeSnap())
    pending = await db.async_pending_cycle_learning()
    assert len(pending) == 1 and pending[0][1]["record"]["off_s"] == 0
    assert await db.async_get_cycle_by_start_ts(LATER) is not None
    await db.async_close()
    await db.async_open()
    c = _live(db)
    c.baseline = BehaviourBaseline.from_dict(await db.async_get_model_state("baseline_state"))
    assert await c.async_load_adaptive_state()
    assert c.baseline.total_samples() == c.adaptive.total_samples() == 1
    # A timer or a duplicate raw event can recover before publishing model state.
    await c._process_new_cycle(delayed, _FakeSnap())
    assert c.baseline.total_samples() == 2
    assert c.adaptive.sample_count("heating") == {"run": 2, "off": 1, "days": 0}
    assert await db.async_pending_cycle_learning() == []
    await c._process_new_cycle(delayed, _FakeSnap())
    assert c.baseline.total_samples() == 2
    assert c.adaptive.sample_count("heating")["off"] == 1


@pytest.mark.parametrize("resume_same_observation", [False, True])
async def test_lost_finish_ack_reconciles_before_legacy_timer_writes(db, monkeypatch, resume_same_observation):
    c = _live(db)
    await c._process_new_cycle(_rec(FIRST), _FakeSnap())
    finish = db.async_finish_cycle_learning

    async def cancel_after_commit(*args):
        assert await finish(*args)
        raise asyncio.CancelledError

    with monkeypatch.context() as m:
        m.setattr(db, "async_finish_cycle_learning", cancel_after_commit)
        with pytest.raises(asyncio.CancelledError):
            await c._process_new_cycle(_rec(LATER, off_s=0), _FakeSnap())
    assert c.baseline.total_samples() == c.adaptive.total_samples() == 1
    assert await db.async_pending_cycle_learning() == []
    if resume_same_observation:
        assert c._unconfirmed_learning is not None
        cid, _, _, anomaly = c._unconfirmed_learning
        async with c._model_state_lock():
            assert await c._drain_cycle_learning(cid) is anomaly
            assert await c._drain_cycle_learning(cid) is None
    assert await c.async_save_baseline_state()
    assert await c.async_save_adaptive_state()
    assert c.baseline.total_samples() == c.adaptive.sample_count("heating")["run"] == 2
    assert await db.async_get_model_state("baseline_state") == c.baseline.to_dict()
    assert await db.async_get_model_state(MODEL_STATE_ADAPTIVE) == c.adaptive.to_dict()


async def test_explicit_relearn_drains_pending_off_time_once(db, monkeypatch):
    c = _live(db)
    c.async_run_kmeans = AsyncMock(return_value={})
    await c._process_new_cycle(_rec(FIRST, off_s=180), _FakeSnap())
    with monkeypatch.context() as m:
        m.setattr(db, "async_insert_features", AsyncMock(side_effect=asyncio.CancelledError))
        with pytest.raises(asyncio.CancelledError):
            await c._process_new_cycle(_rec(LATER, off_s=0), _FakeSnap())
    fetch = db.async_fetch_cycles_for_relearn
    async def fetch_retained(**_):
        assert await db.async_pending_cycle_learning() == []
        return await fetch(days=2000)

    monkeypatch.setattr(db, "async_fetch_cycles_for_relearn", fetch_retained)
    for _ in range(2):
        result = await c.async_relearn_models()
        assert result["cycles"] == result["samples"] == result["adaptive_runs"] == 2
        assert c.adaptive.to_dict()["off_min"] == {"heating": [3.0, 0.0]}


@pytest.mark.parametrize("invalid", [False, True])
async def test_startup_recovers_before_legacy_migration_and_hydration(db, monkeypatch, invalid):
    prior = _live(db)
    if invalid:
        await db.async_insert_cycle_with_learning(_rec(FIRST), {"version": 999})
    else:
        with monkeypatch.context() as m:
            m.setattr(db, "async_insert_features", AsyncMock(side_effect=asyncio.CancelledError))
            with pytest.raises(asyncio.CancelledError):
                await prior._process_new_cycle(_rec(FIRST, off_s=0), _FakeSnap())
    await db.async_close()
    await db.async_open()
    restored = _live(db)
    restored._baseline_save_unsub = True

    async def verify_legacy_order():
        assert await db.async_pending_cycle_learning() == []
        assert restored.baseline.total_samples() == 1
        assert restored.adaptive.to_dict()["off_min"] == {"heating": [0.0]}

    restored._maybe_relearn_off_samples = AsyncMock(side_effect=verify_legacy_order)
    restored._maybe_ml_v2_relearn = AsyncMock(side_effect=verify_legacy_order)
    for name in (
        "_restore_detector_once", "_restore_runtime_acc", "_restore_energy_acc",
        "_restore_forecast_acc", "_maybe_backfill_daily_summary", "_maybe_repair_midnight_heat",
        "_maybe_add_heat_gaps",
        "_maybe_backfill_reports", "_maybe_rebuild_building", "_maybe_fill_room_statistics",
        "_load_kmeans_state", "_heal_ml_state",
    ):
        setattr(restored, name, AsyncMock())
    await restored.async_setup_baseline_persistence()
    if invalid:
        restored._maybe_relearn_off_samples.assert_not_awaited()
        restored._maybe_ml_v2_relearn.assert_not_awaited()
        assert len(await db.async_pending_cycle_learning()) == 1
        assert await db.async_get_model_state("baseline_state") is None
    else:
        restored._maybe_relearn_off_samples.assert_awaited_once()
        restored._maybe_ml_v2_relearn.assert_awaited_once()


async def test_unrecognized_pending_version_neither_overwrites_state_nor_relearns(db):
    c = _live(db)
    await c._process_new_cycle(_rec(FIRST), _FakeSnap())
    await db.async_insert_cycle_with_learning(_rec(LATER), {"version": 999})
    checkpoint = await db.async_get_model_state("baseline_state")
    assert not await c.async_save_baseline_state()
    assert not await c.async_save_adaptive_state()
    assert (await c.async_relearn_models())["reason"] == "persist_failed"
    await c._process_new_cycle(_rec(LATER), _FakeSnap())
    assert await db.async_get_model_state("baseline_state") == checkpoint
    assert len(await db.async_pending_cycle_learning()) == 1


@pytest.mark.parametrize("failure", ["snapshot", "merge", "journal"])
async def test_failed_enrollment_keeps_raw_history_without_training(db, monkeypatch, caplog, failure):
    c = _live(db)
    if failure == "snapshot":
        def fail_snapshot(*args):
            raise ValueError("fixture cannot serialize observation")
        monkeypatch.setattr(c, "_learning_observation", fail_snapshot)
    elif failure == "merge":
        monkeypatch.setattr(db, "_merge_cycle_forward", AsyncMock(side_effect=RuntimeError("fixture merge failure")))
    else:
        conn = db._require()
        await conn.execute("""
            CREATE TRIGGER reject_enrollment BEFORE INSERT ON pending_cycle_learning
            BEGIN SELECT RAISE(FAIL, 'fixture enrollment failure'); END
        """)
        await conn.commit()

    snap = _FakeSnap()
    await c._process_new_cycle(_rec(FIRST, off_s=0), snap)
    await db.async_close()
    await db.async_open()
    assert await db.async_get_cycle_by_start_ts(FIRST) is not None
    assert await db.async_pending_cycle_learning() == []
    assert c.baseline.total_samples() == c.adaptive.total_samples() == 0
    assert "retrying raw history only" in caplog.text
    # Retrying the raw event without evidence must not synthesize a journal.
    await c._process_new_cycle(_rec(FIRST, off_s=0), _FakeSnap())
    assert await db.async_pending_cycle_learning() == []
    assert c.baseline.total_samples() == c.adaptive.total_samples() == 0


async def test_numeric_string_policy_and_cofire_snapshot_match_live_scoring(db):
    c = _live(db)
    c.options.update(short_run_threshold_min="60", anomaly_watch_z="3.5")
    cy = _rec(FIRST, boiler_contribution_samples="1")
    event = c._learning_observation(cy, "heating", 4, 32)
    assert event["policy"]["anomaly_watch_z"] == 3.5
    await c._process_new_cycle(cy, _FakeSnap())
    assert c.baseline.total_samples() == 0
    assert c.adaptive.total_samples() == 1
    await c._process_new_cycle(_rec(LATER), _FakeSnap())
    assert c.baseline.total_samples() == 1
    assert "duration_s" not in c.baseline.to_dict()["groups"]["heating"]


async def test_absorbed_transient_retry_cannot_generate_anomaly(db, monkeypatch):
    c = _live(db)
    first = _rec(FIRST, cop_sample_count=4)
    await c._process_new_cycle(first, _FakeSnap())
    bridge = _rec(first["end_ts"] + 30, is_transient=True, duration_s=40,
                  end_ts=first["end_ts"] + 70, cop_sample_count=4)
    await c._process_new_cycle(bridge, _FakeSnap())
    last = _rec(bridge["end_ts"] + 30, cop_sample_count=4)
    await c._process_new_cycle(last, _FakeSnap())
    await db.async_close()
    await db.async_open()
    observe = AsyncMock(side_effect=AssertionError("absorbed retry must not be scored"))
    monkeypatch.setattr(c, "_ml_score_cycle", observe)
    await c._process_new_cycle(bridge, _FakeSnap())
    await c._process_new_cycle(last, _FakeSnap())
    observe.assert_not_called()
    assert await db.async_get_cycle_by_start_ts(last["start_ts"]) is None
    assert await db.async_get_cycle_by_start_ts(bridge["start_ts"]) is None


async def test_full_journal_retains_raw_without_enrolling_more(db, monkeypatch, caplog):
    from custom_components.daikin_cycle_ml.storage import db as db_impl

    monkeypatch.setattr(db_impl, "PENDING_CYCLE_LEARNING_MAX", 1)
    oldest, _ = await db.async_insert_cycle_with_learning(_rec(FIRST), {"version": 999})
    c = _live(db)
    await c._process_new_cycle(_rec(LATER), _FakeSnap())
    assert await db.async_get_cycle_by_start_ts(LATER) is not None
    assert await db.async_pending_cycle_learning() == [(oldest, {"version": 999})]
    assert "cycle learning journal full" in caplog.text


def test_snapshot_discards_unrepresentable_observations_and_policy():
    c = _make_coord()
    c.options["anomaly_watch_z"] = "nan"
    observation = c._learning_observation(
        _rec(FIRST, dT_avg=10**400), "heating", 4.0, None,
    )
    assert observation["record"]["dT_avg"] is None
    assert "anomaly_watch_z" not in observation["policy"]
    assert observation["cop_avg"] == 4.0


async def test_removed_event_does_not_publish_staged_models(db, monkeypatch):
    c = _live(db)
    await c._process_new_cycle(_rec(FIRST), _FakeSnap())
    before = await db.async_get_model_state("baseline_state")
    finish = db.async_finish_cycle_learning

    async def remove_raw_before_finish(cid, baseline, adaptive):
        conn = db._require()
        # Explicit removal is supported separately from retention, which
        # deliberately preserves the pending event and its cycle.
        await conn.execute("DELETE FROM features WHERE cycle_id=?", (cid,))
        await conn.execute("DELETE FROM cycles WHERE id=?", (cid,))
        await conn.commit()
        return await finish(cid, baseline, adaptive)

    monkeypatch.setattr(db, "async_finish_cycle_learning", remove_raw_before_finish)
    snap = _FakeSnap()
    await c._process_new_cycle(_rec(LATER), snap)
    assert snap.anomaly is None
    assert await db.async_pending_cycle_learning() == []
    assert await db.async_get_model_state("baseline_state") == before
    assert c.baseline.total_samples() == c.adaptive.total_samples() == 1
