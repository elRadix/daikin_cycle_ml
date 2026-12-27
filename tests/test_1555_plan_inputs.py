"""#1555: the plan with a contract price list, an open run, the tank setpoint and the
learned solar bias. The values are those of a real install of 2026-12-23: a
flat Belgian contract, one reheat at 11:00, a tank at 18 °C, setpoint 54 °C."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace as NS
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import plan_tariff_evidence as pe
from custom_components.daikin_cycle_ml import pv_forecast_cache as pfc
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from custom_components.daikin_cycle_ml.engine import rolling_heat as rh
from custom_components.daikin_cycle_ml.engine import solar_plan as sp
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from tests.test_639_savings import _with_history
from tests.test_652_day_plan import TZ, _inp
from tests.test_652_plan_builder import NOON, _wire

H = 3600.0
RATE = 0.254688
MIDNIGHT = dt.datetime(2026, 12, 23, tzinfo=TZ).timestamp()
NOW = MIDNIGHT + 2 * H


def _rows(day: float, rates: list[float]) -> list[dict[str, Any]]:
    """The provider's own row: a start, no end, and ``all_in`` as the price."""
    return [{"start": dt.datetime.fromtimestamp(day + i * H, TZ).isoformat(), "energy": 0.1357,
             "network": 0.058716, "taxes": 0.060272, "all_in": v} for i, v in enumerate(rates)]


def _contract(hass: HomeAssistant, today: list[float], tomorrow: list[float], midnight: float = MIDNIGHT) -> str:
    hass.config.currency = "EUR"
    entry = next(iter(hass.config_entries.async_entries("be_electricity_prices")), None)
    if entry is None:
        entry = MockConfigEntry(domain="be_electricity_prices", entry_id="test_be_contract")
        entry.add_to_hass(hass)
    eid = er.async_get(hass).async_get_or_create(
        "sensor", "be_electricity_prices", f"{entry.entry_id}_current_price",
        config_entry=entry, translation_key="current_price").entity_id
    hass.states.async_set(eid, str(today[0]), {
        "unit_of_measurement": "EUR/kWh", "snapshot_stale": False, "cheapest_4h_today": [], "today": _rows(midnight, today),
        "tomorrow": _rows(midnight + 24 * H, tomorrow)})
    return eid


def _coordinator(eid: str) -> Any:
    return NS(energy_setup={"lines": {"import_price": {"entity": eid}}}, options={})


async def test_generic_published_prices_keep_provider_bounds(hass: HomeAssistant) -> None:
    eid = er.async_get(hass).async_get_or_create("sensor", "nordpool", "generic_contract").entity_id
    hass.states.async_set(eid, "0.2", {
        "unit_of_measurement": "EUR/kWh",
        "raw_today": [
            {"start": dt.datetime.fromtimestamp(MIDNIGHT, TZ).isoformat(),
             "end": dt.datetime.fromtimestamp(MIDNIGHT + H, TZ).isoformat(), "value": 0.2},
            {"start": dt.datetime.fromtimestamp(MIDNIGHT + H, TZ).isoformat(),
             "end": dt.datetime.fromtimestamp(MIDNIGHT + 2 * H, TZ).isoformat(), "value": 0.3},
        ],
    })
    assert pb.published_prices(hass, _coordinator(eid)) == [
        (MIDNIGHT, 0.2), (MIDNIGHT + H, 0.3), (MIDNIGHT + 2 * H, None)
    ]


