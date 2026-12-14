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
