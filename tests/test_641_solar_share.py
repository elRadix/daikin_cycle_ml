"""#641 PR 2: the energy balance and the heat pump's green share.

Engine: the hour balance with a battery store, proportional against heat
pump first, day blocks and period aggregates. In Home Assistant: prod-1's
days (tests/fixtures/db via test_639) get a ``solar`` block from the
recorder's hourly statistics on the savings refresh, the periods carry it,
and the ``solar`` sensor shows today and the periods.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml import solar_tracker as so
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.engine import solar_share as ss
from custom_components.daikin_cycle_ml.storage import reports as rp
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from tests.test_639_savings import _now, _with_history

H = 3600.0


def _hour(mode: str = "proportional", has_import: bool = True, store: dict[str, float] | None = None,
          **row: float) -> tuple[dict[str, float], dict[str, float]]:
    st_ = store if store is not None else ss.store_empty()
    return ss.hour(row, st_, mode, has_import), st_


def test_noon_hour_proportional_and_heat_pump_first() -> None:
    # 4 kWh solar, 1 exported, the heat pump 1 kWh, the house 3 kWh in all (no import)
    r, _ = _hour(hp=1.0, solar=4.0, export=1.0)
    assert r["house"] == 3.0 and r["hp_green"] == 1.0 and r["hp_direct"] == 1.0
    # an evening hour: 0.5 kWh solar, 2 kWh import; house 2.5, green fraction 0.2
    r, _ = _hour(hp=1.0, solar=0.5, **{"import": 2.0})
    assert r["house"] == 2.5 and r["hp_green"] == pytest.approx(0.2)
    first, _ = _hour("hp_first", hp=1.0, solar=0.5, **{"import": 2.0})
    assert first["hp_green"] == 0.5                                    # first claim: an upper bound
    no_meter, _ = _hour("proportional", has_import=False, hp=1.0, solar=0.5)
    assert no_meter["hp_green"] == 0.5                                 # no import meter: heat pump first
    empty, _ = _hour(hp=0.0)
    assert empty["hp_green"] == 0.0 and empty["hp_direct"] == 0.0


def test_battery_store_keeps_its_green_part() -> None:
    store = ss.store_empty()
    # noon: 5 kWh solar, 3 charge the battery, nothing exported
    _hour(store=store, solar=5.0, b_in=3.0, hp=0.5)
    assert store == {"kwh": 3.0, "green_kwh": 3.0}
    # night: 1 kWh from the grid into the battery (cheap tariff) -> 3/4 green
    _hour(store=store, b_in=1.0, **{"import": 1.0})
    assert store == {"kwh": 4.0, "green_kwh": 3.0}
    # evening: the battery gives 2 kWh, the heat pump uses 1 of the 2 the house uses
    r, _ = _hour(store=store, hp=1.0, b_out=2.0)
    assert r["hp_green"] == pytest.approx(0.75) and r["hp_battery"] == pytest.approx(0.75) and r["hp_direct"] == 0.0
    assert store["kwh"] == pytest.approx(2.0) and store["green_kwh"] == pytest.approx(1.5)
    # more out than in the store (a meter that started late): only the store counts
    r, _ = _hour(store=ss.store_empty(), hp=1.0, b_out=1.0, **{"import": 0.5})
    assert r["hp_green"] == 0.0


def test_day_block_and_aggregate() -> None:
    hours = [0.0 + i * H for i in range(24)]
    series = {"hp": {h: 0.5 for h in hours}, "solar": {h: 2.0 for h in hours[10:16]},
              "import": {h: 0.5 for h in hours}, "export": {h: 1.0 for h in hours[10:16]}}
    rows, store = ss.allocate(hours, series)
    assert store == ss.store_empty() and len(rows) == 24
    b = ss.day_block(rows, mode="proportional", has_import=True, import_price=0.30, export_price=0.05)
    # 6 sunny hours: house 0.5 + 2 - 1 = 1.5, own solar 1.0 -> the heat pump 0.5 x 2/3 each hour
    assert b["green_kwh"] == pytest.approx(2.0) and b["hp_kwh"] == 12.0 and b["green_pct"] == pytest.approx(16.7)
    assert b["value"] == pytest.approx(2.0 * 0.30 - 2.0 * 0.05) and b["battery_kwh"] == 0.0
    assert b["import_kwh"] == 12.0 and b["house_kwh"] == pytest.approx(18.0) and b["method"] == "proportional"
    none = ss.day_block(rows[:1], mode="proportional", has_import=False)
    assert none["green_pct"] is None or none["hp_kwh"] >= ss.MIN_HP_KWH
    assert none["value"] is None and none["import_kwh"] is None and none["method"] == "hp_first"
    tiny = ss.day_block([{"hp": 0.05, "hp_green": 0.05, "hp_direct": 0.05}], mode="hp_first", has_import=True)
    assert tiny["green_pct"] is None
    agg = ss.aggregate([{**b, "day": "2026-12-01"}, {**b, "day": "2026-12-02", "green_kwh": 3.0, "value": None},
                        {"v": 0}, "x"])
    assert agg["days"] == 2 and agg["green_kwh"] == 5.0 and agg["best_day"] == "2026-12-02"
    assert agg["green_pct"] == pytest.approx(20.8) and agg["value"] == pytest.approx(0.5)
    assert ss.aggregate([]) is None
    dark = ss.aggregate([{**b, "day": "d", "green_kwh": 0.0, "hp_kwh": 0.0}])
    assert dark["best_day"] is None and dark["green_pct"] is None
    # the period rows carry it (#508 aggregate)
    period = pr.aggregate([{"day": "2026-12-01", "data": {"el_kwh": 12.0, "solar": b}, "checks": []},
                           {"day": "2026-12-02", "data": {"el_kwh": 10.0}, "checks": []}], n_days_in_period=2)
    assert period["solar"]["coverage_complete"] is False and period["solar"]["green_kwh"] == b["green_kwh"]   # #1869
    assert period["solar"]["days"] == 1 and period["solar"]["missing_days"] == 1
    assert ss.aggregate([ss.unknown()]) == {**ss.unknown(), "days": 0, "missing_days": 1}
    assert pr.aggregate([], n_days_in_period=1)["solar"] is None


def _fake(calls: list[list[str]]) -> Any:
    async def hourly(hass: HomeAssistant, ids: list[str], start: dt.datetime,
                     end: dt.datetime) -> dict[str, dict[float, float]]:
        calls.append(list(ids))
        hours = [start.timestamp() + i * H for i in range(int((end.timestamp() - start.timestamp()) // H))]
        sunny = {h for h in hours if 10 <= dt.datetime.fromtimestamp(h).hour < 16}
        return {ids[0]: {h: 0.5 for h in hours}, "sensor.pv": {h: 2.0 if h in sunny else 0.0 for h in hours},
                "sensor.imp": {h: 0.5 for h in hours},
                "sensor.exp": {h: 0.5 if h in sunny else 0.0 for h in hours},
                "sensor.bat_in": {h: 0.5 if h in sunny else 0.0 for h in hours},
                "sensor.bat_out": dict.fromkeys(hours, 0.0)}
    return hourly


async def test_blocks_periods_and_sensor_in_home_assistant(hass: HomeAssistant,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    c.energy_setup = {"lines": {"import_price": {"status": "found", "number": 0.30},
                                "export_price": {"status": "found", "number": 0.05},
                                "solar": {"status": "found", "entities": ["sensor.pv"]},
                                "grid": {"status": "found", "imports": ["sensor.imp"], "exports": ["sensor.exp"]},
                                "battery": {"status": "found", "ins": ["sensor.bat_in"], "outs": ["sensor.bat_out"]}}}
    calls: list[list[str]] = []
    monkeypatch.setattr(es, "_hourly", _fake(calls))
    await st.async_refresh(hass, c, now=_now())
    m = so.meters(hass, c)
    assert m["import"] == ["sensor.imp"] and m["b_in"] == ["sensor.bat_in"] and m["b_out"] == ["sensor.bat_out"]
    assert calls[0] == [*m["hp"], "sensor.pv", "sensor.imp", "sensor.exp", "sensor.bat_in", "sensor.bat_out"]
    conn = c.db._require()
    rows = {r["day"]: r["data"] for r in await rp.fetch_days(conn, "2026-01-01", "2026-12-31", pr.ALL)}
    blocks = {d: r["solar"] for d, r in rows.items() if "solar" in r}
    assert len(blocks) >= 60
    b = blocks["2026-11-20"]
    # sunny hours: 2 solar - 0.5 export - 0.5 battery = 1.0 direct; house 0.5 + 2 - 0.5 - 0.5 = 1.5
    assert b["mode"] == "proportional" and b["method"] == "proportional" and b["hours"] == 24
    assert b["direct_kwh"] == pytest.approx(6 * 0.5 * 1.0 / 1.5, abs=0.01)
    assert b["battery_kwh"] == 0.0 and b["value"] is not None
    month = [p for p in await rp.fetch_periods(conn, "month", ["2026-11"]) if p["mode"] == pr.ALL][0]
    assert month["data"]["solar"]["days"] == sum(1 for d in blocks if d.startswith("2026-11"))
    # the sensor: today so far and the periods
    res = await so.async_refresh(hass, c, now=_now())
    assert res["reason"] is None and res["state"] == res["month"]["green_pct"]
    assert res["today"]["hours"] >= 1 and set(so.PERIODS) <= set(res) and len(res["days"]) <= so.RECENT_DAYS
    specs = {d["key"]: d for d in sensor.SENSOR_DEFS}
    assert specs["solar"]["value_fn"](None, c) == res["state"] and "state" not in specs["solar"]["attr_fn"](None, c)
    assert "days" in sensor.DaikinCycleMLLargeSensor._unrecorded_attributes and "solar" in sensor.LARGE_ATTR_SENSORS
    diag = await so.diagnostics(c)
    assert "days" not in diag and diag["n_days"] == len(res["days"])
    # heat pump first: every block is made again with the new mode
    c.options = {**c.options, so.CONF_SOLAR_SHARE: "hp_first"}
    await st.async_refresh(hass, c, now=_now())
    rows = {r["day"]: r["data"] for r in await rp.fetch_days(conn, "2026-01-01", "2026-12-31", pr.ALL)}
    hp_first = rows["2026-11-20"]["solar"]
    assert hp_first["mode"] == "hp_first" and hp_first["green_kwh"] >= b["green_kwh"]
    n = len(calls)
    await st.async_refresh(hass, c, now=_now())                       # nothing left to do
    assert len(calls) == n


async def test_reasons_and_setup(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    c.energy_setup = {"lines": {}}
    res = await so.async_refresh(hass, c, now=_now())
    assert res["reason"] == "no_solar" and res["state"] is None and "today" not in res
    assert await so.blocks_for(hass, c, ["2026-11-20"], so.dt_util.get_default_time_zone()) == {"2026-11-20": None}
    assert await so.day_blocks(hass, c, final=[], by_day={}, tz=so.dt_util.get_default_time_zone()) == {}
    c.energy_setup = {"lines": {"solar": {"entities": ["sensor.pv"]}}}
    monkeypatch.setattr(es.er, "async_get", lambda hass: type("R", (), {"async_get_entity_id": lambda *a: None})())
    assert so.reason(so.meters(hass, c)) == "no_heat_pump_meter"
    monkeypatch.undo()
    assert so.mode_of(type("C", (), {"options": {so.CONF_SOLAR_SHARE: "bogus"}})()) == "proportional"
    # a solar meter but no statistics yet: no block, the sensor waits for days
    calls: list[list[str]] = []

    async def nothing(hass: HomeAssistant, ids: list[str], start: Any, end: Any) -> dict[str, Any]:
        calls.append(list(ids))
        return {}
    monkeypatch.setattr(es, "_hourly", nothing)
    c.energy_setup = {"lines": {"solar": {"entities": ["sensor.pv"]}}}
    res = await so.async_refresh(hass, c, now=_now())
    assert res["reason"] == "no_days" and res["today"] is None and calls
    stop = await so.async_setup_solar(hass, c)
    stop()
    c.solar = None
    assert await so.diagnostics(c) is None
    ent = er.async_get(hass).async_get_entity_id("sensor", "daikin_cycle_ml", f"daikin_cycle_ml_{c.entry.entry_id}_solar")
    assert ent is not None
