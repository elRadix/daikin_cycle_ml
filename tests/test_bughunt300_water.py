"""Third audit: entry-local memory and forecasts across source outages."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from custom_components.daikin_cycle_ml import defrost_learning_view as defrost
from custom_components.daikin_cycle_ml import dhw_history_prefill as prefill
from custom_components.daikin_cycle_ml import dhw_history_repair as repair
from custom_components.daikin_cycle_ml.dhw_room_tracker import DhwRoom
from custom_components.daikin_cycle_ml.engine import dhw_hourly as hourly
from custom_components.daikin_cycle_ml.engine import room_pause
from tests.test_1523_defrost_learning_view import NOW, _action, _summary


async def test_unavailable_new_room_cannot_keep_old_sensor_learning(hass):
    tracker = DhwRoom(hass, SimpleNamespace(indoor_temp_entity="sensor.new"), AsyncMock())
    tracker.entity = "sensor.old"
    tracker.points = [(NOW-60, 21)]
    tracker.result = {"runs": [{"status": "recovered"}]}
    tracker.learned = room_pause.Learned(pauses=((1, 2),))
    hass.states.async_set("sensor.new", "unavailable")
    await tracker.async_update(None, NOW)
    assert tracker.points == [] and tracker.result is None
    assert tracker.learned == room_pause.Learned()


def test_duplicate_hour_does_not_count_as_a_day_of_sensor_binding():
    rows = [hourly.Row(0, 40, 39, 41)] * 24
    stored = [(60 * i, 40, 0) for i in range(60)]
    assert not prefill._same(rows, stored)
    matching = [hourly.Row(3600*h, 40, 39, 41) for h in range(24)]
    observations = [(3600*h+60*i, 40, 0) for h in range(24) for i in range(60)]
    assert prefill._same(matching, observations)
    assert not prefill._same([*matching[:-1], hourly.Row(23*3600, 40, 50, 41)], observations)


async def test_history_repair_does_not_mark_failed_db_write_complete():
    db = SimpleNamespace(async_set_model_state=AsyncMock(side_effect=OSError("temporary")))
    history = repair.HistoryRepair(SimpleNamespace(coordinator=SimpleNamespace(db=db)))
    try:
        await history._save({"completed": True})
    except OSError:
        pass
    assert history.result is None and history.retry_at != float("inf")
    db.async_set_model_state.side_effect = None
    await history._save({"completed": True})
    assert history.result == {"completed": True} and history.retry_at == float("inf")


async def test_defrost_review_drops_forecast_when_provider_fails_during_cache_lifetime():
    forecast = [{"ts": NOW, "risk": .7}]
    c = SimpleNamespace(_defrost_evidence={"source": "synthetic", "ts": NOW, "exposure_s": 1800})
    c._weather_aligned = lambda *_a, **_kw: weather
    weather = {"ok_ts": NOW, "rows": [{"ts": NOW, "t": 2.0}]}
    hass = SimpleNamespace(async_add_executor_job=AsyncMock(return_value=(_summary(), forecast)))
    plan, rolling = {"actions": [_action("preheat")]}, {}
    await defrost.async_apply(hass, c, plan, rolling, weather, NOW)
    c.day_plan = {**plan, "rolling": rolling}
    assert defrost.plan_attributes(c, NOW)["defrost_review"]["forecast"] == forecast
    weather = {**weather, "error": "provider offline"}
    result = defrost.plan_attributes(c, NOW)["defrost_review"]
    assert result["forecast"] == []
    assert [a["reason"] for a in result["actions"]] == ["periodic_run_exposure"]
    weather = {"ok_ts": NOW, "identity": ["other"], "rows": [{"ts": NOW, "t": 2.0}]}
    assert defrost.plan_attributes(c, NOW)["defrost_review"]["forecast"] == []
    weather = {"ok_ts": NOW+1, "rows": [{"ts": NOW+1, "t": 2.0}]}
    assert defrost.plan_attributes(c, NOW+1)["defrost_review"]["forecast"] == []


async def test_history_prefill_retries_when_completion_marker_write_fails(monkeypatch):
    from custom_components.daikin_cycle_ml import dhw_usage
    db = SimpleNamespace(async_get_model_state=AsyncMock(side_effect=[{}, {"completed": True}, {}]),
                         async_set_model_state=AsyncMock(side_effect=OSError("temporary")))
    monitor = SimpleNamespace(coordinator=SimpleNamespace(db=db), hass=None, _conn=lambda: None)
    worker = prefill.HistoryPrefill(monitor)
    monkeypatch.setattr(dhw_usage, "history_entity", lambda *_: ("sensor.r5t", False))
    monkeypatch.setattr(dhw_usage, "_recorder_points", AsyncMock(return_value=[]))
    monkeypatch.setattr(prefill, "_statistics", AsyncMock(return_value=[]))
    monkeypatch.setattr(prefill.ds, "dhw_runs", AsyncMock(return_value=[]))
    monkeypatch.setattr(prefill.ds, "fetch", AsyncMock(return_value=[]))
    monkeypatch.setattr(prefill.ds, "insert", AsyncMock(return_value=0))
    try:
        await worker.async_run(NOW)
    except OSError:
        pass
    assert worker.result is None and worker.retry_at == NOW + prefill.RETRY_S
    db.async_set_model_state.side_effect = None
    db.async_get_model_state.side_effect = [{}, {"completed": True}, {}]
    # The marker write is retried, but an empty import must not become complete.
    assert not await worker.async_run(NOW + prefill.RETRY_S)
    assert worker.result["completed"] is False
    assert worker.result["retry_after"] == NOW + prefill.RETRY_S + prefill.EMPTY_RETRY_S
    assert worker.retry_at == worker.result["retry_after"]
    db.async_set_model_state.assert_awaited_with(prefill.MARKER, worker.result)
