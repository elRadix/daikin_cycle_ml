"""#1655: Forecast.Solar adds sunrise and sunset to the second, so no hour of the forecast was complete."""
from datetime import datetime
from types import SimpleNamespace

import pytest
from astral import Observer
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import pv_forecast_cache as cache
from custom_components.daikin_cycle_ml.pv_forecast_cache import HOUR, _bucket, _bucket_between

# The API keys each value by the end of its period. Sunrise and sunset are the times of the report.
API = {"2026-12-25T08:49:48+01:00": 0, "2026-12-25T09:00:00+01:00": 10, "2026-12-25T10:00:00+01:00": 200,
       **{f"2026-12-25T{h}:00:00+01:00": 100 * h for h in range(11, 17)}, "2026-12-25T16:21:52+01:00": 30,
       "2026-12-26T08:50:03+01:00": 0, "2026-12-26T09:00:00+01:00": 20, "2026-12-26T10:00:00+01:00": 300,
       **{f"2026-12-26T{h}:00:00+01:00": 50 * h for h in range(11, 17)}, "2026-12-26T16:22:35+01:00": 40}


SITE = Observer(53.1, 6.0)      # the sun rises and sets here at the times of the report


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
        found = _bucket(by_start(api), hours, SITE)
        assert sorted(found) == hours
        assert sum(found.values()) == pytest.approx(sum(v for k, v in api.items() if f"-{day}T" in k))
        assert found[ts(day, 3)] == found[ts(day, 22)] == 0
    assert found[ts(26, 8)] == 20 and found[ts(26, 9)] == 300 and found[ts(26, 16)] == 40
    # The night before and after the feed is dark too, the daylight there is not known.
    assert set(_bucket_between(by_start(api), 0.0, float("inf"), SITE)) == {ts(25) + h * HOUR for h in range(-7, 56)}


def test_a_hole_during_the_day_stays_unknown():
    rows = by_start(API)
    rows["2026-12-26T12:00:00+01:00"] = None
    del rows["2026-12-25T13:00:00+01:00"]
    found = _bucket(rows, [ts(25) + h * HOUR for h in range(48)], SITE)
    assert ts(25, 13) not in found and ts(26, 12) not in found and len(found) == 46


# --- #1686: a part of the feed that is missing is never zero production ---

CUT = {**{f"2026-12-25T{h}:00:00+01:00": v for h, v in ((12, 200), (13, 300), (14, 400), (15, 300), (16, 30))},
       "2026-12-25T16:21:52+01:00": 0,
       "2026-12-27T08:51:01+01:00": 20, "2026-12-27T09:00:00+01:00": 200, "2026-12-27T10:00:00+01:00": 300}


def test_missing_daylight_is_unknown_and_the_night_is_zero():
    found = _bucket_between(CUT, 0.0, float("inf"), SITE)
    day = range(8, 17)
    assert {h for h in range(24) if ts(25, h) in found} == {*range(24)} - {8, 9, 10, 11}
    assert not [h for h in day if ts(26, h) in found]                   # a whole day without data
    assert {h for h in range(24) if ts(27, h) in found} == {*range(24)} - {*range(11, 17)}
    assert found[ts(26, 3)] == found[ts(26, 22)] == found[ts(25, 17)] == 0
    assert sum(found.values()) == pytest.approx(sum(CUT.values()))


def test_without_a_place_or_a_sunset_nothing_is_filled():
    known = {ts(25, h) for h in range(12, 17)} | {ts(27, 9), ts(27, 10)}
    for site in (None, Observer(80.0, 6.0)):
        assert set(_bucket_between(CUT, 0.0, float("inf"), site)) == known


def test_a_day_with_a_clock_change_keeps_every_hour():
    rows = {"2026-10-24T08:15:30+02:00": 5, **{f"2026-10-24T{h:02d}:00:00+02:00": 100 for h in range(9, 19)},
            "2026-10-24T18:22:10+02:00": 0,
            "2026-10-25T07:17:20+01:00": 5, **{f"2026-10-25T{h:02d}:00:00+01:00": 100 for h in range(8, 18)}}
    first = datetime.fromisoformat("2026-10-25T00:00:00+02:00").timestamp()
    found = _bucket(rows, [first + h * HOUR for h in range(25)], SITE)
    assert len(found) == 25 and found[first] == found[first + 24 * HOUR] == 0


async def test_a_missing_day_of_one_roof_keeps_the_stored_forecast(hass, monkeypatch):
    """Two roof faces: the day that one feed lost comes from the cache, never as zero."""
    entries = [MockConfigEntry(domain="forecast_solar", data={"latitude": 53.1, "longitude": 6.0}) for _ in range(2)]
    for entry in entries:
        entry.add_to_hass(hass)
    ids = [entry.entry_id for entry in entries]
    full = by_start({**API, **{k.replace("-26T", "-27T"): v for k, v in API.items() if "-26T" in k}})
    feeds = [{eid: full for eid in ids}, {ids[0]: full, ids[1]: {k: v for k, v in full.items() if "-26T" not in k}}]
    stored = {}

    class Db:
        async def async_get_model_state(self, key):
            return stored.get(key)

        async def async_set_model_state(self, key, value):
            stored[key] = value

    async def read(hass_, ids_):
        return feeds[0]

    monkeypatch.setattr(cache, "async_solar_forecast_by_entry", read)
    coordinator = SimpleNamespace(db=Db(), energy_setup={"lines": {"solar": {"forecast_entries": ids}}})
    hours = [ts(26) + h * HOUR for h in range(24)]
    first = await cache.async_read(hass, coordinator, hours, ts(26) + 60)
    feeds.pop(0)
    again = await cache.async_read(hass, coordinator, hours, ts(26) + 120)
    assert first.status["status"] == "fresh" and again.watt_hours == first.watt_hours
    assert again.status["status"] == "partial" and set(again.cached) >= {ts(26, h) for h in range(9, 16)}
    stored.clear()
    empty = await cache.async_read(hass, coordinator, hours, ts(26) + 180)
    assert empty.status["status"] == "partial" and ts(26, 12) not in empty.watt_hours
