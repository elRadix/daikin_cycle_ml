"""Exercise db-backed weather fallback through HA, without a live provider."""
from __future__ import annotations

import datetime as dt
import sqlite3
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.const import CONF_WEATHER_ENTITY
from custom_components.daikin_cycle_ml.coordinator import _forecast_day
from custom_components.daikin_cycle_ml.engine import price_shift
from custom_components.daikin_cycle_ml.engine import weather_forecast as wf
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from tests.test_508_period_reports_coordinator import _coord, _mk_db
from tests.test_547_weather_forecast import ENT, _resp


@pytest.mark.parametrize(("date", "hours"), [(dt.date(2026, 3, 29), 23), (dt.date(2026, 10, 25), 25)])
async def test_local_day_weather_snapshot_survives_outage_restart_and_partial_refresh(
    hass, tmp_path, monkeypatch, date, hours,
):
    from zoneinfo import ZoneInfo

    hass.config.time_zone = "Europe/Brussels"
    start = dt.datetime.combine(date, dt.time.min, ZoneInfo(hass.config.time_zone)).timestamp()
    end = start + hours * 3600
    entry = er.async_get(hass).async_get_or_create("weather", "test", "location", suggested_object_id="home")
    assert entry.entity_id == ENT
    hass.states.async_set(ENT, "cloudy", {"temperature_unit": "°C"})
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.hass = hass
        c.options = {CONF_WEATHER_ENTITY: ENT}
        call = AsyncMock(return_value=_resp([-1] * hours, start=start))
        monkeypatch.setattr(type(hass.services), "async_call", call)
        await c._maybe_refresh_weather(start)
        good = c._weather_aligned(start, for_planning=True)
        assert good["cache_status"] == {"status": "fresh", "updated_ts": start, "covered_until_ts": end}
        assert len(good["rows"]) == hours

        hass.states.async_set(ENT, "unavailable")
        reopened = _coord(db)
        reopened.hass, reopened.options = hass, dict(c.options)
        outage_at = start + 8 * 3600
        await reopened._maybe_refresh_weather(outage_at)
        cached = reopened._weather_aligned(outage_at, for_planning=True)
        assert cached["cache_status"]["status"] == "cached" and len(cached["rows"]) == hours
        assert cached["cache_status"]["updated_ts"] == start
        assert reopened._weather_aligned(outage_at)["rows"] == []
        assert reopened._weather_windows(outage_at, for_planning=True)["rest"]["covered_s"] == end - outage_at
        assert reopened._weather_windows(outage_at) == {}
        assert call.await_count == 1

        hass.states.async_set(ENT, "sunny", {"temperature_unit": "°C"})
        call.return_value = _resp([8], start=outage_at)
        call.side_effect = None
        await reopened._maybe_refresh_weather(outage_at + 1)
        partial = reopened._weather_aligned(outage_at + 1, for_planning=True)
        assert partial["cache_status"]["status"] == "partial"
        assert len(partial["rows"]) == hours
        assert wf.t_at(partial["rows"], outage_at) == 8
        assert [r["t"] for r in reopened._weather_aligned(outage_at + 1)["rows"]] == [8]
        assert await db.async_get_model_state(wf.CACHE_KEY) == {
            "entity": ENT, "identity": [entry.id, entry.platform, entry.config_entry_id],
            "zone": hass.config.time_zone, "rows": reopened._weather["rows"],
        }

        hass.states.async_set(ENT, "unavailable")
        await reopened._maybe_refresh_weather(end)
        assert reopened._weather_aligned(end, for_planning=True)["cache_status"]["status"] == "unavailable"

        # Another registered provider cannot inherit yesterday's snapshot.
        other = er.async_get(hass).async_get_or_create("weather", "test", "other", suggested_object_id="other")
        hass.states.async_set(other.entity_id, "unavailable")
        reopened.options[CONF_WEATHER_ENTITY] = other.entity_id
        await reopened._maybe_refresh_weather(end)
        assert not reopened._weather.get("rows")
        assert reopened._weather_aligned(end, for_planning=True)["cache_status"] == {"status": "unavailable"}
    finally:
        await db.async_close()


@pytest.mark.parametrize("provider_error", [HomeAssistantError, TimeoutError, OSError])
async def test_weather_service_and_sqlite_outage_remain_read_only(hass, tmp_path, monkeypatch, provider_error):
    now = dt.datetime(2026, 12, 14, 0, tzinfo=dt.UTC).timestamp()
    hass.config.time_zone = "UTC"
    er.async_get(hass).async_get_or_create("weather", "test", "location", suggested_object_id="home")
    hass.states.async_set(ENT, "sunny", {"temperature_unit": "°C"})
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.hass, c.options = hass, {CONF_WEATHER_ENTITY: ENT}
        call = AsyncMock(return_value=_resp([0] * 24, start=now))
        monkeypatch.setattr(type(hass.services), "async_call", call)
        get = AsyncMock(side_effect=sqlite3.OperationalError("fixture busy"))
        save = AsyncMock(side_effect=sqlite3.OperationalError("fixture busy"))
        monkeypatch.setattr(db, "async_get_model_state", get)
        monkeypatch.setattr(db, "async_set_model_state", save)
        await c._maybe_refresh_weather(now)
        call.side_effect = provider_error("fixture unavailable")
        await c._maybe_refresh_weather(now + 3601)
        plan_weather = c._weather_aligned(now + 3602, for_planning=True)
        assert plan_weather["cache_status"]["status"] == "cached"
        assert plan_weather["rows"] and plan_weather["error"] == "fixture unavailable"
        plan = {"house": {"ok": True}, "actions": [{"start": now, "end": now + 7200, "kind": "preheat"}],
                "input_freshness": {"weather": plan_weather["cache_status"]}}
        assert price_shift.decide(plan, now=now + 3602, defrost=False, solar_want=False)["want"] is None
        assert c._weather_aligned(now + 3602)["rows"] == []
    finally:
        await db.async_close()


