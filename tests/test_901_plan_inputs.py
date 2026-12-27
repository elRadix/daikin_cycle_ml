"""The advisory plan can show cached PV and tariff independently."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import pv_forecast_cache as pv
from tests.test_652_plan_builder import NOON, _wire, _with_history


async def test_same_day_pv_fallback_does_not_change_raw_solar_or_price_source(hass, monkeypatch):
    c = await _with_history(hass)
    await _wire(hass, c, NOON, monkeypatch)
    freshness = {"status": "cached", "updated_ts": NOON - 900, "covered_until_ts": NOON + 3600}
    simulated = pv.Snapshot({NOON: 2400.0}, freshness)
    mocked = AsyncMock(return_value=simulated)
    monkeypatch.setattr(pb.pv_forecast_cache, "async_read", mocked)
    monkeypatch.setattr(pb.tariff_preview, "async_preview", AsyncMock(return_value={
        "status": "preview", "freshness": freshness, "current": 0.1,
    }))
    fixed = [(NOON - 43200, 0.25)]
    monkeypatch.setattr(pb, "prices", AsyncMock(return_value=(fixed, "fixed")))
    raw_solar = AsyncMock(side_effect=AssertionError("Planner should use validated advisory PV"))
    monkeypatch.setattr(pb, "solar", raw_solar)
    res = await pb.async_refresh(hass, c, now=NOON)
    assert res["input_freshness"]["pv"] == res["input_freshness"]["price"] == freshness
    assert next(row for row in res["solar"] if row["ts"] == NOON)["kw"] == 2.4
    assert res["price_kind"] == "fixed"
    assert next(row for row in res["price"] if row["ts"] == NOON)["v"] == 0.25
    mocked.assert_awaited_once()
    raw_solar.assert_not_awaited()


async def test_optional_tariff_status_and_freshness_are_independent(hass, monkeypatch):
    c = await _with_history(hass)
    automatic = AsyncMock(return_value={"status": "ambiguous"})
    monkeypatch.setattr(pb.tariff_preview, "async_preview", automatic)
    unknown = await pb.async_refresh(hass, c, now=NOON)
    assert unknown["tariff_preview"] == {"status": "ambiguous"}
    assert "price" not in unknown.get("input_freshness", {})

    monkeypatch.setattr(pb, "prices", AsyncMock(return_value=([], "dynamic")))
    fresh = {"status": "fresh", "updated_ts": NOON}
    monkeypatch.setattr(pb.tariff_preview, "async_configured_preview", AsyncMock(return_value={"freshness": fresh}))
    current = await pb.async_refresh(hass, c, now=NOON)
    assert "tariff_preview" not in current
    assert current["input_freshness"]["price"] == fresh


async def test_raw_solar_consumers_ignore_bad_timestamps(hass, monkeypatch):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    MockConfigEntry(domain="pv", entry_id="one").add_to_hass(hass)
    coordinator = SimpleNamespace(energy_setup={"lines": {"solar": {"forecast_entries": ["one"]}}})
    monkeypatch.setattr(pb.pv_forecast_cache, "async_solar_forecast_by_entry", AsyncMock(return_value={
        "one": {"not a timestamp": 1500, "2026-12-06T11:00:00+00:00": 500},
    }))
    assert await pb.solar(hass, coordinator) == {NOON: 500}


async def test_input_refresh_can_run_without_a_sensor_listener(hass, monkeypatch):
    c = await _with_history(hass)
    coordinator = SimpleNamespace(db=c.db)
    refresh = AsyncMock()
    monkeypatch.setattr(pb, "async_refresh", refresh)
    actual_watch = pb.plan_input_watch.async_watch_inputs
    watcher = []

    def inspect(hass, coordinator, refresh_inputs):
        w = actual_watch(hass, coordinator, refresh_inputs)
        watcher.append(w)
        return w

    monkeypatch.setattr(pb.plan_input_watch, "async_watch_inputs", inspect)
    stop = await pb.async_setup_plan(hass, coordinator)
    assert stop is not None
    try:
        await watcher[0].async_refresh()
        assert refresh.await_count == 2
    finally:
        stop()
