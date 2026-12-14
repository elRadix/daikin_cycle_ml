"""The advisory plan can show cached PV and tariff independently."""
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
