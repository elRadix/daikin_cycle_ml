"""#652 phase 4: today's timeline gathered in Home Assistant (plan sensor).

The outdoor temperatures, leaving water temperatures and the database are
prod-1's (tests/fixtures/db, the #639 replay); the price list, solar
forecast, tank schedule and room come from the shapes the providers and our
own modules write (R397: no user's price list is in the corpus yet).
"""
from __future__ import annotations

import datetime as dt
from datetime import timedelta
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.daikin_cycle_ml import energy_setup as es
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from tests.test_639_savings import _now, _with_history

H = 3600.0
PRICE = "sensor.nordpool_kwh_be_eur"
# noon on prod-1's last fixture day; its hourly rows run until 05:00 local
NOON = dt.datetime(2026, 12, 6, 12, tzinfo=dt.timezone(dt.timedelta(hours=1))).timestamp()


def _price(i: int) -> float:
    return 0.31 if 17 <= i <= 20 else 0.17 if 12 <= i <= 15 else 0.24


async def _wire(hass: HomeAssistant, c: Any, now: float, monkeypatch: pytest.MonkeyPatch) -> list[float]:
    from homeassistant.components.energy import websocket_api
    tz = dt_util.get_default_time_zone()
    hours = dp.day_hours(dt.datetime.fromtimestamp(now, tz).date(), tz)
    er.async_get(hass).async_get_or_create("sensor", "nordpool", "kwh_be", suggested_object_id="nordpool_kwh_be_eur")
    hass.config.currency = "EUR"
    raw = [{"start": dt_util.utc_from_timestamp(h).isoformat(),
            "end": dt_util.utc_from_timestamp(h + H).isoformat(), "value": _price(i)} for i, h in enumerate(hours)]
    hass.states.async_set(PRICE, str(_price(next(i for i, h in enumerate(hours) if h <= now < h + H))),
                          {"unit_of_measurement": "EUR/kWh", "raw_today": raw, "raw_tomorrow": []})
    export = er.async_get(hass).async_get_or_create("sensor", "mqtt", "fixture_feed", suggested_object_id="fixture_feed")
    hass.states.async_set(export.entity_id, "0.05", {"unit_of_measurement": "EUR/kWh"})
    # the energy auto-detect from Energy dashboard preferences (production code, R397)
    prefs = {"energy_sources": [
        {"type": "grid", "stat_energy_from": "sensor.p1_import", "entity_energy_price": PRICE,
         "stat_energy_to": "sensor.p1_export", "entity_energy_price_export": export.entity_id},
        {"type": "solar", "stat_energy_from": "sensor.pv_energy", "config_entry_solar_forecast": ["fc1"]}]}

    async def preferences(hass: HomeAssistant) -> dict[str, Any]:
        return prefs
    monkeypatch.setattr(es, "async_preferences", preferences)
    MockConfigEntry(domain="forecast_solar", entry_id="fc1").add_to_hass(hass)
    c.energy_setup = await es.async_detect(hass, c)

    async def fs(hass: HomeAssistant, eid: str) -> dict[str, Any]:
        return {"wh_hours": {dt_util.utc_from_timestamp(hours[13]).isoformat(): 2600.0,
                             dt_util.utc_from_timestamp(hours[13] + 1800).isoformat(): 400.0, "bad": 1.0}}

    async def platforms(hass: HomeAssistant) -> dict[str, Any]:
        return {"forecast_solar": fs}
    monkeypatch.setattr(websocket_api, "async_get_energy_platforms", platforms)
    c._weather = {"entity": "weather.home", "ts": now, "ok_ts": now,
                  "rows": [{"ts": hours[0] + k * H, "t": 3.0, "cloud": 50.0} for k in range(30)]}
    c.dhw_schedule = {"reheats": [{"weekday": "daily", "time_s": 19 * 3600}, {"weekday": "never", "time_s": 0}],
                      "cop_model": {"a": 2.6, "b": 0.05, "t_min": -5.0, "t_max": 15.0}, "next_day": [{"kwh": 2.4}]}
    c.dhw_usage = {"litres": 200.0, "standing_loss_k_per_h": 0.2, "tank_c": 47.0, "hp_max_tank_c": 52.0}
    conn = c.db._require()
    await ds.insert(conn, [(hours[0] + k * 900, 50.0 - 0.05 * k, 0) for k in range(40)])
    await conn.execute("INSERT INTO cycles (start_ts, end_ts, duration_s, mode, defrost_used) "
                       "VALUES (?, ?, 3000, 'heating', 1)", (hours[3], hours[3] + 3000))
    await conn.execute("INSERT INTO cycles (start_ts, end_ts, duration_s, mode) VALUES (?, NULL, NULL, 'dhw')",
                       (now - 600,))
    await conn.commit()
    c._heat_loss = {"published": True, "ua_w_k": 190.0, "gains_w": 250.0, "turnover_c": 15.0}
    c.house_cooldown = {"published": True, "capacity_kwh_k": 9.0}
    c.indoor_temp_entity = "sensor.room"
    hass.states.async_set("sensor.room", "20.4")
    c.options = {**c.options, "ref_indoor_c": 20.5}
    return hours


