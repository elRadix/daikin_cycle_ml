"""#1523: existing Planner and daily meter share read-only reversal evidence."""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import defrost_learning_view as view
from custom_components.daikin_cycle_ml.engine import weather_forecast as wf

NOW = 1_800_000_000.0
HOUR = 3600.0


def _row(ts=NOW, **kw):
    return {"ts": ts, "t": 2.0, **kw}


@pytest.mark.parametrize("rh,ok", [(None, False), (False, False), (-1, False), (101, False), (50, True)])
def test_weather_humidity_receipt(rh, ok):
    raw = {"weather.home": {"forecast": [{"datetime": "2027-01-15T08:00:00+00:00",
                                         "temperature": 2.0, "humidity": rh}]}}
    rows = wf.parse(raw, "weather.home")
    assert ("rh_pct" in rows[0]) is ok
    merged = wf.merge_day_rows([], rows, start=NOW-86400, end=NOW+86400, now=NOW)
    assert ("rh_pct" in merged[0]) is ok
    if ok:
        assert merged[0]["rh_pct"] == rh
        newer = wf.merge_day_rows(merged, [{**rows[0], "rh_pct": 101}],
                                  start=NOW-86400, end=NOW+86400, now=NOW+1)
        assert "rh_pct" not in newer[0]


@pytest.mark.parametrize("weather", [
    {}, {"ok_ts": NOW + 1}, {"ok_ts": NOW - wf.STALE_S - 1},
    {"ok_ts": NOW, "error": "outage"},
    {"ok_ts": NOW, "cache_status": {"status": "cached"}},
])
def test_forecast_missing_or_stale(weather):
    assert view.forecast_rows({**weather, "rows": [_row()]}, NOW) == []


def test_forecast_current_receipt_only():
    rows = [None, _row(NOW-1), _row(NOW+24*HOUR), _row(NOW, received_ts=NOW-1),
            _row(NOW, received_ts=NOW, rh_pct=80), _row(NOW+HOUR, received_ts=NOW, rh_pct=101),
            _row(NOW+2*HOUR, received_ts=NOW, t=100), _row(NOW+3*HOUR, received_ts=NOW, t=None),
            _row(None, received_ts=NOW), _row(NOW+4*HOUR, received_ts=NOW, rh_pct=float("nan"))]
    result = view.forecast_rows({"ok_ts": NOW, "cache_status": {"status": "partial"}, "rows": rows}, NOW)
    assert result == [{"ts": NOW, "v": 2.0, "src": "forecast", "rh_pct": 80.0},
                      {"ts": NOW+HOUR, "v": 2.0, "src": "forecast"},
                      {"ts": NOW+4*HOUR, "v": 2.0, "src": "forecast"}]
    assert view.forecast_rows({"ok_ts": NOW, "rows": [_row()]}, NOW)
    assert view.forecast_rows({"ok_ts": NOW, "cache_status": {"status": "fresh"}, "rows": [_row()]}, NOW) == []


def _summary(due=30, status="qualified"):
    return {"status": status, "periodic": {"status": status, "due_in_run_min": due, "due_range_run_min": [25, 35] if due == 30 else None}, "icing": {"status": status}}


def _action(kind, start=NOW, end=NOW+HOUR, **kw):
    return {"kind": kind, "start": start, "end": end, **kw}


def test_read_only_review():
    plan = {"actions": [_action("preheat"), _action("dhw_reheat", moved=True),
                        _action("dhw_reheat", moved=False), _action("coast"), _action("solar_boost", NOW+HOUR, NOW+2*HOUR),
                        _action("preheat", NOW-1), _action("preheat", None), _action("preheat", end=None),
                        _action("preheat", end=NOW+25*HOUR)], "savings": 1.0, "defrost_shift": 0.1}
    before = deepcopy(plan)
    f = [{"ts": NOW, "risk": .7}, {"ts": NOW, "risk": .3}, {"ts": NOW+HOUR, "risk": .2},
         {"ts": NOW-HOUR, "risk": .8}]
    out = view.review(plan, _summary(), f, NOW)
    assert out["status"] == "review"
    assert [(a["kind"], a["reason"]) for a in out["actions"]] == [
        ("preheat", "icing_risk"), ("preheat", "periodic_run_exposure"),
        ("dhw_reheat", "icing_risk"), ("dhw_reheat", "periodic_run_exposure")]
    assert plan == before
    assert view.review({}, _summary(), [], NOW)["status"] == "clear"
    assert view.review({}, _summary(-1), [], NOW)["status"] == "unavailable"
    assert view.review({}, _summary(status="learning"), [], NOW)["status"] == "unavailable"
    assert view.review({}, _summary(status="learning"), f, NOW)["status"] == "clear"


