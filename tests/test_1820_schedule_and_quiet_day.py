"""#1820: a run more than a day away is still a schedule; a washbasin day is not an empty home."""
import datetime as dt
import json
from pathlib import Path

import pytest
from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_comfort as comfort
from custom_components.daikin_cycle_ml.engine import dhw_profile as profile
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from custom_components.daikin_cycle_ml.storage import dhw_samples
from tests.test_574_blueprint_support import _setup
from tests.test_651_dhw_profile import MON, _weeks
from tests.test_651_dhw_tank import _coord

SUNDAY = dt.datetime(2027, 1, 10, 11, 0, tzinfo=dt.UTC).timestamp()
RUNS = json.loads((Path(__file__).parent / "fixtures" / "dhw_small_uses_1735.json").read_text())["runs"]
DAY = [(SUNDAY + (m + i) * 60, c, f) for m, n, c, f in RUNS for i in range(n)]


def _row(weekday, hour):
    return {"weekday": weekday, "time_s": hour * 3600, "source": "schedule"}


@pytest.mark.parametrize(("rows", "after_h"), [
    ([_row("sunday", 11), _row("monday", 12)], 25),        # the reported week: 24.5 h after the start
    ([_row("sunday", 11), _row("wednesday", 11)], 72),
    ([_row("sunday", 11)], 168),
])
def test_next_run_more_than_a_day_away_is_known(rows, after_h):
    now = SUNDAY + 1800
    schedule = {"ts": now, "source": "schedule", "reheats": rows, "current": {"enabled": True}}
    slots = [{"slot": 40, "kwh_draw": 0.1, "p": 1.0}]
    learned = {"ready": True, "weekdays": {d: {"days": 5, "slots": slots} for d in profile.WEEKDAYS}}
    plan = comfort.plan(now=now, tz=dt.UTC, has_tank=True, tank_c=55.0, tank_ts=now, litres=230.0, loss_kph=0.05,
                        setpoint_c=55.0, hp_max_c=58.0, learned=learned, schedule=schedule)
    assert plan["scheduled_reheat"]["start_ts"] == SUNDAY + after_h * 3600
    assert plan["reason"] != "no_schedule"


def _profile(home):
    days = {f"2027-01-{d:02d}": (dt.date(2027, 1, d).weekday(), 1.0) for d in range(1, 10)}
    draws = [{"ts": dt.datetime(2027, 1, d, 8, tzinfo=dt.UTC).timestamp(), "kwh": 2.0} for d in range(1, 9)]
    return profile.profile(draws, days, lambda ts: (dt.datetime.fromtimestamp(ts, dt.UTC).date().isoformat(), 0),
                           lambda ts: 16, today="2027-01-10", week_of=lambda _d: 0, home=home)


def test_a_day_with_small_uses_lowers_the_expected_use():
    away, home = _profile(()), _profile({"2027-01-09"})
    assert away["away_days"] == ["2027-01-09"] and home["away_days"] == []
    assert (away["days"], home["days"]) == (8, 9)
    assert away["weekdays"]["saturday"]["kwh_day"] == 2.0      # only the Saturday with a draw
    assert home["weekdays"]["saturday"]["kwh_day"] == 1.0


def test_a_weekday_with_only_small_uses_has_no_pattern_yet():
    home = {"2027-01-02", "2027-01-09"}
    out = profile.profile([], {d: (5, 1.0) for d in home}, lambda ts: ("", 0), lambda ts: 0, today="2027-01-10",
                          week_of=lambda _d: 0, home=home)
    assert out["days"] == 2 and out["weekdays"] == {} and out["similar"] == {}


def test_recorded_washbasin_day_counts_as_home_and_a_level_tank_does_not():
    bounds = {"day": (DAY[0][0], DAY[-1][0] + 60)}
    assert balance.home_days(DAY, tank.draws(DAY, 230.0), bounds) == {"day"}
    assert balance.home_days(DAY, [{"ts": DAY[5][0], "end_ts": DAY[9][0]}], bounds) == set()    # a draw: not asked
    flat = [(ts, 50.0 - (ts - SUNDAY) / 3600 * 0.2, tank.OBSERVED) for ts, _, _ in DAY]
    assert balance.home_days(flat, [], bounds) == set()


async def test_learning_keeps_a_recorded_washbasin_day(hass):
    await hass.config.async_set_time_zone("UTC")
    usage = _coord(await _setup(hass)).dhw_tank
    monday = MON + 21 * 86400
    recorded = [(monday + (m + i) * 60, c, f) for m, n, c, f in RUNS for i in range(n) if m + i < 1440]
    await dhw_samples.insert(usage._conn(), [*_weeks(3, away=(16,)), *recorded])
    learned = await usage.async_learn(monday + 36 * 3600)
    assert learned["away_days"] == ["2026-11-18"]       # the day without any use; not the recorded one
    assert learned["days"] == 21