def test_cache_sanitizes_loaded_rows_and_keeps_gap_visible():
    now = 200000.0
    good = {"ts": now, "t": 2.0, "cloud": None, "received_ts": now - 3600}
    prior = [
        None, {**good, "ts": float("inf")}, {**good, "t": False},
        {**good, "t": 99}, {**good, "received_ts": now + 1},
        {**good, "received_ts": now - 86401}, {**good, "ts": now - 3600},
        {**good, "ts": now + 7200}, good,
    ]
    rows = wf.merge_day_rows(prior, [{"ts": now + 3600, "t": -4, "cloud": 80}],
                             start=now, end=now + 7200, now=now)
    assert rows == [good, {"ts": now + 3600, "t": -4.0, "cloud": 80.0, "received_ts": now}]
    assert wf.merge_day_rows({}, None, start=now, end=now + 7200, now=now) == []
    assert wf.cache_status(rows, now, now - 3 * 3600 - 1, outage=False)["status"] == "cached"
    assert wf.cache_status(rows, now, None, outage=False)["status"] == "cached"


async def test_cached_weather_in_plan_is_tagged_and_not_used_as_delayed_advice(
    hass, monkeypatch,
):
    from types import SimpleNamespace

    from custom_components.daikin_cycle_ml import heat_arrival_tracker
    from custom_components.daikin_cycle_ml import plan_builder as pb
    from tests.test_652_plan_builder import NOON, _wire, _with_history

    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    await _wire(hass, c, NOON, monkeypatch)
    wx = c._weather_aligned(NOON)
    seen = []
    start = SimpleNamespace(room_c=20.5, delay_h=2.0, pending_kw=0.0, observed_peak_kw=4.2)
    monkeypatch.setattr(heat_arrival_tracker, "async_plan_start", AsyncMock(return_value=start))

    def delayed(**kw):
        seen.append(kw["forecast_window"](NOON, NOON + 3600))
        return None

    monkeypatch.setattr(pb.dp, "delayed_advice", delayed)
    monkeypatch.setattr(c, "_weather_aligned", lambda *_a, **_kw: {
        **wx, "cache_status": {"status": "cached", "updated_ts": NOON - 3600}})
    await pb.async_refresh(hass, c, now=NOON)
    assert c.day_plan["input_freshness"]["weather"]["status"] == "cached"
    assert any(t["src"] == "forecast" for t in c.day_plan["t_out"])
    assert seen == [None]


@pytest.mark.parametrize("replace", ["config", "registry"])
async def test_weather_fetch_in_flight_cannot_publish_for_a_replaced_provider(
    hass, monkeypatch, replace,
):
    now = dt.datetime(2026, 12, 14, 0, tzinfo=dt.UTC).timestamp()
    hass.config.time_zone = "UTC"
    reg = er.async_get(hass)
    reg.async_get_or_create("weather", "test", "location", suggested_object_id="home")
    hass.states.async_set(ENT, "sunny", {"temperature_unit": "°C"})
    c = _coord()
    c.hass, c.options = hass, {CONF_WEATHER_ENTITY: ENT}

    async def fetch(*args, **kwargs):
        if replace == "config":
            c.options[CONF_WEATHER_ENTITY] = "weather.other"
        else:
            reg.async_remove(ENT)
            reg.async_get_or_create("weather", "test", "different_home", suggested_object_id="home")
        return _resp([5], start=now)

    monkeypatch.setattr(type(hass.services), "async_call", fetch)
    await c._maybe_refresh_weather(now)
    assert c._weather is None


async def test_weather_sensor_changes_refresh_and_explicit_switch_clears_immediately(hass, monkeypatch):
    now = dt.datetime(2026, 12, 14, 0, tzinfo=dt.UTC).timestamp()
    hass.config.time_zone = "UTC"
    er.async_get(hass).async_get_or_create("weather", "test", "location", suggested_object_id="home")
    hass.states.async_set(ENT, "sunny", {"temperature_unit": "°C"})
    c = _coord()
    c.hass, c.options = hass, {CONF_WEATHER_ENTITY: ENT}
    call = AsyncMock(return_value=_resp([5, 5], start=now))
    monkeypatch.setattr(type(hass.services), "async_call", call)
    await c._maybe_refresh_weather(now)
    assert c._heat_forecast_at(now, _forecast_day(hass, now))["weather_cache_status"]["status"] == "fresh"
    await c._maybe_refresh_weather(now + 30)
    assert call.await_count == 1
    hass.states.async_set(ENT, "cloudy", {"temperature_unit": "°C"})
    call.return_value = _resp([6, 6], start=now)
    await c._maybe_refresh_weather(now + 61)
    assert call.await_count == 2 and c._weather["rows"][0]["t"] == 6
    c.options[CONF_WEATHER_ENTITY] = "weather.other"
    assert c._weather_aligned(now + 61, for_planning=True) == {}