async def test_contract_list_is_read_and_ends_with_its_last_row(hass: HomeAssistant, monkeypatch) -> None:
    monkeypatch.setattr(pb.time, "time", lambda: NOW)
    eid = _contract(hass, [RATE] * 24, [RATE] * 24)
    c = _coordinator(eid)
    listed = pb.published_prices(hass, c)
    assert len(listed) == 49 and {v for _, v in listed[:-1]} == {RATE}
    assert listed[-1] == (MIDNIGHT + 48 * H, None)                    # nothing is known after tomorrow
    pr, kind = await pb.prices(hass, c, MIDNIGHT)
    assert kind == "entity"                                          # one flat price is no price signal
    hours = [NOW + i * H for i in range(24)]
    view = {"price": dp.price_row(hours, listed, complete=True)}
    assert [r["v"] for r in view["price"]] == [0.2547] * 24
    quote = pe.snapshot(hass, eid)
    assert quote is not None
    proof = pe.evidence(quote, {"kind": "entity", "entity": eid}, "EUR", pr, view, NOW)
    assert proof["verified_price_ts"] == hours and proof["cost_status"] == "confirmed"

    _contract(hass, [RATE] * 12 + [0.31] * 12, [])                    # a changing contract is a signal
    assert (await pb.prices(hass, c, MIDNIGHT))[1] == "dynamic"


async def test_no_list_no_future_price(hass: HomeAssistant) -> None:
    assert pb.published_prices(hass, NS(energy_setup={}, options={})) == []
    c = _coordinator("sensor.unknown_price")
    assert pb.published_prices(hass, c) == []
    eid = er.async_get(hass).async_get_or_create("sensor", "mqtt", "tariff").entity_id
    hass.states.async_set(eid, "0.25", {"unit_of_measurement": "EUR/kWh"})
    assert pb.published_prices(hass, _coordinator(eid)) == []


def test_ends_are_only_taken_from_an_even_list() -> None:
    rows = _rows(MIDNIGHT, [RATE] * 4)
    assert all("end" in r for r in pe._bounded("be_electricity_prices", rows, "start"))
    for bad in (rows[:1], [rows[0], rows[2], rows[3]], [rows[0], {"all_in": 1.0}], [rows[0], "x"]):
        assert pe._bounded("be_electricity_prices", bad, "start") == bad
    assert pe._bounded("nordpool", rows, "start") == rows


def _live(**over: Any) -> dict[str, Any]:
    dhw = {"reheats": [MIDNIGHT + 11 * H], "cop_at": lambda t: 3.6, "heat_kwh": 11.1, "loss_kw": 0.05,
           "tank_c": 18.0, "loss_k_per_h": 0.25, "top_c": 54.0}
    return _inp(prices=[(NOW, RATE)], price_kind="entity", solar_wh={}, house={}, dhw=dhw, **over)


def test_reheat_stays_in_the_24_hours_without_a_future_price() -> None:
    plan = rh.build(dt.date(2026, 12, 23), TZ, NOW, _live(), {}, {}, [])
    assert all(r["v"] is None for r in plan["price"])
    water = [a for a in plan["actions"] if a["kind"] == "dhw_reheat"]
    assert [(a["start"], a["moved"], a["saving_cost"]) for a in water] == [(MIDNIGHT + 11 * H, False, None)]
    assert plan["next"] == water[0] and plan["estimates"]["dhw_kwh"] == 11.1
    assert plan["estimates"]["dhw_el_kwh"] == 3.08                    # 11.1 kWh of heat at a COP of 3.6
    assert max(p["v"] for p in plan["tank_plan"]) == 54.0

    listed = [(MIDNIGHT, RATE), (MIDNIGHT + 48 * H, None)]
    plan = rh.build(dt.date(2026, 12, 23), TZ, NOW, _live(published=listed), {}, {}, [])
    assert [r["v"] for r in plan["price"]] == [0.2547] * 24
    assert plan["next"]["saving_cost"] == 0.0


def test_tank_target_and_measured_heat() -> None:
    schedule = {"source": "schedule", "reheats": [{"weekday": "daily", "time_s": 11 * 3600}],
                "next_day": [{"time": "11:00", "cop": 3.6}], "heat_kwh": 11.1}
    use = {"litres": 230.0, "tank_c": 18.0, "standing_loss_k_per_h": 0.25, "hp_max_tank_c": 59.9}
    c = NS(dhw_schedule=schedule, dhw_usage=use, dhw_tank=NS(setpoint=lambda: (54.0, "espaltherma")))
    out = pb.dhw_inputs(c, MIDNIGHT)
    assert out["heat_kwh"] == 11.1 and out["top_c"] == 54.0
    c.dhw_tank = NS(setpoint=lambda: (None, None))
    assert pb.dhw_inputs(c, MIDNIGHT)["top_c"] == 59.9


