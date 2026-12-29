"""Planner provenance and energy accounting regressions, R901–1000."""
from datetime import UTC
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import plan_tariff_evidence as pte
from custom_components.daikin_cycle_ml import solar_tracker as st
from custom_components.daikin_cycle_ml.engine import price_cost as pc
from custom_components.daikin_cycle_ml.engine import solar_share as ss
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.helpers import entity_registry as er
from tests.test_959_solar_coverage import DAY, EXPORT, HOUR, HP, PV, START, _coordinator


def _full_bank():
    c = _coordinator(PV)
    lines = c.energy_setup["lines"]
    lines["grid"]["imports"] = ["sensor.import"]
    lines["battery"] = {"ins": ["sensor.b_in"], "outs": ["sensor.b_out"]}
    data = {eid: {START + h * HOUR: 0. for h in range(24)} for eid in
            (HP, PV, EXPORT, "sensor.import", "sensor.b_in", "sensor.b_out")}
    data[HP] = dict.fromkeys(data[HP], 1.)
    return c, data


@pytest.mark.parametrize("meter", [HP, PV, EXPORT, "sensor.import", "sensor.b_in", "sensor.b_out"])
async def test_negative_meter_reset_never_becomes_a_complete_solar_day(hass, monkeypatch, meter):
    coord, data = _full_bank()
    data[meter][START] = -3.
    monkeypatch.setattr(es, "_hourly", AsyncMock(return_value=data))
    monkeypatch.setattr(st, "_prices", AsyncMock(return_value=({DAY: None}, {DAY: None})))
    assert (await st.blocks_for(hass, coord, [DAY], UTC))[DAY] == ss.unknown()


async def test_unknown_battery_gap_cannot_carry_previous_green_charge_into_report(hass, monkeypatch):
    coord, data = _full_bank()
    previous = START - 2 * HOUR
    for series in data.values():
        series[previous] = 0.
    data[PV][previous] = data["sensor.b_in"][previous] = 5.
    data["sensor.b_out"][START] = 1.
    monkeypatch.setattr(es, "_hourly", AsyncMock(return_value=data))
    monkeypatch.setattr(st, "_prices", AsyncMock(return_value=({DAY: None}, {DAY: None})))
    block = (await st.blocks_for(hass, coord, [DAY], UTC))[DAY]
    assert block == ss.unknown()


@pytest.mark.parametrize("phase", ["meter", "prices", "currency"])
async def test_solar_day_does_not_publish_obsolete_source_scope(hass, monkeypatch, phase):
    coord, data = _full_bank()
    coord.energy_setup["lines"]["import_price"] = {"number": .25}

    async def hourly(*_):
        if phase == "meter":
            coord.energy_setup["lines"]["solar"]["entities"] = ["sensor.other_pv"]
        return data

    async def prices(*_):
        if phase == "prices":
            coord.energy_setup["lines"]["import_price"] = {"number": .5}
        return {DAY: .25}, {DAY: None}

    async def currency(*_):
        if phase == "currency":
            hass.config.currency = "GBP"
        return {DAY: "EUR"}

    hass.config.currency = "EUR"
    monkeypatch.setattr(es, "_hourly", hourly)
    monkeypatch.setattr(st, "_prices", prices)
    monkeypatch.setattr(st, "_currencies", currency)
    assert (await st.blocks_for(hass, coord, [DAY], UTC))[DAY] is None


def test_negative_heat_pump_counter_is_not_a_complete_cost_day():
    rows = {START + h * HOUR: (h, -3. if h == 0 else 1., .25) for h in range(24)}
    item = pc.day_item(DAY, rows, heat_kwh=72., usual=None, fixed=True)
    assert item["reason"] == "partial" and item["priced_hours"] == 23 and item["heat_kwh"] is None


def _price_pair(hass):
    reg = er.async_get(hass)
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    ids = {name: reg.async_get_or_create("sensor", "test", name, config_entry=entry).entity_id
           for name in ("import", "export")}
    c = SimpleNamespace(energy_setup={"lines": {f"{name}_price": {"entity": eid} for name, eid in ids.items()}})
    hass.config.currency = "EUR"
    return c, ids, entry


async def test_ledger_currency_proof_cannot_use_disabled_export_identity(hass):
    c, ids, _ = _price_pair(hass)
    er.async_get(hass).async_update_entity(ids["export"], disabled_by=er.RegistryEntryDisabler.USER)
    c.db = SimpleNamespace(async_get_model_state=AsyncMock(return_value={"days": {DAY: {"currency": "EUR"}}}))
    assert await st._ledger_currencies(hass, c, [DAY]) == {}


