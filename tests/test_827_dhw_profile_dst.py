"""DHW pattern coverage uses the elapsed length of the local date."""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_profile as profile


@pytest.mark.parametrize(("day", "minutes", "elapsed", "eligible"), [
    ("2026-03-29", 1110, 1380, True),  # 80.43% exceeds the minimum
    ("2026-10-25", 1152, 1500, False),  # 76.8% falls below the minimum
    ("2026-10-25", 1200, 1500, True),  # exactly 80% on the long day
    ("2026-10-26", 1152, 1440, True),  # exactly 80% on an ordinary day
])
def test_dhw_pattern_training_uses_elapsed_local_day(day, minutes, elapsed, eligible):
    zone = ZoneInfo("Europe/Brussels")
    date = dt.date.fromisoformat(day)
    start = dt.datetime.combine(date, dt.time(), zone).timestamp()
    samples = [(start + i * 60, 42.0, 4) for i in range(minutes)]

    def day_of(ts):
        local = dt.datetime.fromtimestamp(ts, zone).date()
        return local.isoformat(), local.weekday()

    coverage = profile.days_of(samples, day_of, zone=zone)
    assert coverage[day][1] == pytest.approx(minutes / elapsed)
    model = profile.profile(
        [{"ts": start + 60, "kwh": 1.0}], coverage, day_of, lambda _ts: 1,
        today=(date + dt.timedelta(days=1)).isoformat(), week_of=lambda _day: 0,
    )
    assert model["days"] == int(eligible)


@pytest.mark.parametrize(("day", "minutes", "eligible"), [
    ("2026-03-29", 1110, True), ("2026-10-25", 1152, False),
])
async def test_usage_learns_dst_coverage_in_configured_timezone(hass, day, minutes, eligible):
    from custom_components.daikin_cycle_ml.storage import dhw_samples
    from tests.test_574_blueprint_support import _setup
    from tests.test_651_dhw_tank import _coord

    await hass.config.async_set_time_zone("Europe/Brussels")
    usage = _coord(await _setup(hass)).dhw_tank
    zone = ZoneInfo("Europe/Brussels")
    date = dt.date.fromisoformat(day)
    start = dt.datetime.combine(date, dt.time(), zone).timestamp()
    end = dt.datetime.combine(date + dt.timedelta(days=1), dt.time(12), zone).timestamp()
    await dhw_samples.insert(
        usage._conn(), [(start + i * 60, 45.0 if i < 80 else 42.0, 4) for i in range(minutes)],
    )
    assert (await usage.async_learn(end))["days"] == int(eligible)


def test_exact_56_completed_dates_including_dst():
    zone = ZoneInfo("Europe/Brussels")
    today = dt.date(2026, 11, 3)
    oldest = today - dt.timedelta(days=56)
    start = profile.history_start(today, zone)
    assert dt.datetime.fromtimestamp(start, zone).date() == oldest
    assert profile.week_age(today, oldest.isoformat()) == 7
    assert profile.week_age(today, (oldest - dt.timedelta(days=1)).isoformat()) == 8
    covered = {}
    draws = []
    for i in range(57):
        day = oldest - dt.timedelta(days=1) + dt.timedelta(days=i)
        covered[day.isoformat()] = (day.weekday(), 1)
        draws.append({"ts": dt.datetime.combine(day, dt.time(12), zone).timestamp(), "kwh": 2})
    result = profile.profile(draws, covered,
        lambda ts: (dt.datetime.fromtimestamp(ts, zone).date().isoformat(),
                    dt.datetime.fromtimestamp(ts, zone).weekday()),
        lambda _ts: 24, today=today.isoformat(), week_of=lambda d: profile.week_age(today, d))
    assert result["days"] == 56
    assert all(v["days"] == 8 for v in result["weekdays"].values())
