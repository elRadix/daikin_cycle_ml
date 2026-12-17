"""Recorded events keep their dates when the first cycle is newer."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.sensor import _attrs_daily_summary_recent
from tests.test_daily_summary_native_card import _fixture, _run
from tests.test_v171_daily_summary_recent import _make_coord, _row


@pytest.mark.asyncio
async def test_events_in_local_horizon_survive_sensor_to_card(monkeypatch) -> None:
    coord = _make_coord()
    # Local date Dec 19, but still Dec 18 UTC. The inclusive 30-day cutoff is Nov 20.
    now = datetime.fromisoformat("2026-12-18T23:15:00+00:00").timestamp()
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.time.time", lambda: now)
    coord.hass = SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels"))
    coord.db = AsyncMock()
    coord.db.async_daily_summary.return_value = [_row("2026-12-16", "heating", cycles=1, quality_sum=90)]
    coord.db.async_runtime_events_by_day.return_value = {
        "2026-11-19": {"defrost_events": 9, "buh_min": 90},
        "2026-11-20": {"defrost_events": 1, "buh_min": 3},
        "2026-11-31": {"defrost_events": 9, "buh_min": 90},
        "2026-12-15": {"defrost_events": 2, "buh_min": 12},
        "2026-12-19": {"defrost_events": 1, "buh_min": 4},
        "2026-12-20": {"defrost_events": 9, "buh_min": 90},
    }
    await coord._refresh_daily_summary_recent()
    attrs = _attrs_daily_summary_recent(DataSnapshot(), coord)
    assert attrs["oldest_day"] == "2026-12-16"
    assert attrs["days_count"] == 1
    assert list(attrs["events_by_day"]) == ["2026-11-20", "2026-12-15", "2026-12-19"]
    case = _fixture("en")
    case["now"] = "2026-12-19T00:15:00+01:00"
    case["hassConfig"] = {"time_zone": "Europe/Brussels"}
    case["states"]["sensor.daikin_cycle_ml_daily_summary_recent"]["attributes"] = attrs
    actual = _run({"recent": case})["cases"]["recent"]
    assert actual["stats"]["defrosts"] == 4 and actual["stats"]["buh_min"] == 19
    assert actual["stats"]["days"] == 1 and actual["stats"]["cycles"] == 1
    assert actual["stats"]["quality"] == 90
    assert actual["html"]["events"].count('data-day="2026-12-15"') == 2
    assert 'data-day="2026-12-15"' not in actual["html"]["cycles"]


@pytest.mark.asyncio
async def test_older_retained_cycle_window_and_no_cycle_history_remain(monkeypatch) -> None:
    coord = _make_coord()
    now = datetime.fromisoformat("2026-12-18T23:15:00+00:00").timestamp()
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.time.time", lambda: now)
    coord.hass = SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels"))
    coord.db = AsyncMock()
    coord.db.async_runtime_events_by_day.return_value = {
        "2026-09-10": {"defrost_events": 2}, "2026-09-11": {"defrost_events": 3},
    }
    coord.db.async_daily_summary.return_value = [_row("2026-09-11", "heating")]
    await coord._refresh_daily_summary_recent()
    assert list(_attrs_daily_summary_recent(DataSnapshot(), coord)["events_by_day"]) == ["2026-09-11"]
    coord.db.async_daily_summary.return_value = []
    await coord._refresh_daily_summary_recent()
    assert list(_attrs_daily_summary_recent(DataSnapshot(), coord)["events_by_day"]) == ["2026-09-10", "2026-09-11"]