async def test_the_open_run_and_the_learned_solar_in_home_assistant(
        hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    hours = await _wire(hass, c, NOON, monkeypatch)
    conn = c.db._require()
    await conn.execute("DELETE FROM cycles WHERE end_ts IS NULL")
    await conn.commit()
    monkeypatch.setattr(c.detector, "snapshot", lambda: {"start_ts": hours[0] - 3 * H, "mode": "heating"})
    # 14:00 of the live learning: forecast 23.69 kWh, measured 5.10 kWh
    slot = {"n": 8, "f": 23.69, "a": 5.10, "e_raw": 18.59, "e_cor": 18.2}
    c._solar_learning = {**sp.new_state(), "slots": {"13": slot}}
    res = await pb.async_refresh(hass, c, now=NOON)
    assert {"start": hours[0] - 3 * H, "end": NOON, "mode": "heating", "defrost": False, "buh": False} in res["runs"]
    assert res["solar"][13]["kw"] == 0.9                              # 3.0 at the lowest factor, 0.3
    c._solar_learning = {**sp.new_state(), "slots": {"13": {**slot, "e_cor": 19.0}}}
    assert (await pb.async_refresh(hass, c, now=NOON))["solar"][13]["kw"] == 3.0   # no better: not used


def test_electricity_is_what_the_cost_is_made_of() -> None:
    house = {**_inp()["house"], "cop_at": lambda t: 6.08}
    plan = dp.build(day=dt.date(2026, 12, 23), tz=TZ, now=NOW, inp=_inp(
        prices=[(MIDNIGHT, RATE)], price_kind="fixed", solar_wh={}, export_price=None, house=house,
        dhw={"reheats": [MIDNIGHT + 11 * H], "cop_at": lambda t: 3.6, "heat_kwh": 11.1}))
    e = plan["estimates"]
    assert e["heating_el_kwh"] == pytest.approx(e["heat_kwh"] / 6.08, abs=0.02)
    assert e["heating_cost"] == pytest.approx(e["heating_el_kwh"] * RATE, abs=0.01)
    assert e["dhw_el_kwh"] == 3.08 and e["dhw_kwh"] == 11.1


async def test_open_run_is_not_doubled(hass: HomeAssistant) -> None:
    c = await _with_history(hass)
    conn = c.db._require()
    await conn.execute("INSERT INTO cycles (start_ts, end_ts, mode) VALUES (?, NULL, 'heating')", (NOW - 600,))
    await conn.commit()
    runs = await pb._runs(conn, MIDNIGHT, MIDNIGHT + 24 * H, NOW, {"start_ts": NOW - 600, "mode": "heating"})
    assert [r["start"] for r in runs] == [NOW - 600]


async def test_solar_on_a_half_hour_grid_is_left_alone() -> None:
    snap = pfc.Snapshot({1800.0: 1000.0}, None)
    assert await pb._learned_solar(NS(), snap, [1800.0], dt_util.UTC) is snap


def test_the_plan_uses_the_best_hot_water_time() -> None:
    """#1581"""
    rows = [{"ts": 1.0, "cost": 0.5, "kwh": 2.0}, {"ts": 2.0, "cost": 0.3, "kwh": 1.9}]
    found = {"usual_ts": 1.0, "best_ts": 2.0, "starts": rows}
    assert pb._best_time({"move_plan": {"compare": found}}) == {1.0: {"start": 2.0, "saving_cost": 0.2, "saving_kwh": 0.1}}
    rows[0]["cost"] = None
    assert pb._best_time({"move_plan": {"compare": found}})[1.0]["saving_cost"] is None
    assert pb._best_time({"move_plan": {"compare": None}}) == pb._best_time({}) == {}
