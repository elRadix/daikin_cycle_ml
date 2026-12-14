"""A durable duplicate is not a second training observation."""

from unittest.mock import AsyncMock, MagicMock

from custom_components.daikin_cycle_ml import coordinator as co
from custom_components.daikin_cycle_ml.ml.adaptive_thresholds import AdaptiveThresholds
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_v1120_db_first_cycle import _make_coord, _FakeSnap, _rec


async def test_duplicate_close_after_reopen_is_not_learned_again(monkeypatch, tmp_path):
    c = _make_coord()
    db = CycleDB(str(tmp_path / "duplicate.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        c.db = db
        c.adaptive = AdaptiveThresholds()
        c.baseline = BehaviourBaseline()
        c._maybe_rollup_cop_hourly = AsyncMock()
        evaluate = MagicMock(wraps=co.evaluate_behaviour)
        monkeypatch.setattr(co, "evaluate_behaviour", evaluate)
        record = _rec() | {"duration_s": 1800, "end_ts": 2800.0}
        await c._process_new_cycle(dict(record), _FakeSnap())
        c.adaptive = AdaptiveThresholds.from_dict(c.adaptive.to_dict())
        await db.async_close()
        await db.async_open()
        await c._process_new_cycle(dict(record), _FakeSnap())
        async with db._require().execute("SELECT COUNT(*) FROM cycles") as cur:
            assert (await cur.fetchone())[0] == 1
        assert (evaluate.call_count, c.adaptive.to_dict()["run_min"]["heating"]) == (1, [30.0])

        later = record | {"start_ts": 9000.0, "end_ts": 10800.0}
        await c._process_new_cycle(later, _FakeSnap())
        assert (evaluate.call_count, c.adaptive.to_dict()["run_min"]["heating"]) == (2, [30.0, 30.0])
    finally:
        await db.async_close()


async def test_unconfirmed_insert_is_not_treated_as_duplicate(monkeypatch):
    c = _make_coord()
    c.db.async_insert_cycle = AsyncMock(return_value=None)
    c.db.async_get_cycle_by_start_ts = AsyncMock(return_value=None)
    c._maybe_rollup_cop_hourly = AsyncMock()
    evaluate = MagicMock(return_value=MagicMock(is_anomaly=False))
    monkeypatch.setattr(co, "evaluate_behaviour", evaluate)
    await c._process_new_cycle(_rec(), _FakeSnap())
    c.db.async_get_cycle_by_start_ts.assert_awaited_once_with(1000.0)
    evaluate.assert_called_once()


async def test_missing_start_on_unconfirmed_insert_keeps_best_effort_learning(monkeypatch):
    c = _make_coord()
    c.db.async_insert_cycle = AsyncMock(return_value=None)
    c.db.async_get_cycle_by_start_ts = AsyncMock()
    c._maybe_rollup_cop_hourly = AsyncMock()
    evaluate = MagicMock(return_value=MagicMock(is_anomaly=False))
    monkeypatch.setattr(co, "evaluate_behaviour", evaluate)
    record = _rec()
    record.pop("start_ts")
    await c._process_new_cycle(record, _FakeSnap())
    c.db.async_get_cycle_by_start_ts.assert_not_awaited()
    evaluate.assert_called_once()
