"""#1655: Forecast.Solar adds sunrise and sunset to the second, so no hour of the forecast was complete."""
from datetime import datetime

import pytest

from custom_components.daikin_cycle_ml.pv_forecast_cache import HOUR, _bucket, _bucket_between

# The API keys each value by the end of its period. Sunrise and sunset are the times of the report.
API = {"2026-12-25T08:49:48+01:00": 0, "2026-12-25T09:00:00+01:00": 10, "2026-12-25T10:00:00+01:00": 200,
       **{f"2026-12-25T{h}:00:00+01:00": 100 * h for h in range(11, 17)}, "2026-12-25T16:21:52+01:00": 30,
       "2026-12-26T08:50:03+01:00": 0, "2026-12-26T09:00:00+01:00": 20, "2026-12-26T10:00:00+01:00": 300,
       **{f"2026-12-26T{h}:00:00+01:00": 50 * h for h in range(11, 17)}, "2026-12-26T16:22:35+01:00": 40}


def ts(day, hour=0):
    return datetime.fromisoformat(f"2026-12-{day}T{hour:02d}:00:00+01:00").timestamp()


def by_start(api):
    """`energy_by_period_start` of Home Assistant's forecast_solar: each value moves to the previous time."""
    times = sorted(api)
    return {start: api[end] for start, end in zip(times, times[1:], strict=False)
            if api[end] or "T00:00:00" not in end}


@pytest.mark.parametrize("midnight", [False, True])
def test_both_days_are_complete_and_no_energy_is_lost(midnight):
    api = {**API, "2026-12-26T00:00:00+01:00": 0} if midnight else API
    for day in (25, 26):
        hours = [ts(day) + h * HOUR for h in range(24)]
        found = _bucket(by_start(api), hours)
        assert sorted(found) == hours
        assert sum(found.values()) == pytest.approx(sum(v for k, v in api.items() if f"-{day}T" in k))
        assert found[ts(day, 3)] == found[ts(day, 22)] == 0
    assert found[ts(26, 8)] == 20 and found[ts(26, 9)] == 300 and found[ts(26, 16)] == 40
    assert set(_bucket_between(by_start(api), 0.0, float("inf"))) == {ts(25) + h * HOUR for h in range(48)}


def test_a_hole_during_the_day_stays_unknown():
    rows = by_start(API)
    rows["2026-12-26T12:00:00+01:00"] = None
    del rows["2026-12-25T13:00:00+01:00"]
    found = _bucket_between(rows, 0.0, float("inf"))
    assert ts(25, 13) not in found and ts(26, 12) not in found and len(found) == 46
