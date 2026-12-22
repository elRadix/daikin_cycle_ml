"""#1526: after a restart the setpoint advice waited 6 h for the schedule.

Live install, 2026-12-22: the pattern was learned at 19:48:43, before the
Onecta integration answered, so the advice said no_regular_reheat. The
schedule (Monday to Saturday 11:00, the real response in
fixtures of #642) arrived at 19:49:45 and the weather forecast later still.
"""
from datetime import UTC, datetime

import pytest

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.storage import dhw_samples
from homeassistant.helpers import entity_registry as er
from tests.test_574_blueprint_support import _setup
from tests.test_642_dhw_schedule import REAL, _with_onecta
from tests.test_651_dhw_profile import MON, _weeks

START = MON + 28 * 86400 + 5 * 3600


def at(ts):
    return datetime.fromtimestamp(ts, UTC)


@pytest.fixture
async def restarted(hass, freezer):
    """The state one tick after a restart: learned, but no schedule or forecast yet."""
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    tank = c.dhw_tank
    await dhw_samples.insert(tank._conn(), [(ts, temp + 8, flags) for ts, temp, flags in _weeks(4)])
    freezer.move_to(at(START))
    tank.cache = await dhw_samples.fetch(tank._conn(), START - du.WEEK_S)
    c.dhw_schedule = c._weather = None
    tank.schedule_ts = 0.0
    await tank.async_learn(START)
    tank.refresh(START)
    assert tank.advice["reason"] == "no_regular_reheat" and tank.advice["reheats"] is None
    row = er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "tank-1")
    hass.states.async_set(row.entity_id, "auto")
    await _with_onecta(hass, {row.entity_id: REAL["water_heater.water_heater"]})
    return c, tank


async def test_advice_follows_the_schedule_that_arrives_after_startup(restarted, freezer):
    c, tank = restarted
    freezer.move_to(at(START + 62))
    await tank._on_interval()
    assert [r["time_s"] for r in tank.advice["reheats"]] == [11 * 3600] * 6
    assert tank.advice["reason"] != "no_regular_reheat"
    assert tank.advice["as_of"] == START + 62
    assert c.dhw_usage["setpoint_advice"]["reheats"] == tank.advice["reheats"]     # what the sensor shows


async def test_unchanged_schedule_does_not_repeat_the_work(restarted, freezer):
    _, tank = restarted
    await tank._on_interval()
    first = tank.advice
    freezer.move_to(at(START + 3600))
    tank.schedule_ts = 0.0
    await tank._on_interval()
    assert tank.schedule_ts == START + 3600 and tank.advice is first
    tank.advice = None                                     # nothing learned yet: nothing to repeat
    await tank._readvise(START + 3600)
    assert tank.advice is None


async def test_schedule_is_judged_once_more_when_the_forecast_arrives(restarted, freezer):
    c, tank = restarted
    await tank._on_interval()
    judged = tank.schedule_ts
    freezer.move_to(at(START + 60))
    await tank._on_interval()
    assert tank.schedule_ts == judged                      # still no forecast: no extra Onecta read
    c._weather = {"rows": [{"ts": START + h * 3600, "t": 5.0} for h in range(-6, 48)]}
    freezer.move_to(at(START + 120))
    await tank._on_interval()
    assert tank.schedule_ts == START + 120
    freezer.move_to(at(START + 180))
    await tank._on_interval()
    assert tank.schedule_ts == START + 120
