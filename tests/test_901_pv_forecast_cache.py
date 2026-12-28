"""PV cache continuity, isolation and read-only safety (#901)."""
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import aiosqlite
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import energy_setup as es
from custom_components.daikin_cycle_ml import pv_forecast_cache as pv
from custom_components.daikin_cycle_ml.engine.day_plan import day_hours
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from homeassistant.components.energy import websocket_api
from homeassistant.exceptions import HomeAssistantError

H = 3600.0


def _coord(db, *ids):
    return SimpleNamespace(db=db, energy_setup={"lines": {"solar": {"forecast_entries": ids}}})


def _iso(at):
    return datetime.fromtimestamp(at, UTC).isoformat()


def _platform(hass, monkeypatch):
    out = {}
    async def forecast(_hass, eid):
        result = out.get(eid)
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(websocket_api, "async_get_energy_platforms", AsyncMock(return_value={"pv": forecast}))
    def add(eid):
        e = MockConfigEntry(domain="pv", entry_id=eid)
        e.add_to_hass(hass)
        return e
    return add, out


async def test_same_day_restart_uses_only_this_units_last_good_pv(hass, monkeypatch, tmp_path):
    add, feeds = _platform(hass, monkeypatch)
    add("a")
    h = day_hours(date(2026, 12, 14), ZoneInfo("Europe/Brussels"))
    path = tmp_path / "pv.db"
    db = CycleDB(path)
    await db.async_initialize()
    try:
        c = _coord(db, "a")
        feeds["a"] = {"wh_hours": {_iso(t): 675 for t in h}}
        first = await pv.async_read(hass, c, h, h[0] + 300)
        assert first.watt_hours == dict.fromkeys(h, 675.0)
        assert first.status == {"status": "fresh", "cached_hours": 0,
                                "covered_until_ts": h[-1] + H, "updated_ts": h[0] + 300}
    finally:
        await db.async_close()

    db = CycleDB(path)
    other = CycleDB(tmp_path / "other.db")
    await db.async_initialize()
    await other.async_initialize()
    try:
        c = _coord(db, "a")
        feeds["a"] = HomeAssistantError("offline")
        stale = await pv.async_read(hass, c, h, h[10])
        assert stale.watt_hours == first.watt_hours
        assert stale.status == {"status": "cached", "cached_hours": len(h) - 10,
                                "covered_until_ts": h[-1] + H, "updated_ts": h[0] + 300}
        # Actual solar boost/learning reader must not reinterpret the
        # Planner's persisted forecast as a freshly fetched input.
        assert await es.async_solar_forecast(hass, ["a"]) == {}
        none = await pv.async_read(hass, _coord(other, "a"), h, h[10])
        assert none.watt_hours == {} and none.status == {"status": "unavailable"}
        tomorrow = [t + 24 * H for t in h]
        expired = await pv.async_read(hass, c, tomorrow, tomorrow[0])
        assert expired.watt_hours == {} and expired.status == {"status": "unavailable"}
        assert await db.async_get_model_state(pv.KEY) == {}
    finally:
        await db.async_close()
        await other.async_close()


