"""Both incomplete accounting streams can recover without sharing a watermark."""
import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import control_ledger, energy_statistics
from custom_components.daikin_cycle_ml import price_cost_tracker
from custom_components.daikin_cycle_ml.storage.db import CycleDB


async def test_solar_and_tariff_recover_together_without_double_count(hass, monkeypatch, tmp_path):
    day = "2026-01-02"
    start = dt.datetime.fromisoformat(day).replace(tzinfo=dt.UTC).timestamp()
    db = CycleDB(tmp_path / "overlap.db")
    await db.async_open()
    try:
        await db.async_initialize()
        c = SimpleNamespace(db=db, energy_setup={"lines":{"import_price":{"entity":"sensor.price"}}}, options={})
        meters = {"heat_pump":"sensor.hp", "solar":["sensor.pv"],"export":["sensor.export"]}
        stats = {}
        monkeypatch.setattr(energy_statistics,"meters",lambda *_: meters)
        monkeypatch.setattr(control_ledger,"_points",AsyncMock(return_value=[(start,.2)]))

        async def hourly(*_):
            return stats

        monkeypatch.setattr(energy_statistics,"_hourly",hourly)
        by_day = {day:{"all":{"data":{"el_kwh":3,"th_kwh":9}}}}

        async def refresh():
            await price_cost_tracker.async_update(hass,c,final=[day],by_day=by_day,tz=dt.UTC)
            return await energy_statistics.async_update(hass,c,final=[day],by_day=by_day,blocks={},tz=dt.UTC)

        first = await refresh()
        assert first["green_retry"] == [day]
        assert day in first["pending_heat_cost"]
        stats.update({
            "sensor.hp": {start - 3600: 0.0, **{start+i*3600: 3.0 if i==0 else 0.0 for i in range(24)}},
            "sensor.pv": {start: 5.0}, "sensor.export":{start: 4.0},
        })
        second = await refresh()
        assert second["heat_cost"] == pytest.approx(.6)
        assert second["green_kwh"] == 1
        assert second["days_heat_cost"] == second["days_green_kwh"] == 1
        assert "green_retry" not in second and "pending_heat_cost" not in second
        assert await refresh() == second
    finally:
        await db.async_close()
