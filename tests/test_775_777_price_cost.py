"""Finalized tariffs use aligned, normalized energy and explicit coverage."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import control_ledger, energy_statistics as es, price_cost_tracker as tracker
from custom_components.daikin_cycle_ml.engine import day_plan, price_cost
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from custom_components.daikin_cycle_ml import fixed_tariff
from tests.test_1489_avoided_cost_retry import _audited_history, _event, _registered_price

H = 3600


@pytest.mark.parametrize(("day", "n"), [("2026-03-29", 23), ("2026-10-25", 25), ("2026-10-26", 24)])
def test_same_daily_profile_never_manufactures_dst_savings(day, n):
    tz = ZoneInfo("Europe/Brussels")
    starts = day_plan.day_hours(dt.date.fromisoformat(day), tz)
    assert len(starts) == n
    rows = {h:(dt.datetime.fromtimestamp(h,tz).hour, 0.0, .20) for h in starts}
    relevant = [h for h,(lh,_,_) in rows.items() if lh == 2] or [starts[2]]
    target = rows[relevant[0]][0]
    for i, h in enumerate(relevant):
        rows[h] = (target, 1.0, .10 if i == 0 else .30)
    it = price_cost.day_item(day, rows, heat_kwh=72, usual={target:1}, fixed=False)
    assert it["normal_cost"] == it["cost"] and it["saved"] == 0
    partial_rows = {h: (lh, None if h in starts[-3:] else kwh, p) for h, (lh, kwh, p) in rows.items()}
    partial = price_cost.day_item(day, partial_rows, heat_kwh=72,
                                  usual={target:1}, fixed=False)
    assert partial["reason"] == "partial" and partial["eur_per_kwh_heat"] is None
    assert partial["heat_kwh"] is None and partial["saved"] is None


@pytest.mark.parametrize("positive", [.10,.20,.30])
def test_variable_signed_prices_are_compared(positive):
    rows = {i*H:(i, 1.0 if i<12 else 0.0, -.2 if i<12 else positive) for i in range(24)}
    it = price_cost.day_item("2026-12-10", rows, heat_kwh=72, usual={i:1/24 for i in range(24)}, fixed=False)
    assert it["cost"] == -2.4
    assert it["normal_cost"] == pytest.approx(6*(positive-.2))
    assert it["saved"] == pytest.approx(6*(positive+.2))


@pytest.mark.parametrize(("pattern","cost"), [("first",1.20),("last",6.00),("flat",3.00)])
async def test_real_daily_and_cumulative_ledgers_recover_without_double_count(
    hass, monkeypatch, tmp_path, pattern, cost,
):
    day="2026-12-10"
    start=dt.datetime.fromisoformat(day).replace(tzinfo=dt.UTC).timestamp()
    db=CycleDB(tmp_path / "aligned.db")
    await db.async_open()
    try:
        await db.async_initialize()
        hass.config.currency = "EUR"
        ent = _registered_price(hass)
        c=SimpleNamespace(db=db, energy_setup={"lines":{"import_price":{"entity":ent.entity_id}}}, options={})
        monkeypatch.setattr(es,"meters",lambda *_: {"heat_pump":"sensor.hp","solar":[],"export":[]})
        empty={}
        full={"sensor.hp":{start+i*H:float((i<12)==(pattern=="first")) for i in range(24)}}
        by_day={day:{"all":{"data":{"el_kwh":12,"th_kwh":36}}}}
        point=[(start,.25)] if pattern=="flat" else [(start,.10),(start+12*H,.50)]
        events = [_event(start+i*H, .25 if pattern=="flat" else .10 if i<12 else .50) for i in range(24)]
        _audited_history(hass, monkeypatch, events)
        hourly=AsyncMock(side_effect=[empty,full])
        monkeypatch.setattr(es,"_hourly",hourly)
        monkeypatch.setattr(control_ledger,"_points",AsyncMock(return_value=point))
        for attempt in range(3):
            daily=await tracker.async_update(hass,c,final=[day],by_day=by_day,tz=dt.UTC)
            total=await es.async_update(hass,c,final=[day],by_day=by_day,tz=dt.UTC,blocks={})
            if attempt==0:
                assert daily["yesterday"]["reason"]=="no_data"
                assert total["days_heat_cost"]==0
            else:
                assert daily["yesterday"]["cost"]==pytest.approx(cost)
                assert daily["yesterday"]["currency"] == "EUR"
                assert total["heat_cost"]==pytest.approx(cost)
                assert total["days_heat_cost"]==1
        assert hourly.await_count==2
    finally:
        await db.async_close()


async def test_hourly_requests_kwh_and_rejects_nonenergy_metadata(hass, monkeypatch):
    from homeassistant.components.recorder import statistics as stats
    from homeassistant.helpers import recorder as rec

    from homeassistant.util.unit_conversion import EnergyConverter

    hass.config.components.add("recorder")
    class Executor:
        async def async_add_executor_job(self, fn, *args):
            return fn(*args)
    monkeypatch.setattr(rec,"get_instance",lambda _:Executor())
    meta = {"wh": ("energy", "Wh"), "kwh": ("energy", "kWh"), "bad": ("power", "kW"),
            "unknown": (None, None), "mean": ("energy", "kWh"), "invalid": ("energy", "W")}

    def metadata(_hass, *, statistic_ids):
        # HA rejects a statistic_type or statistic_source alongside explicit IDs.
        assert statistic_ids == set(meta)
        return {k: (1, {"has_sum": k != "mean", "unit_class": cl, "unit_of_measurement": unit})
                for k, (cl, unit) in meta.items()}

    monkeypatch.setattr(stats, "get_metadata", metadata)

    def hourly(_hass,_lo,_hi,ids,_period,units,_types):
        assert ids=={"wh","kwh"} and units=={"energy":"kWh"}
        return {k:[{"start":0,"change":EnergyConverter.convert(value,meta[k][1],units["energy"])},
                   {"start":H,"change":0.0}] for k,value in {"wh":2000.0,"kwh":2.0}.items()}
    monkeypatch.setattr(stats,"statistics_during_period",hourly)
    stamp=dt.datetime(2026,12,10,tzinfo=dt.UTC)
    assert await es._hourly(hass,list(meta),stamp,stamp)=={"wh":{0:2.0,H:0.0},"kwh":{0:2.0,H:0.0}}
    monkeypatch.setattr(stats,"get_metadata",lambda *_a,**_k: {})
    assert await es._hourly(hass,list(meta),stamp,stamp)=={}

    def offline(*_a, **_kw):
        raise RuntimeError("synthetic recorder unavailable")
    monkeypatch.setattr(stats, "get_metadata", offline)
    assert await es._hourly(hass, list(meta), stamp, stamp) == {}


async def test_daily_tariff_keeps_partial_cost_during_a_worse_recorder_read(hass, monkeypatch, tmp_path):
    day = "2026-12-10"
    start = dt.datetime.fromisoformat(day).replace(tzinfo=dt.UTC).timestamp()
    db = CycleDB(tmp_path / "partial.db")
    await db.async_open()
    try:
        await db.async_initialize()
        hass.config.currency = "EUR"
        selected = {"source_type":"ha_energy_fixed", "statistic_id":"sensor.grid_import", "number":.25}
        record = fixed_tariff.confirmation(selected, "EUR", start-H)
        c = SimpleNamespace(db=db, energy_setup={"lines":{"import_price":{"number":.25,
            "price_evidence": fixed_tariff.evidence(selected, record, "EUR")}}}, options={})
        monkeypatch.setattr(es, "meters", lambda *_: {"heat_pump":"sensor.hp","solar":[],"export":[]})
        partial = {"sensor.hp": {start+i*H: 1.0 for i in range(20)}}
        complete = {"sensor.hp": {start+i*H: 1.0 for i in range(24)}}
        read = AsyncMock(side_effect=[partial, {}, complete])
        monkeypatch.setattr(es, "_hourly", read)
        async def refresh():
            return (await tracker.async_update(hass, c, final=[day], by_day={}, tz=dt.UTC))["yesterday"]
        first = await refresh()
        assert first["reason"] == "partial" and first["cost"] == 5 and first["currency"] == "EUR"
        assert await refresh() == first  # transient outage must not erase measured cost
        recovered = await refresh()
        assert recovered["reason"] == "flat_price" and recovered["cost"] == 6
        assert await refresh() == recovered  # complete dates are never read again
        assert read.await_count == 3
    finally:
        await db.async_close()