async def test_refreshed_hours_win_and_other_arrays_are_never_assumed_zero(hass, monkeypatch, tmp_path):
    add, feeds = _platform(hass, monkeypatch)
    add("a")
    b = add("b")
    add("replacement")
    h = day_hours(date(2026, 12, 15), ZoneInfo("Europe/Brussels"))
    db = CycleDB(tmp_path / "pv.db")
    await db.async_initialize()
    try:
        c = _coord(db, "a", "b", "a")
        feeds["a"] = {"wh_hours": {_iso(h[10]): 600, _iso(h[11]): 680, _iso(h[12]): 700}}
        feeds["b"] = {"wh_hours": {_iso(h[10]): 0, _iso(h[11]): 180,
                                   _iso(h[12]): -1, "bad": 9, _iso(h[13]): float("inf")}}
        first = await pv.async_read(hass, c, h, h[10])
        assert first.watt_hours == {h[10]: 600, h[11]: 860}
        assert first.status["status"] == "partial" and first.status["covered_until_ts"] == h[12]
        # A later fetch updates the revised hour; a partial failure in
        # array B retains its earlier valid report for that hour.
        feeds["a"] = {"wh_hours": {_iso(h[10]): 300, _iso(h[10] + H / 2): 150,
                                   _iso(h[12]): True, _iso(h[13]): float("nan")}}
        feeds["b"] = OSError("offline")
        second = await pv.async_read(hass, c, h, h[10] + 10)
        assert second.watt_hours == {h[10]: 450, h[11]: 860}
        assert second.status["status"] == "partial" and second.status["cached_hours"] == 2
        # Configuration changes in the same HA entry also invalidate its quotes.
        hass.config_entries.async_update_entry(b, data={"new_array": True})
        assert (await pv.async_read(hass, c, h, h[10] + 20)).watt_hours == {}
        changed = await pv.async_read(hass, _coord(db, "a", "replacement"), h, h[10] + 30)
        assert changed.watt_hours == {}
        feeds["replacement"] = {"wh_hours": {_iso(h[10]): 40}}
        assert (await pv.async_read(hass, _coord(db, "a", "replacement"), h, h[10] + 40)).watt_hours == {h[10]: 490}
        assert (await pv.async_read(hass, _coord(db, "a", "removed"), h, h[10] + 50)).watt_hours == {}
        unconfigured = await pv.async_read(hass, _coord(db), h, h[10] + 60)
        assert unconfigured.watt_hours == {} and unconfigured.status is None
    finally:
        await db.async_close()


@pytest.mark.parametrize(("day", "zone", "count"), [
    (date(2026, 3, 29), "Europe/Brussels", 23), (date(2026, 10, 25), "Europe/Brussels", 25),
    (date(2026, 12, 15), "Asia/Kolkata", 24),
])
async def test_local_day_preserves_distinct_hour_boundaries_and_zero_forecast(hass, monkeypatch, day, zone, count):
    add, feeds = _platform(hass, monkeypatch)
    add("a")
    hours = day_hours(day, ZoneInfo(zone))
    db = SimpleNamespace(async_get_model_state=AsyncMock(return_value=None), async_set_model_state=AsyncMock())
    feeds["a"] = {"wh_hours": {_iso(h): j for j, h in enumerate(hours)}}
    result = await pv.async_read(hass, _coord(db, "a"), hours, hours[0])
    assert len(result.watt_hours) == count and result.watt_hours[hours[0]] == 0
    assert result.watt_hours == dict(zip(hours, range(count)))
    assert result.status["covered_until_ts"] == hours[-1] + H


async def test_disk_unavailable_does_not_discard_real_forecast(hass, monkeypatch):
    add, feeds = _platform(hass, monkeypatch)
    add("a")
    h = day_hours(date(2026, 12, 15), UTC)
    feeds["a"] = {"wh_hours": {_iso(h[0]): 20}}
    db = SimpleNamespace(async_get_model_state=AsyncMock(side_effect=aiosqlite.OperationalError),
                         async_set_model_state=AsyncMock(side_effect=aiosqlite.OperationalError))
    result = await pv.async_read(hass, _coord(db, "a"), h, h[0])
    assert result.watt_hours == {h[0]: 20}


def test_corrupt_or_mismatched_persisted_rows_are_not_served():
    src = ["pv", "2026-12-01"]
    hours = [200.0, 3800.0]
    now = 500.0
    old = {"a": {"source": src, "version": pv.CACHE_VERSION, "rows": [
        "bad", [200, 1], [3600, 1, 450], [200, -1, 450], [200, None, 450], [200, 1, True], [200, 1, 700],
        [200, 1, 50], [200, 1, 450],
    ]}, "b": {"source": src, "version": pv.CACHE_VERSION, "rows": "bad"}}
    assert pv._stored(old, "a", src, hours, now) == {200.0: (1.0, 450.0)}
    assert pv._stored(old, "b", src, hours, now) == {}
    assert not pv._stored(old, "unknown", src, hours, now)
    assert not pv._stored(old, "a", ["other"], hours, now)


def test_repeated_iso_offsets_do_not_double_budget_and_naive_time_is_not_local():
    start = datetime(2026, 12, 15, tzinfo=UTC).timestamp()
    values = {"2026-12-15T01:00+01:00": 90, "2026-12-15T00:00Z": 100, "2026-12-15T00:15": 999}
    assert pv._bucket(values, [start]) == {start: 100}


