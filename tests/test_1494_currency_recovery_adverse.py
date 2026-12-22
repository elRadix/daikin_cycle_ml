"""End-to-end adverse denomination checks for historical and hybrid cost evidence."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock

from custom_components.daikin_cycle_ml import fixed_tariff, hybrid_cost_tracker as ht, price_cost_tracker as pct, energy_statistics as es, control_ledger as cl
from custom_components.daikin_cycle_ml.engine import price_cost as pc
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from homeassistant.helpers import entity_registry as er, recorder
from tests.test_1489_avoided_cost_retry import _audited_history, _event, _registered_price
from tests.test_574_blueprint_support import _setup
from tests.test_644_hybrid_cost import _hybrid

DAY = "2026-12-10"
START = dt.datetime.fromisoformat(DAY).replace(tzinfo=dt.UTC).timestamp()
H = 3600


async def test_live_hybrid_currency_unavailable_or_mismatched(hass, monkeypatch):
    hass.config.currency = "EUR"
    reg = er.async_get(hass)
    ent = reg.async_get_or_create("sensor", "test", "bad_quote")
    c0 = SimpleNamespace(hass=hass)
    assert ht._source_currency(hass, c0, None) is None
    assert ht._source_currency(hass, c0, {"kind":"entity","entity":123}) is None
    for value in ("unknown", "nan", "inf"):
        hass.states.async_set(ent.entity_id, value, {"unit_of_measurement":"EUR/kWh"})
        assert ht._source_currency(hass, c0, {"kind":"entity","entity":ent.entity_id}) is None

    entry = await _setup(hass)
    c = entry.runtime_data
    _hybrid(c)
    hass.states.async_set(ent.entity_id, ".25", {"unit_of_measurement":"EUR/kWh"})
    c.energy_setup = {"lines":{"import_price":{"entity":ent.entity_id}}}
    # Bare gas number is still the legacy numerical input, not currency proof.
    c.options = {**c.options, "gas_price_kwh": .10}
    c._expect_models = {"cop":{"8":{"cop":3.6},"10":{"cop":4.0}}}
    monkeypatch.setattr(type(c), "_outdoor_now", lambda self: 10.0)
    live = ht.live(hass,c)
    assert live is not None and live["currency"] is None
    assert live["cheaper"] == "heat_pump"
    c.hybrid_cost_now = live
    assert ht.published(c)["now"] is None


async def test_proven_hybrid_day_survives_unverified_reconciliation(hass, monkeypatch):
    hass.config.currency = "EUR"
    entry = await _setup(hass)
    c = entry.runtime_data
    _hybrid(c)
    gas = _registered_price(hass)
    hass.states.async_set(gas.entity_id, ".10", {"unit_of_measurement":"EUR/kWh"})
    hass.states.async_set("sensor.gas_meter", "0", {"unit_of_measurement":"kWh"})
    selected = {"source_type":"ha_energy_fixed","statistic_id":"sensor.grid","number":.25}
    confirmed = fixed_tariff.confirmation(selected, "EUR", START-H)
    c.energy_setup = {"lines":{
        "import_price":{"number":.25,"price_evidence":fixed_tariff.evidence(selected,confirmed,"EUR")},
        "gas":{"meter":"sensor.gas_meter","price":{"entity":gas.entity_id}},
    }}
    c.options = {**c.options, "gas_price_kwh":None}
    c.boiler_meter.state["runs"] = []
    await c.db.async_set_model_state(ht.STATE_KEY, {"v":1,"since":DAY,"days":{}})
    monkeypatch.setattr(es,"meters",lambda *_: {"heat_pump":"sensor.hp","solar":[],"export":[]})
    monkeypatch.setattr(es,"_hourly",AsyncMock(return_value={"sensor.hp":{START+i*H:1.0 for i in range(24)}}))
    monkeypatch.setattr(cl,"_points",AsyncMock(return_value=[(START-H,.1),(START+24*H,.1)]))
    _audited_history(hass,monkeypatch,[_event(START+i*H,.1) for i in range(24)])
    async def refresh():
        return await ht.async_update(hass,c,final=[DAY],
                                     by_day={DAY:{"all":{"data":{"th_kwh":96,"el_kwh":24}}}},tz=dt.UTC)
    first = await refresh()
    assert first["yesterday"]["currency"] == "EUR"
    assert first["published_periods"]["month"]["cost"] == 6.0
    before = await c.db.async_get_model_state(ht.STATE_KEY)
    # A newly closed boiler run requests recomputation; changing the gas quote
    # to another currency must not overwrite previously proved EUR day values.
    c.boiler_meter.state["runs"] = [{"start_ts":START+2*H,"end_ts":START+3*H,
        "heat_kwh":5.0,"gas":.5,"unit":"m³","t_out":2.0}]
    hass.states.async_set(gas.entity_id, ".10", {"unit_of_measurement":"GBP/kWh"})
    later = await refresh()
    assert later["yesterday"] == first["yesterday"]
    assert await c.db.async_get_model_state(ht.STATE_KEY) == before


async def test_verified_tariff_rejects_wrong_recorded_unit_and_read_failure(hass, monkeypatch):
    hass.config.currency = "EUR"
    ent = _registered_price(hass)
    src = {"kind":"entity","entity":ent.entity_id}
    events = [_event(START+i*H,.25) for i in range(24)]
    events[8] = _event(START+8*H,.25,"GBP/kWh")
    _audited_history(hass,monkeypatch,events)
    priced = {START+i*H:.25 for i in range(24)}
    assert await pct._verified_day_currencies(hass,src,[DAY],dt.UTC,priced) == {}
    class FailedRecorder:
        async def async_add_executor_job(self, _):
            raise RuntimeError("Recorder disconnected")
    monkeypatch.setattr(recorder,"get_instance", lambda _: FailedRecorder())
    assert await pct._verified_day_currencies(hass,src,[DAY],dt.UTC,priced) == {}


async def test_untyped_partial_tariff_preserves_raw_history_on_worse_read(hass, monkeypatch, tmp_path):
    hass.config.currency = "EUR"
    db = CycleDB(tmp_path / "legacy-partial.db")
    await db.async_open()
    try:
        await db.async_initialize()
        old = pc.day_item(DAY,{START+i*H:(i,1.,.25) for i in range(20)},heat_kwh=None,usual=None,fixed=True,
                          expected_hours=24)
        assert old["reason"] == "partial" and old["cost"] == 5
        await db.async_set_model_state(pct.STATE_KEY,{"v":pc.COST_VERSION,"days":{DAY:old}})
        c = SimpleNamespace(db=db,energy_setup={"lines":{"import_price":{"number":.25}}},options={})
        monkeypatch.setattr(es,"meters",lambda *_:{"heat_pump":"sensor.hp"})
        monkeypatch.setattr(es,"_hourly",AsyncMock(return_value={"sensor.hp":{START+i*H:1. for i in range(19)}}))
        result = await pct.async_update(hass,c,final=[DAY],by_day={},tz=dt.UTC)
        assert result["yesterday"]["currency_status"] == "unverified" and "cost" not in result["yesterday"]
        assert (await db.async_get_model_state(pct.STATE_KEY))["days"][DAY] == old
    finally:
        await db.async_close()