async def test_ledger_currency_proof_rechecks_pair_after_db_await(hass):
    c, ids, _ = _price_pair(hass)

    async def load(*_):
        c.energy_setup["lines"]["export_price"] = {"entity": "sensor.other"}
        return {"days": {DAY: {"currency": "EUR"}}}

    c.db = SimpleNamespace(async_get_model_state=load)
    assert await st._ledger_currencies(hass, c, [DAY]) == {}


async def test_previous_currency_proof_not_used_after_price_recalculation_changes_source(hass, monkeypatch):
    c, ids, _ = _price_pair(hass)
    monkeypatch.setattr(st, "_currencies", AsyncMock(return_value={DAY: "EUR"}))
    monkeypatch.setattr(st, "_ledger_currencies", AsyncMock(return_value={}))

    async def prices(*_):
        c.energy_setup["lines"]["import_price"] = {"entity": "sensor.other"}
        return {DAY: .25}, {DAY: .05}

    monkeypatch.setattr(st, "_prices", prices)
    old = {DAY: {"value": .20, "green_kwh": 1., "direct_kwh": 1.}}
    assert await st._prove_values(hass, c, old, UTC) == {}


async def test_config_entry_disabled_does_not_publish_tariff_from_retained_state(hass, monkeypatch):
    c, ids, entry = _price_pair(hass)
    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    hass.states.async_set(ids["import"], ".25", {"unit_of_measurement": "EUR/kWh"})
    hass.states.async_set(ids["export"], ".05", {"unit_of_measurement": "EUR/kWh"})
    monkeypatch.setattr(pb, "_points", AsyncMock(return_value=[]))
    assert pte.snapshot(hass, ids["import"]) is None
    assert await pb.prices(hass, c, START) == ([], None)
    assert pb.export_price(hass, c) is None


def test_solar_allocator_does_not_carry_battery_stock_across_a_gap():
    rows, _ = ss.allocate([0., 2 * HOUR], {"solar": {0.: 3.}, "b_in": {0.: 3.},
                                          "b_out": {2 * HOUR: 2.}, "hp": {2 * HOUR: 2.}})
    assert rows[-1]["hp_battery"] == 0.


async def test_fractional_autumn_dst_day_is_not_complete_cost_or_profile(hass, monkeypatch):
    from math import ceil
    from zoneinfo import ZoneInfo

    from custom_components.daikin_cycle_ml import fixed_tariff
    from custom_components.daikin_cycle_ml import price_cost_tracker as pct

    tz = ZoneInfo("Australia/Lord_Howe")
    day = "2026-04-05"
    hass.config.time_zone = str(tz)
    hass.config.currency = "EUR"
    lo = pct._start(day, tz)
    source = {"source_type": "ha_energy_fixed", "statistic_id": "sensor.grid", "number": .25}
    proof = fixed_tariff.confirmation(source, "EUR", lo - HOUR)
    c = SimpleNamespace(options={}, db=SimpleNamespace(async_get_model_state=AsyncMock(return_value=None),
                            async_set_model_state=AsyncMock()), energy_setup={"lines": {"import_price": {
        "number": .25, "price_evidence": fixed_tariff.evidence(source, proof, "EUR")}}})
    first = ceil(lo / HOUR) * HOUR
    hp = {first + i * HOUR: 1. for i in range(24)}
    monkeypatch.setattr(es, "meters", lambda *_: {"heat_pump": HP})
    monkeypatch.setattr(es, "_hourly", AsyncMock(return_value={HP: hp}))
    result = await pct.async_update(hass, c, final=[day], by_day={day: {"all": {"data": {"th_kwh": 72.}}}}, tz=tz)
    assert result["yesterday"]["reason"] == "partial"
    assert result["yesterday"]["heat_kwh"] is None
    assert pct._local_hours(hp, day, tz) == {}


def test_invalid_history_meter_reset_does_not_teach_a_usual_price_profile():
    from custom_components.daikin_cycle_ml import price_cost_tracker as pct
    hp = {START + h * HOUR: -1. if h == 3 else 1. for h in range(24)}
    assert pct._local_hours(hp, DAY, UTC) == {}