def test_live_cache_detachment_gap_and_expiry():
    c = SimpleNamespace()
    assert view.live(c, NOW) is None
    c._defrost_evidence = {"source": "synthetic", "ts": NOW, "exposure_s": 1800}
    assert view.live(c, NOW) is None
    c._defrost_learning_projection = {"source": "wrong", "computed_at": NOW, "exposure_s": 1800, "summary": _summary()}
    assert view.live(c, NOW) is None
    c._defrost_learning_projection["source"] = "synthetic"
    assert view.live(c, NOW) == _summary()
    c._defrost_learning_projection["summary"]["periodic"]["due_range_run_min"] = None
    assert view.live(c, NOW)["periodic"]["due_in_run_min"] is None
    c._defrost_learning_projection["summary"] = _summary()
    c._defrost_evidence["exposure_s"] = 2100
    assert view.live(c, NOW)["periodic"]["due_in_run_min"] == 25
    c._defrost_evidence["exposure_s"] = 0
    assert view.live(c, NOW)["periodic"]["due_in_run_min"] is None
    c._defrost_evidence["exposure_s"] = 4200
    assert view.live(c, NOW)["periodic"]["due_in_run_min"] is None
    c._defrost_evidence["exposure_s"] = None
    assert view.live(c, NOW)["periodic"]["due_in_run_min"] is None
    assert view.live(c, NOW+121)["status"] == "stale"
    c._defrost_evidence["ts"] = NOW+1801
    assert view.live(c, NOW+1801)["icing"]["status"] == "stale"
    assert view.live(c, NOW+1801)["periodic"]["due_in_run_min"] is None


async def test_shared_projection_async_rebind():
    c = SimpleNamespace()
    h = SimpleNamespace(async_add_executor_job=AsyncMock(return_value=(_summary(), [])))
    plan, rolling = {}, {}
    await view.async_apply(h, c, plan, rolling, {}, NOW)
    assert plan == rolling == {}
    c._defrost_evidence = {"source": "synthetic", "ts": NOW, "exposure_s": 1800}
    await view.async_apply(h, c, plan, rolling, {}, NOW)
    assert plan == rolling
    assert plan["defrost_learning"] == _summary()
    assert plan["defrost_review"]["status"] == "clear"
    assert h.async_add_executor_job.call_count == 1
    c.day_plan = {**plan, "rolling": rolling, "actions": []}
    assert view.plan_attributes(c, NOW) == c.day_plan
    c._defrost_evidence["exposure_s"] = None
    assert view.plan_attributes(c, NOW)["defrost_review"]["periodic_due_in_run_min"] is None
    assert view.plan_attributes(c, NOW+121)["rolling"]["defrost_review"]["status"] == "unavailable"

    async def rebind(*args):
        c._defrost_evidence = {"source": "new"}
        return _summary(), []
    h.async_add_executor_job.side_effect = rebind
    await view.async_apply(h, c, {}, {}, {}, NOW)
    assert "defrost_learning" not in view.plan_attributes(c, NOW)
    c.day_plan = {"actions": []}
    assert view.plan_attributes(c, NOW) == c.day_plan


def test_calculate_and_existing_sensor_diagnostics(monkeypatch):
    from custom_components.daikin_cycle_ml import diagnostics, sensor
    from tests.test_v1228_runtime_sync import _mk_coord, _mk_snap

    summary, forecast = view._calculate({"source": "synthetic", "ts": NOW, "events": [], "windows": []}, [], NOW)
    assert summary["status"] == "learning" and forecast == []
    c = _mk_coord()
    s = _mk_snap()
    c._defrost_evidence = {"source": "synthetic", "ts": NOW, "exposure_s": 1800}
    c._defrost_learning_projection = {"source": "synthetic", "computed_at": NOW, "summary": summary}
    monkeypatch.setattr(sensor, "_now", lambda: NOW)
    monkeypatch.setattr(diagnostics.time, "time", lambda: NOW)
    attrs = sensor._attrs_defrost_count_today(s, c)
    assert attrs["defrost_learning"] == summary
    assert diagnostics._defrost_snapshot(c)["learning"] == summary
    assert "defrost_learning" in sensor.DaikinCycleMLDailyMeterSensor._unrecorded_attributes
    assert {"defrost_learning", "defrost_review", "rolling"} <= sensor.DaikinCycleMLLargeSensor._unrecorded_attributes
    assert "source" not in summary


async def test_real_planner_projection_leaves_schedule_unchanged(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import plan_builder as pb
    from tests.test_652_plan_builder import NOON, _wire
    from tests.test_639_savings import _with_history

    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    await _wire(hass, c, NOON, monkeypatch)
    before = await pb.async_refresh(hass, c, now=NOON)
    c._defrost_evidence = {"source": "synthetic", "ts": NOON, "exposure_s": 1800,
                           "events": [], "windows": []}
    after = await pb.async_refresh(hass, c, now=NOON)
    assert after["actions"] == before["actions"]
    assert after["rolling"]["actions"] == before["rolling"]["actions"]
    assert after["defrost_learning"]["status"] == "learning"
    assert after["rolling"]["defrost_review"]["status"] == "unavailable"
    assert after["defrost_learning"] == after["rolling"]["defrost_learning"]
    assert view.plan_attributes(c, NOON)["defrost_learning"] == after["defrost_learning"]