async def test_stalled_provider_uses_same_day_snapshot(hass, monkeypatch):
    import asyncio

    MockConfigEntry(domain="pv", entry_id="a").add_to_hass(hass)
    db = SimpleNamespace(async_get_model_state=AsyncMock(), async_set_model_state=AsyncMock())
    h = day_hours(date(2026, 12, 15), UTC)
    identity = ["pv", hass.config_entries.async_get_entry("a").modified_at.isoformat()]
    db.async_get_model_state.return_value = {"a": {"source": identity, "version": pv.CACHE_VERSION, "rows": [[h[0], 50, h[0]]]}}
    async def stalled(*args):
        await asyncio.sleep(60)
    monkeypatch.setattr(websocket_api, "async_get_energy_platforms", AsyncMock(return_value={"pv": stalled}))
    monkeypatch.setattr(es, "SOLAR_PROVIDER_TIMEOUT_S", 0.01)
    result = await pv.async_read(hass, _coord(db, "a"), h, h[0] + 30)
    assert result.watt_hours == {h[0]: 50} and result.status["cached_hours"] == 1


def test_expired_pv_slots_do_not_mark_a_recovered_provider_as_cached():
    hours = [0.0, H, 2 * H]
    values = {0.0: (80.0, 0.0), H: (200.0, H), 2 * H: (300.0, H)}
    result = pv._combine([values], [{H: 200.0, 2 * H: 300.0}], hours, H)
    assert result.watt_hours[0.0] == 80.0
    assert result.status == {"status": "fresh", "cached_hours": 0,
                             "covered_until_ts": 3 * H, "updated_ts": H}
    past_only = pv._combine([{0.0: values[0.0]}], [{}], hours, H)
    assert past_only.watt_hours == {0.0: 80.0}
    assert past_only.status == {"status": "unavailable"}


async def test_fractional_timezone_uses_full_provider_intervals(hass, monkeypatch):
    add, feeds = _platform(hass, monkeypatch)
    add("a")
    add("b")
    hours = day_hours(date(2026, 12, 22), ZoneInfo("Asia/Kathmandu"))
    start = hours[0]
    utc_hour = start // H * H
    db = SimpleNamespace(async_get_model_state=AsyncMock(return_value=None), async_set_model_state=AsyncMock())
    feeds["a"] = {"wh_hours": {42: 999, _iso(utc_hour): 0, _iso(utc_hour + H): 800,
                              _iso(utc_hour + 2 * H): 400, _iso(utc_hour + 3 * H): 400}}
    # The second source has an actual half-hour hole in the second UTC hour.
    feeds["b"] = {"wh_hours": {_iso(utc_hour): 200, _iso(utc_hour + H / 2): 0,
                              _iso(utc_hour + H): 400, _iso(utc_hour + 2 * H): 200,
                              _iso(utc_hour + 2.5 * H): 200, _iso(utc_hour + 3 * H): 200}}
    planner = await pv.async_read(hass, _coord(db, "a", "b"), hours, start)
    assert planner.watt_hours == {hours[0]: 500, hours[2]: 800}
    live = await pv.async_live_hourly(hass, ["a", "b"], {})
    assert live == {utc_hour: 200, utc_hour + 2 * H: 800}
    local_feed = {"wh_hours": {_iso(start): 400, _iso(start + H): 800, _iso(start + 2 * H): 0}}
    feeds["a"] = local_feed
    assert await pv.async_live_hourly(hass, ["a"], {}) == {utc_hour + H: 700, utc_hour + 2 * H: 200}



async def test_live_grids_do_not_require_a_complete_utc_hour_for_local_coverage(hass, monkeypatch):
    MockConfigEntry(domain="pv", entry_id="a").add_to_hass(hass)
    local_start = 1797876900.0  # Kathmandu midnight on December 22, 2026.
    reader = AsyncMock(return_value={"a": {_iso(local_start): 1000}})
    monkeypatch.setattr(pv, "async_solar_forecast_by_entry", reader)
    assert await pv.async_live_grids(hass, [], {}, local_hours=[local_start]) == ({}, {})
    reader.assert_not_awaited()
    assert await pv.async_live_grids(hass, ["a"], {}, local_hours=[local_start]) == ({}, {local_start: 1000})
    reader.assert_awaited_once_with(hass, ["a"])