@pytest.mark.parametrize("meter", [HP, PV, EXPORT])
async def test_cumulative_green_does_not_book_negative_reset_as_zero(hass, monkeypatch, meter):
    m = {"heat_pump": HP, "solar": [PV], "export": [EXPORT]}
    data = {eid: {START - HOUR: 0., START: 1.} for eid in (HP, PV, EXPORT)}
    data[meter][START] = -1.
    monkeypatch.setattr(es, "_hourly", AsyncMock(return_value=data))
    assert await es.green_by_day(hass, m, [DAY], UTC) == {DAY: None}


def test_journal_regridding_cannot_hide_overlap_balanced_by_a_gap():
    from custom_components.daikin_cycle_ml.engine import battery_advice_journal as j

    row = {"pv_kwh": 1., "house_kwh": 1., "heat_kwh": 0., "water_kwh": 0., "ev_kwh": 0.}
    # 45 minutes + duplicated first 15 minutes = a fake complete hour.
    raw = [{**row, "start": START, "end": START + 900},
           {**row, "start": START, "end": START + 2700},
           {**row, "start": START + HOUR, "end": START + 2 * HOUR}]
    assert j.expected(raw) == []


@pytest.mark.parametrize("field", ["pv", "load"])
def test_negative_actual_cannot_score_a_battery_forecast(field):
    from custom_components.daikin_cycle_ml.engine import battery_advice_journal as j
    record = {"night": DAY, "source": "source", "end": START + HOUR, "status": "pending",
              "forecast": [{"ts": START, "pv": 1., "load": 1.}]}
    actual = {START: {"pv": 1., "load": 1.} | {field: -1.}}
    got = j.update([record], now=START + HOUR + j.MATURITY, night=DAY, source="source", status=None, observations=actual)
    assert got == [record]


@pytest.mark.parametrize("bad", ["duplicate", "gap", "negative", "off_grid"])
def test_battery_journal_restore_rejects_nonphysical_horizon(bad):
    from custom_components.daikin_cycle_ml.engine import battery_advice_journal as j
    rows = [{"ts": START, "pv": 1., "load": 1.}, {"ts": START + HOUR, "pv": 2., "load": 1.}]
    if bad == "duplicate":
        rows[1]["ts"] = START
    elif bad == "gap":
        rows[1]["ts"] = START + 2 * HOUR
    elif bad == "negative":
        rows[0]["pv"] = -1.
    else:
        rows[0]["ts"] = START + 900
    record = {"night": DAY, "source": "source", "end": START + 3 * HOUR, "status": "pending", "forecast": rows}
    assert j.restore({"records": [record]}) == []


async def test_battery_journal_does_not_save_old_forecast_after_source_change(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import battery_advice_inputs as ai
    from tests.test_battery_night_advice import NOW, _advice, _fixture

    c, rolling = _fixture(hass, monkeypatch)
    advice = _advice(hass, c, rolling)
    assert advice["status"] == "estimated"

    async def get(*_):
        c.energy_setup["lines"]["import_price"] = {"entity": "sensor.other_price"}
        return

    c.db = SimpleNamespace(async_get_model_state=get, async_set_model_state=AsyncMock())
    await ai.async_journal(hass, c, advice, NOW, UTC)
    c.db.async_set_model_state.assert_not_awaited()
    assert advice["forecast_receipt"] == {"status": "unavailable"}


async def test_real_solar_report_retries_reset_day_without_finalizing_false_zero(hass, monkeypatch):
    coord, data = _full_bank()
    data[PV][START] = -1.
    monkeypatch.setattr(es, "_hourly", AsyncMock(return_value=data))
    monkeypatch.setattr(st, "_prices", AsyncMock(return_value=({DAY: None}, {DAY: None})))
    by_day = {DAY: {"all": {"data": {}}}}
    pending = await st.day_blocks(hass, coord, final=[DAY], by_day=by_day, tz=UTC)
    assert pending[DAY]["coverage_complete"] is False
    assert "green_pct" not in pending[DAY]
    by_day[DAY]["all"]["data"]["solar"] = pending[DAY]
    data[PV][START] = 1.
    recovered = await st.day_blocks(hass, coord, final=[DAY], by_day=by_day, tz=UTC)
    assert recovered[DAY]["green_kwh"] == 1.
    assert recovered[DAY].get("coverage_complete", True)


async def test_green_at_midnight_requires_nonreset_carry_in_meter_bucket(hass, monkeypatch):
    m = {"heat_pump": HP, "solar": [PV], "export": []}
    data = {HP: {START-HOUR: -1., START: 1.}, PV: {START: 1.}}
    monkeypatch.setattr(es, "_hourly", AsyncMock(return_value=data))
    assert await es.green_by_day(hass, m, [DAY], UTC) == {DAY: None}