async def test_plan_in_home_assistant(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    await hass.config.async_set_time_zone("Europe/Brussels")                # prod-1's clock
    c = await _with_history(hass)
    assert c.day_plan is not None and c.day_plan["actions"] == []          # set up with nothing known yet
    now = NOON
    hours = await _wire(hass, c, now, monkeypatch)
    res = await pb.async_refresh(hass, c, now=now)
    assert c.day_plan is res and res["price_kind"] == "dynamic"
    assert res["price_evidence"]["cost_status"] == "confirmed"
    assert all(ts + H > now for ts in res["price_evidence"]["verified_price_ts"])
    assert res["price"][13]["v"] == 0.17 and res["price"][13]["level"] == "cheap"
    assert res["solar"][13]["kw"] == 3.0                                    # both half hours in one hour
    assert [r["mode"] for r in res["runs"]] == ["heating", "dhw"] and res["runs"][0]["defrost"]
    assert res["runs"][1]["end"] == now                                     # still running: drawn up to now
    measured = [t for t in res["t_out"] if t["src"] == "measured"]
    assert measured and all(t["ts"] + H <= now for t in measured)           # prod-1's outdoor temperature
    shift = c._weather_aligned(now)["shift_k"]                              # #596: aligned to the outdoor sensor
    assert res["t_out"][-1] == {"ts": hours[-1], "v": round(3.0 + shift, 1), "src": "forecast"}
    assert len(res["tank"]) == 40 and res["tank_plan"][0]["v"] == 47.0
    dhw = next(a for a in res["actions"] if a["kind"] == "dhw_reheat")
    assert dhw["moved"] and dhw["start"] == hours[13]                       # the sunny hour at the export price
    assert res["house"]["ok"] and any(a["kind"] == "coast" for a in res["actions"])
    assert res["next"] is not None and res["saving_cost"] > 0
    diag = pb.diagnostics(c)
    assert diag["price_hours"] == len(hours) and diag["solar_hours"] == 1 and diag["runs"] == 2
    assert diag["tank_samples"] == 40 and diag["actions"]

    reg = er.async_get(hass)
    ent = next(e.entity_id for e in er.async_entries_for_config_entry(reg, c.config_entry.entry_id)
               if e.translation_key == "plan")
    c.async_update_listeners()
    await hass.async_block_till_done()
    st = hass.states.get(ent)
    assert st.state == res["next"]["kind"] and st.attributes["actions"] == res["actions"]
    from custom_components.daikin_cycle_ml import sensor as sensor_mod
    assert {"price", "t_out", "tank", "actions", "runs"} <= sensor_mod.DaikinCycleMLLargeSensor._unrecorded_attributes


async def test_supply_from_the_heating_hours(hass: HomeAssistant) -> None:
    c = await _with_history(hass)
    rows = await pb._hourly_rows(c.db._require(), _now() - pb.SUPPLY_DAYS * 86400.0)
    fit = pb.supply_fit(rows)
    assert 25.0 < fit(5.0) < 45.0 and fit(-5.0) >= fit(10.0)               # prod-1's curve, sloping down
    assert pb.supply_fit(rows[:3])(0.0) == pb.DEFAULT_SUPPLY_C
    flat = [(float(k), "heating", 5.0, 33.0) for k in range(20)]
    assert pb.supply_fit(flat)(-10.0) == 33.0                               # one outdoor temperature only


async def test_price_sources(hass: HomeAssistant) -> None:
    c = await _with_history(hass)
    now = _now()
    assert await pb.prices(hass, c, now) == ([], None)
    c.energy_setup = {"lines": {"import_price": {"number": 0.27}}}
    assert await pb.prices(hass, c, now) == ([(now, 0.27)], "fixed")
    c.energy_setup = {"lines": {"import_price": {"entity": "sensor.my_price"}}}
    hass.states.async_set("sensor.my_price", "0.21")                        # no provider list: the state now
    pts, kind = await pb.prices(hass, c, now)
    assert kind == "entity" and pts[-1][1] == 0.21
    hass.states.async_set("sensor.my_price", "unknown")
    assert (await pb.prices(hass, c, now))[1] == "entity"
    assert pb.export_price(hass, c) is None and await pb.solar(hass, c) == {}
    c.energy_setup = {"lines": {"export_price": {"entity": "sensor.feed_in"}}}     # a sensor: its state now
    assert pb.export_price(hass, c) is None
    hass.states.async_set("sensor.feed_in", "0.04")
    assert pb.export_price(hass, c) == 0.04
    c.indoor_temp_entity = None
    assert pb._room(hass, c) == (None, None)


async def test_dhw_inputs_without_a_model(hass: HomeAssistant) -> None:
    c = await _with_history(hass)
    c.dhw_schedule, c.dhw_usage = None, None
    out = pb.dhw_inputs(c, 0.0)
    assert out["cop_at"] is None and out["reheats"] == [] and out["loss_kw"] == 0.0 and out["heat_kwh"] == 2.0
    c.day_plan = None
    assert pb.diagnostics(c) is None


async def test_setup_and_tick(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace
    assert await pb.async_setup_plan(hass, SimpleNamespace(db=None)) is None
    c = await _with_history(hass)
    calls: list[float] = []

    async def refresh(hass: HomeAssistant, coordinator: Any, *, now: float | None = None) -> dict[str, Any]:
        calls.append(1.0)
        return {}
    monkeypatch.setattr(pb, "async_refresh", refresh)
    stop = await pb.async_setup_plan(hass, c)
    assert stop is not None and len(calls) == 1
    async_fire_time_changed(hass, dt_util.utcnow() + pb.EVERY + timedelta(seconds=5))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == 3                                                  # ours and the integration's own
    stop()


async def test_joint_advice_withholds_unverified_handoff_in_real_planner(hass, monkeypatch):
    from types import SimpleNamespace
    from custom_components.daikin_cycle_ml.const import ATTR_DEFROST_OPERATION

    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    now = NOON
    await _wire(hass, c, now, monkeypatch)
    c.dhw_present = True
    c.data = SimpleNamespace(last_success_ts=now, last_sample_ts=now, attrs={}, mode="heating", state="idle")
    base_usage, base_schedule = c.dhw_usage.copy(), c.dhw_schedule.copy()
    comfort = {"tank_sample_ts": now, "reserve_kwh": 2.4,
               "scheduled_reheat": {"start_ts": now+H},
               "coverage": {"source": "weekday_observed_draws"}}
    schedule = {**base_schedule, "ts": now, "source": "schedule", "current": {"enabled": True},
                "legionella": {"status": "off", "last_hot_ts": now - H, "scheduled": {"enabled": 0}}}
    for reason, changes in (
        ("telemetry_stale", {"data": SimpleNamespace(last_success_ts=now-301, last_sample_ts=now)}),
        ("heating_protection_active", {"data": SimpleNamespace(**(vars(c.data) | {"attrs": {ATTR_DEFROST_OPERATION: "ON"}}))}),
        ("reheat_in_progress", {"data": SimpleNamespace(**(vars(c.data) | {"mode": "dhw", "state": "running"}))}),
        ("tank_reserve_unverified", {"dhw_usage": base_usage}),
        ("disinfection_not_cleared", {"dhw_schedule": {**schedule, "legionella": {"status": "unknown"}}}),
        ("native_schedule_unverified", {"dhw_schedule": {**schedule, "source": "runs"}}),
        ("draw_profile_unverified", {"dhw_usage": {**base_usage, "comfort_plan": {**comfort, "coverage": {}}}}),
        ("joint_model_unverified", {}),
    ):
        before = {"data": c.data, "dhw_present": True, "dhw_usage": {**base_usage, "comfort_plan": comfort},
                  "dhw_schedule": schedule}
        for name, value in (before | changes).items():
            setattr(c, name, value)
        result = await pb.async_refresh(hass, c, now=now)
        assert result["joint_heat_advice"] == {
            "status": "withheld", "reason": reason, "next": None,
            "mode": "advice", "native_schedule_unchanged": True,
        }
        assert result["actions"]  # existing native Planner display is untouched
        c.data = before["data"]

    assert c.day_plan["joint_heat_advice"]["reason"] == "joint_model_unverified"
    c.dhw_present = False
    assert "joint_heat_advice" not in await pb.async_refresh(hass, c, now=now)
    c.dhw_present = True
    c.energy_setup = {"lines": {}}
    assert "joint_heat_advice" not in await pb.async_refresh(hass, c, now=now)
