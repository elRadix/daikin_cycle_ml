"""Calendar and elapsed windows agree with their respective report inputs."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import control, coordinator, diagnostics
from custom_components.daikin_cycle_ml.storage import reports
from tests.test_463_defrost_limit import _states
from tests.test_v1225_dhw_tail_alert import _mock_coord, _mock_store


@pytest.mark.parametrize(("stamp", "today"), [
    ("2026-01-15T07:00:00+00:00", "2026-01-15"),
    ("2026-03-29T22:15:00+00:00", "2026-03-30"),
])
async def test_defrost_rollup_uses_seven_ha_dates(monkeypatch, stamp, today):
    now = datetime.fromisoformat(stamp).timestamp()
    monkeypatch.setattr(coordinator.time, "time", lambda: now)
    c = _mock_coord(_mock_store(None))
    c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels"))
    c._defrost_7d = {}
    c._defrost_7d_sum = 0
    tz = ZoneInfo("Europe/Brussels")
    dates = [(date.fromisoformat(today) + timedelta(days=d)).isoformat() for d in range(-7, 2)]
    rows = [{"day": day, "mode": "heating", "total_duration_s": 3600 if day in dates[1:-1] else 90000}
            for day in dates]
    events = {day: {"defrost_events": 1 if day in dates[1:-1] else 11} for day in dates}
    hourly = [{"ts_hour": int(reports.day_start_ts(day, tz)) // 3600,
               "n_samples": 1, "outdoor_mean": 12.0, "mode": "heating"} for day in dates]
    db = SimpleNamespace(async_query_cop_hourly=AsyncMock(return_value=hourly))
    await c._refresh_defrost_limit(db, rows, events)
    assert c._defrost_7d_sum == c._defrost_7d["events_7d"] == 7
    assert c._defrost_7d["run_h_7d"] == 7
    assert c._defrost_7d["warm_days"] == 0
    c.hass = None  # The alert fixture is otherwise independent of Home Assistant state.
    assert _states(c)["defrost_excessive"] is False
    c.options["defrost_7d_count_threshold"] = 6
    assert _states(c)["defrost_excessive"] is True
    c.options["defrost_7d_count_threshold"] = 7
    assert _states(c)["defrost_excessive"] is False
    assert all(r["outdoor"] == 12.0 for r in c._defrost_7d["per_day"])
    db.async_query_cop_hourly.assert_awaited_once_with(
        since_ts=reports.day_start_ts(dates[1], tz), until_ts=now,
    )


def test_diagnostics_write_count_excludes_cutoff_and_preserves_history(monkeypatch):
    now = 100_000
    monkeypatch.setattr(diagnostics.time, "time", lambda: now)
    writes = [[now - age, backend, "automation.test"] for age, backend in [
        (86401, "onecta"), (86400, "onecta"), (86399, "onecta"), (61, "p1p2"),
    ]]
    before = [row.copy() for row in writes]
    tracker = SimpleNamespace(state={"writes": writes}, held_back=lambda now: ({}, {}),
                              _backends=lambda: {}, _live=lambda: {})
    monkeypatch.setattr(control, "tracker_of", lambda _coord: tracker)
    snapshot = diagnostics._control_budget_snapshot(None)
    assert snapshot["writes_24h"] == 2
    assert [v["used"] for v in snapshot["budget"].values()] == [1, 1]
    assert writes == before