@pytest.mark.parametrize(("offsets", "expected"), [
    ((0, 2), 3600),
    ((1, 2), None),
    ((0, 1, 3), 7200),
])
def test_cached_weather_coverage_stops_at_first_gap(offsets, expected):
    now = 200000.0
    rows = [{"ts": now + offset * 3600, "t": 5.0, "received_ts": now - 60}
            for offset in offsets]
    state = wf.cache_status(rows, now, None, outage=True)
    assert state["status"] == "cached"
    assert state["covered_until_ts"] == (now + expected if expected is not None else None)


async def test_weather_fallback_is_invalidated_by_same_entry_location_change(hass, tmp_path, monkeypatch):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    now = dt.datetime(2026, 12, 14, 12, tzinfo=dt.UTC).timestamp()
    hass.config.time_zone = "UTC"
    source = MockConfigEntry(domain="met", data={"latitude": 51.2, "longitude": 4.4})
    source.add_to_hass(hass)
    entry = er.async_get(hass).async_get_or_create("weather", "met", "location",
                                                   suggested_object_id="home", config_entry=source)
    assert entry.entity_id == ENT
    hass.states.async_set(ENT, "sunny", {"temperature_unit": "°C"})
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.hass, c.options = hass, {CONF_WEATHER_ENTITY: ENT}
        call = AsyncMock(return_value=_resp([5, 6], start=now))
        monkeypatch.setattr(type(hass.services), "async_call", call)
        await c._maybe_refresh_weather(now)
        assert len(c._weather_aligned(now, for_planning=True)["rows"]) == 2

        hass.states.async_set(ENT, "unavailable")
        unchanged = _coord(db)
        unchanged.hass, unchanged.options = hass, dict(c.options)
        await unchanged._maybe_refresh_weather(now + 60)
        assert unchanged._weather_aligned(now + 60, for_planning=True)["cache_status"]["status"] == "cached"

        hass.config_entries.async_update_entry(source, data={"latitude": 60.4, "longitude": 5.3})
        assert c._weather_aligned(now + 61, for_planning=True) == {}
        await c._maybe_refresh_weather(now + 61)
        assert c._weather_aligned(now + 61, for_planning=True)["cache_status"] == {"status": "unavailable"}
        assert call.await_count == 1

        # A fresh coordinator must also reject the previous location's DB rows.
        reopened = _coord(db)
        reopened.hass, reopened.options = hass, dict(c.options)
        await reopened._maybe_refresh_weather(now + 62)
        assert reopened._weather_aligned(now + 62, for_planning=True)["cache_status"] == {"status": "unavailable"}
    finally:
        await db.async_close()


@pytest.mark.parametrize("cancel", [False, True])
async def test_stalled_weather_service_times_out_to_same_source_cache(hass, tmp_path, monkeypatch, cancel):
    import asyncio

    now = dt.datetime(2026, 12, 14, 12, tzinfo=dt.UTC).timestamp()
    hass.config.time_zone = "UTC"
    er.async_get(hass).async_get_or_create("weather", "test", "location", suggested_object_id="home")
    hass.states.async_set(ENT, "sunny", {"temperature_unit": "°C"})
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.hass, c.options = hass, {CONF_WEATHER_ENTITY: ENT}
        call = AsyncMock(return_value=_resp([4] * 4, start=now))
        monkeypatch.setattr(type(hass.services), "async_call", call)
        await c._maybe_refresh_weather(now)
        entered, stopped = asyncio.Event(), asyncio.Event()

        async def stall(*_args, **_kwargs):
            entered.set()
            try:
                await asyncio.Future()
            finally:
                stopped.set()

        call.side_effect = stall
        if cancel:
            task = asyncio.create_task(c._maybe_refresh_weather(now + 3601))
            await asyncio.wait_for(entered.wait(), timeout=0.5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert c._weather.get("error") is None
        else:
            monkeypatch.setattr(wf, "PROVIDER_TIMEOUT_S", 0.01)
            await asyncio.wait_for(c._maybe_refresh_weather(now + 3601), timeout=0.5)
            fallback = c._weather_aligned(now + 3601, for_planning=True)
            assert fallback["cache_status"]["status"] == "cached"
            assert len(fallback["rows"]) == 4 and {r["t"] for r in fallback["rows"]} == {4.0}
            assert c._weather_aligned(now + 3601)["rows"] == []
        assert stopped.is_set()
    finally:
        await db.async_close()
