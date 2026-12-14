"""Hybrid cost must not revive discarded performance or freeze a delayed run."""
import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import boiler_meter as bm
from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import hybrid_cost_tracker as ht
from tests.test_508_period_reports_coordinator import _mk_db


@pytest.mark.parametrize(("data", "checks", "expected"), [
    ({"cop": None, "el_kwh": 2, "th_kwh": 16}, ["cop_out_of_range"], None),
    ({"cop": None, "el_kwh": 2, "th_kwh": 16}, [], None),
    ({"cop": 3.5, "el_kwh": 2, "th_kwh": 8}, [], 3.5),
    ({"el_kwh": 2, "th_kwh": 8}, [], 4.0),
    ({"cop": 4.0}, ["power_mismatch"], None),
])
def test_day_cop_stays_with_valid_report_provenance(data, checks, expected):
    by_day = {"2026-10-25": {"all": {"data": data, "checks": checks}}}
    assert ht._day_cop(by_day, "2026-10-25") == expected


async def test_late_boiler_closure_revises_exactly_one_cached_day(tmp_path, hass, monkeypatch):
    db = await _mk_db(tmp_path)
    try:
        rejected, other, affected = "2026-10-25", "2026-10-26", "2026-10-27"
        final = [rejected, other, affected]
        stamps = {d: dt.datetime.fromisoformat(d).replace(tzinfo=dt.UTC).timestamp() for d in final}
        c = SimpleNamespace(db=db, data=SimpleNamespace(is_hybrid=True),
            energy_setup={"lines":{"import_price":{"number":.30}}}, options={"gas_price_kwh":.10})
        c.boiler_meter = bm.BoilerMeter(hass, c, "test")
        start = stamps[affected] + 23 * 3600
        c.boiler_meter.state["open"] = {"start_ts": start, "stop_ts": start + 3500}
        await db.async_set_model_state(ht.STATE_KEY, {"since": rejected, "days": {}})
        hp = AsyncMock(return_value={"meter": {t + 3600: 1.0 for t in stamps.values()}})
        monkeypatch.setattr(es, "meters", lambda *_: {"heat_pump":"meter"})
        monkeypatch.setattr(es, "_hourly", hp)
        by_day = {d: {"all": {"data":{"cop": 4.0, "el_kwh": 2, "th_kwh": 8}, "checks":[]}}
                  for d in final}
        by_day[rejected] = {"all": {"data":{"cop": None, "el_kwh": 2, "th_kwh": 16},
                                    "checks":["cop_out_of_range"]}}

        async def update():
            return await ht.async_update(hass, c, final=final, by_day=by_day, tz=dt.UTC)

        first = await update()
        assert first["yesterday"]["boiler"]["n"] == 0
        assert first["days"][0]["reason"] == "no_data"
        c.boiler_meter.state["open"] = None
        c.boiler_meter.state["runs"] = [
            {"start_ts":start, "end_ts": start + 3900, "heat_kwh":5, "gas":6, "unit":"kWh"},
        ]
        second = await update()
        assert second["days"][:2] == first["days"][:2]
        assert second["yesterday"]["boiler"]["n"] == 1
        assert second["yesterday"]["boiler"]["heat_kwh"] == 5
        assert second["yesterday"]["heat_pump"]["heat_kwh"] == 4
        assert second["periods"]["month"]["heat_kwh"] == 13
        assert (await update()) == second
        assert hp.await_count == 2
        # The rolling boiler history can prune runs; this isn't new evidence.
        c.boiler_meter.state["runs"] = []
        assert (await update()) == second
    finally:
        await db.async_close()
