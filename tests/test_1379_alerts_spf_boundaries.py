"""HA-local windows over timestamped data must not depend on host TZ."""
from __future__ import annotations

import os
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.storage.db import CycleDB


def _ts(value: str) -> float:
    return datetime.fromisoformat(value).timestamp()


@pytest.fixture
async def brussels_db(tmp_path):
    previous = os.environ.get("TZ")
    os.environ["TZ"] = "UTC"
    time.tzset()
    db = CycleDB(str(tmp_path / "clock.db"))
    try:
        await db.async_open()
        await db.async_initialize()
        yield db
    finally:
        try:
            await db.async_close()
        finally:
            if previous is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = previous
            time.tzset()


def _coordinator(db):
    hass = SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels"))
    return SimpleNamespace(
        db=db, hass=hass, options={},
        _alerts_today_cache={}, _alerts_today_cache_ts=0.0, _alerts_today_dirty=False,
    )


async def test_alert_window_rolls_over_at_ha_midnight_even_when_cache_is_fresh(brussels_db):
    db = brussels_db
    day_start = _ts("2026-03-29T22:00:00+00:00")  # March 30 at midnight, CEST.
    coord = _coordinator(db)
    await db.async_insert_alert("short_run", "warning", "yesterday", ts=day_start - 30)
    await DaikinCycleMLCoordinator._refresh_alerts_today(coord, now=day_start - 20)
    assert coord._alerts_today_cache["total"] == 1
    await db.async_insert_alert("short_off", "warning", "today", ts=day_start)
    await DaikinCycleMLCoordinator._refresh_alerts_today(coord, now=day_start + 10)
    cache = coord._alerts_today_cache
    assert cache["since"] == "2026-03-30T00:00:00"
    assert cache["total"] == 1
    assert [(alert["time"], alert["message"]) for alert in cache["alerts"]] == [
        ("2026-03-30T00:00:00", "today"),
    ]
    assert await db.async_count_alerts_since(0) == 2  # No historical removal.


@pytest.mark.parametrize(
    ("boundary", "period"),
    [
        ("2025-09-30T22:00:00+00:00", "spf_season"),  # Midnight October 1, CEST.
        ("2025-12-31T23:00:00+00:00", "spf_ytd"),  # Midnight January 1, CET.
    ],
)
async def test_spf_samples_follow_ha_season_and_year_boundaries(brussels_db, boundary, period):
    db = brussels_db
    midnight = _ts(boundary)
    coord = _coordinator(db)
    await db.async_insert_cop_sample({"ts": midnight - 1, "cop": 2.0})
    await db.async_insert_cop_sample({"ts": midnight, "cop": 4.0})
    await db.async_insert_cop_sample({"ts": midnight + 1, "cop": 12.0, "is_transition_artifact": 1})
    await DaikinCycleMLCoordinator._refresh_spf_state(coord, now=midnight + 10, persist=False)
    assert coord._spf_state_cache[period] == 4.0
    assert coord._spf_state_cache[f"{period}_n"] == 1
    assert coord._spf_state_cache["scop_365d"] == 3.0
    assert len(await db.async_fetch_cop_samples_between(midnight - 1, midnight + 10)) == 3
