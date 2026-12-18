"""#646 §9: running totals for long-term statistics and the Energy dashboard."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml.engine import energy_totals as et
from custom_components.daikin_cycle_ml.storage import reports as rp
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from tests.test_639_savings import _now, _with_history

H = 3600.0


def test_green_hours() -> None:
    hp = {0.0: 1.0, H: 2.0, 2 * H: 0.5, 3 * H: -0.1}
    solar = {0.0: 3.0, H: 1.5, 2 * H: 0.2}
    export = {0.0: 1.0, H: 1.0}
    # hour 0: min(1, 2) = 1; hour 1: min(2, 0.5) = 0.5; hour 2: 0.2; hour 3: no solar, negative meter
    assert et.green_hours(hp, solar, export) == pytest.approx(1.7)
    assert et.green_hours(hp, {}, export) is None


def test_day_item_and_fold() -> None:
    judged = {"reason": None, "saved_kwh": -1.5}
    a = et.day_item("2026-12-01", judged, 10.0, 0.3, 2.0)
    assert a == {"day": "2026-12-01", "savings_kwh": -1.5, "avoided_cost": pytest.approx(-0.45),
                 "heat_cost": pytest.approx(3.0), "green_kwh": 2.0}
    b = et.day_item("2026-12-02", {"reason": "out_of_range", "saved_kwh": 9.0}, 8.0, None, None)
    assert b["savings_kwh"] is None and b["heat_cost"] is None and b["avoided_cost"] is None
    c = et.day_item("2026-11-30", None, True, 0.3, None)                  # a bool is no number
    assert c["heat_cost"] is None
    acc = et.fold(None, [b, a])
    assert acc["through"] == "2026-12-02" and acc["first_day"] == "2026-12-01"
    assert acc["savings_kwh"] == pytest.approx(-1.5) and acc["days_savings_kwh"] == 1
    assert acc["heat_cost"] == pytest.approx(3.0) and acc["days_heat_cost"] == 1
    again = et.fold(acc, [a, b, c])                                       # nothing after "through"
    assert again == acc
    later = et.fold(acc, [et.day_item("2026-12-03", judged, 4.0, 0.25, 0.5)])
    assert later["savings_kwh"] == pytest.approx(-3.0) and later["heat_cost"] == pytest.approx(4.0)
    assert later["green_kwh"] == pytest.approx(2.5) and later["first_day"] == "2026-12-01"
    assert et.fold({"v": 0, "savings_kwh": 99}, [])["savings_kwh"] == 0.0   # another version: start again
    assert et.state(later, "heat_cost") == 4.0
    assert et.state(et.empty(), "heat_cost") is None and et.state(None, "green_kwh") is None


async def test_totals_in_home_assistant(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    hass.config.currency = "EUR"
    c.energy_setup = {"lines": {"import_price": {"status": "found", "number": 0.25},
                                "solar": {"status": "found", "entities": ["sensor.pv", 7]},
                                # No configured import meter: the documented heat-pump-first
                                # fallback, not an outage on a configured import meter.
                                "grid": {"status": "found", "exports": ["sensor.exp"]}}}
    calls: list[tuple[list[str], dt.datetime, dt.datetime]] = []

    async def hourly(hass: HomeAssistant, ids: list[str], start: dt.datetime,
                     end: dt.datetime) -> dict[str, dict[float, float]]:
        calls.append((list(ids), start, end))
        # real elapsed hours (aware datetimes with one tzinfo subtract as wall-clock time across DST)
        hours = [start.timestamp() + i * H for i in range(int((end.timestamp() - start.timestamp()) // H))]
        return {ids[0]: {h: 1.0 for h in hours}, "sensor.pv": {h: 0.5 for h in hours},
                "sensor.exp": {h: 0.25 for h in hours}}
    monkeypatch.setattr(es, "_hourly", hourly)
    await st.async_refresh(hass, c, now=_now())
    tot = c.energy_totals
    hp_entity = er.async_get(hass).async_get_entity_id(
        "sensor", "daikin_cycle_ml", f"daikin_cycle_ml_{c.entry.entry_id}_electrical_energy_total_today")
    assert tot["meters"] == {"heat_pump": hp_entity, "solar": ["sensor.pv"], "export": ["sensor.exp"]}
    assert [hp_entity, "sensor.pv", "sensor.exp"] in [c[0] for c in calls]
    assert calls[0][0] == [hp_entity, "sensor.pv", "sensor.exp"]   # #641: the solar blocks first
    rows = {r["day"]: r["data"] for r in await rp.fetch_days(c.db._require(), "2026-01-01", "2026-12-31", "all")}
    final = sorted(d for d in rows if d <= tot["through"])
    saved = [rows[d]["savings"]["saved_kwh"] for d in final
             if (rows[d].get("savings") or {}).get("reason", "x") is None]
    assert tot["savings_kwh"] == pytest.approx(sum(saved), abs=0.01) and tot["days_savings_kwh"] == len(saved)
    assert tot["avoided_cost"] == pytest.approx(sum(saved) * 0.25, abs=0.01)
    el = [rows[d]["el_kwh"] for d in final if isinstance(rows[d].get("el_kwh"), (int, float))]
    assert tot["heat_cost"] == pytest.approx(sum(el) * 0.25, abs=0.01)
    assert tot["green_kwh"] == pytest.approx(0.25 * 24 * tot["days_green_kwh"], abs=0.5)   # DST: 23/25 h days
    # #641: the same meters give the same green kWh in the day blocks (no import meter: heat pump first)
    blocks = [rows[d]["solar"] for d in final if "solar" in rows[d]]
    assert blocks and all(b["method"] == "hp_first" and b["mode"] == "proportional" for b in blocks)
    assert sum(b["green_kwh"] for b in blocks) == pytest.approx(tot["green_kwh"], abs=0.01)
    # the sensors, the currency and the diagnostics
    specs = {d["key"]: d for d in sensor.SENSOR_DEFS}
    assert specs["heat_cost_total"]["value_fn"](None, c) == round(tot["heat_cost"], 3)
    assert specs["green_energy_total"]["attr_fn"](None, c)["days"] == tot["days_green_kwh"]
    state = hass.states.get(er.async_get(hass).async_get_entity_id(
        "sensor", "daikin_cycle_ml", f"daikin_cycle_ml_{c.entry.entry_id}_heat_cost_total"))
    assert state is not None and state.attributes["unit_of_measurement"] in ("EUR", hass.config.currency)
    assert (await st.diagnostics(c))["energy_totals"]["through"] == tot["through"]
    # a second refresh adds nothing; a new price changes nothing already counted
    before = dict(tot)
    c.energy_setup["lines"]["import_price"] = {"status": "found", "number": 9.0}
    await st.async_refresh(hass, c, now=_now())
    # 3 reads in all: solar blocks, totals and (#643) the hourly cost, each only once: a second refresh reads nothing
    assert c.energy_totals["heat_cost"] == before["heat_cost"] and len(calls) == 3


async def test_meters_and_green_without_solar(hass: HomeAssistant) -> None:
    c = SimpleNamespace(energy_setup={"lines": {"heat_pump_meter": {"entity": "sensor.hp_meter"}}},
                        entry=SimpleNamespace(entry_id="x"))
    m = es.meters(hass, c)
    assert m == {"heat_pump": "sensor.hp_meter", "solar": [], "export": []}
    assert await es.green_by_day(hass, m, ["2026-12-01"], dt.UTC) == {"2026-12-01": None}
    none = es.meters(hass, SimpleNamespace(entry=SimpleNamespace(entry_id="x")))
    assert none["heat_pump"] is None
    assert await es.green_by_day(hass, {**none, "solar": ["sensor.pv"]}, ["2026-12-01"], dt.UTC) == {"2026-12-01": None}
    assert await es.green_by_day(hass, m, [], dt.UTC) == {}
    assert await es._hourly(hass, ["sensor.pv"], dt.datetime.now(dt.UTC), dt.datetime.now(dt.UTC)) == {}


async def test_green_from_the_recorder(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    from homeassistant.components.recorder import statistics
    from homeassistant.helpers import recorder as rec
    d0 = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
    t0 = d0.timestamp()

    def stats(hass: Any, start: Any, end: Any, ids: set[str], *rest: Any) -> dict[str, list[dict[str, Any]]]:
        assert ids == {"sensor.hp", "sensor.pv"} and rest[0] == "hour" and rest[2] == {"change"}
        return {"sensor.hp": [{"start": t0 - H, "change": 0.0}, {"start": t0, "change": 2.0}, {"start": t0 + H, "change": None},
                              {"start": t0 + 30 * H, "change": 1.0}],          # the next day
                "sensor.pv": [{"start": t0, "change": 1.5}, {"start": t0 + 31 * H, "change": 0.0}]}

    class Inst:
        async def async_add_executor_job(self, fn: Any, *args: Any) -> Any:
            return fn(*args)

    monkeypatch.setattr(statistics, "get_metadata", lambda _hass, *, statistic_ids: {
        sid: (0, {"has_sum": True, "unit_class": "energy", "unit_of_measurement": "kWh"}) for sid in statistic_ids
    })
    monkeypatch.setattr(statistics, "statistics_during_period", stats)
    monkeypatch.setattr(rec, "get_instance", lambda h: Inst())
    hass.config.components.add("recorder")
    m = {"heat_pump": "sensor.hp", "solar": ["sensor.pv"], "export": []}
    got = await es.green_by_day(hass, m, ["2026-12-01", "2026-12-02", "2026-12-03"], dt.UTC)
    assert got == {"2026-12-01": 1.5, "2026-12-02": None, "2026-12-03": None}
    assert await es._hourly(hass, [], d0, d0) == {}
