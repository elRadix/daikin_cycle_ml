"""HA-local boundaries over timestamped evidence without rewriting history."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
import os
import time

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from tests.test_495_building_day import HEAT


@pytest.fixture(autouse=True)
def utc_host():
    prior = os.environ.get("TZ")
    os.environ["TZ"] = "UTC"
    time.tzset()
    try:
        yield
    finally:
        if prior is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = prior
        time.tzset()


def _coordinator(hass):
    hass.config.time_zone = "Europe/Brussels"
    return DaikinCycleMLCoordinator(hass, MockConfigEntry(domain="daikin_cycle_ml"))


async def test_cycle_hydration_today_and_midnight_reset_use_ha_day(hass, freezer):
    before_midnight = datetime(2026, 3, 29, 21, 59, tzinfo=UTC)
    after_midnight = before_midnight + timedelta(minutes=2)
    freezer.move_to(after_midnight)
    store = _coordinator(hass).store
    rows = [
        {"start_ts": before_midnight.timestamp(), "mode": "heating", "quality_score": 50},
        {"start_ts": after_midnight.timestamp(), "mode": "heating", "quality_score": 85},
    ]
    assert store.hydrate_from_rows(rows) == 2
    assert store.day_key() == "2026-03-30"
    assert store.get("cycles_today") == 1
    assert store.get("good_cycles_today") == 1
    assert store.get("bad_cycles_today") == 0
    assert store.cycles_today(after_midnight.timestamp()) == [rows[1]]
    assert not store.daily_reset_if_needed(after_midnight.timestamp())
    assert store.daily_reset_if_needed((after_midnight + timedelta(days=1)).timestamp())
    assert store.get("cycles_today") == 0
    assert store.get("cycles_total") == 2


async def test_building_night_uses_observation_and_ha_clock(hass, freezer):
    sample = datetime(2026, 3, 30, 5, 15, tzinfo=UTC)
    freezer.move_to(sample)
    coordinator = _coordinator(hass)
    # Both samples are before 07:00 UTC. In Brussels just the first is night.
    coordinator._tick_building(HEAT, 60, forecast_now=(sample - timedelta(minutes=30)).timestamp())
    coordinator._tick_building(HEAT, 60, forecast_now=sample.timestamp())
    assert coordinator._building_acc["heat_sh_s"] == 120
    assert coordinator._building_acc["night_heat_s"] == 60
