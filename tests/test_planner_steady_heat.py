"""Steady-space-demand estimates never confer control authority or invent capacity."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from homeassistant.helpers import entity_registry as er
from tests.test_639_savings import _with_history
from tests.test_652_plan_builder import NOON, H, _wire


async def test_continuous_runner_gets_demand_estimate_not_a_room_plan(hass, monkeypatch, freezer):
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    now = NOON + 1800
    from datetime import UTC, datetime

    freezer.move_to(datetime.fromtimestamp(now, UTC))
    hours = await _wire(hass, c, now, monkeypatch)
    c.options = {**c.options, "indoor_temp_sensor": "sensor.room"}
    hass.states.async_set("sensor.room", "68.72", {"unit_of_measurement": "°F"})
    c.house_cooldown = {"published": False, "room_sensor": True, "nights": 0}
    c._expect_models = {"cop": {"4": {"cop": 4.0, "days": 5}, "8": {"cop": 4.0, "days": 5}}}
    c._expect_models["forecast_validation"] = {"heat": {"days": 1, "mae_kwh": 2.0}}
    monkeypatch.setattr(pb.planner_coast_tracker, "diagnostics", lambda *a: {"basis": "conditional_zero_measured_heat", "scored": 1})
    res = await pb.async_refresh(hass, c, now=now)
    assert res["forecast_validation"]["heat"]["days"] == 1
    assert res["forecast_validation"]["room"]["scored"] == 1
    assert res["house"] is None and res["house_waiting"] == "cooldown_learning"
    assert res["hp_plan"] == res["room_plan"] == []
    assert res["estimates"]["heat_kwh"] is None
    assert not any(a["kind"] in ("preheat", "coast") for a in res["actions"])
    demand = res["house_demand"]
    assert demand["basis"] == "steady_heat_advice_only" and demand["start"] == now
    assert demand["end"] <= hours[-1] + H
    assert demand["hours"] == pytest.approx((demand["end"] - now) / H)
    assert demand["heat_kwh"] > 0 and demand["representative_room_c"] == 20.5
    assert demand["heat_loss_w_k"] == 190 and demand["solar_gains_included"] is False
    entries = er.async_entries_for_config_entry(er.async_get(hass), c.config_entry.entry_id)
    entity = next(e.entity_id for e in entries if e.translation_key == "plan")
    c.async_update_listeners()
    await hass.async_block_till_done()
    assert hass.states.get(entity).attributes["house_demand"] == demand
    # A recent update of another sensor cannot refresh the selected room.
    freezer.tick(181)
    stale = await pb.async_refresh(hass, c, now=now + 181)
    assert stale.get("house_demand") is None
    freezer.move_to(datetime.fromtimestamp(now, UTC))
    for value, attrs in (("20.4", {}), ("20.4", {"unit_of_measurement": "W"}),
                         ("20.4", {"unit_of_measurement": "°C", "restored": True}),
                         ("unavailable", {"unit_of_measurement": "°C"})):
        hass.states.async_set("sensor.room", value, attrs)
        assert (await pb.async_refresh(hass, c, now=now)).get("house_demand") is None
    hass.states.async_set("sensor.room", "20.4", {"unit_of_measurement": "°C"})
    c.options = {**c.options, "room_setpoint_entity": "sensor.target"}
    hass.states.async_set("sensor.target", "20.5", {"unit_of_measurement": "W"})
    assert (await pb.async_refresh(hass, c, now=now)).get("house_demand") is None
    hass.states.async_set("sensor.target", "20.5", {"unit_of_measurement": "°C"})
    assert (await pb.async_refresh(hass, c, now=now)).get("house_demand") is not None
    freezer.tick(181)
    hass.states.async_set("sensor.room", "20.4", {"unit_of_measurement": "°C"})
    assert (await pb.async_refresh(hass, c, now=now+181)).get("house_demand") is None
    freezer.move_to(datetime.fromtimestamp(now, UTC))
    hass.states.async_set("sensor.room", "20.4", {"unit_of_measurement": "°C"})
    c.options = {**c.options, "room_setpoint_entity": None}
    # Mid-refresh source rebind never passes the original evidence binding.
    original = pb.tariff_preview.async_configured_preview
    async def replaced(*args, **kwargs):
        c.indoor_temp_entity = "sensor.replacement"
        c.options = {**c.options, "indoor_temp_sensor": "sensor.replacement"}
        hass.states.async_set("sensor.replacement", "20.4", {"unit_of_measurement": "°C"})
        return await original(*args, **kwargs)
    with monkeypatch.context() as m:
        m.setattr(pb.tariff_preview, "async_configured_preview", replaced)
        assert (await pb.async_refresh(hass, c, now=now)).get("house_demand") is None
    c.indoor_temp_entity = "sensor.room"
    c.options = {**c.options, "indoor_temp_sensor": "sensor.room"}
    # A cached/partial weather row without a receipt cannot become fresh.
    raw_weather = dict(c._weather)
    partial_weather = {**raw_weather, "cache_status": {"status": "partial"}}
    with monkeypatch.context() as m:
        m.setattr(c, "_weather_aligned", lambda *a, **k: partial_weather)
        assert (await pb.async_refresh(hass, c, now=now)).get("house_demand") is None
        partial_weather["rows"] = [{**r, "received_ts": now} for r in partial_weather["rows"]]
        assert (await pb.async_refresh(hass, c, now=now)).get("house_demand") is not None
    c._weather["ok_ts"] = now - 10801
    stale = await pb.async_refresh(hass, c, now=now)
    assert stale.get("house_demand") is None
    c._weather["ok_ts"] = now
    c._heat_loss["published"] = False
    res = await pb.async_refresh(hass, c, now=now)
    assert res.get("house_demand") is None


def test_steady_demand_missing_inputs_are_not_zero():
    from custom_components.daikin_cycle_ml.engine.steady_heat import estimate
    fit = {"published": True, "ua_w_k": 200.0, "gains_w": 100.0}
    house = {"fit": fit, "room_c": 20.0, "target_c": 20.0}
    view = {"end": 7200.0, "price": [{"ts": 0}, {"ts": 3600}],
            "price_evidence": {"status": "confirmed", "verified_price_ts": [0, 3600]}}
    bands = {"4": {"cop": 3.0}}
    prices = [(0.0, 0.3), (900.0, 0.6), (3600.0, -0.3)]
    def all_weather(start, end):
        return 5.0
    res = estimate(view, house, bands, prices, 1800.0, all_weather)
    assert res["heat_kwh"] == 4.35 and res["heating_el_kwh"] == 1.45
    assert res["heating_cost"] == 0.0 and res["complete"] is True
    assert res["cop"] == 3.0 and res["hours"] == 1.5
    missing_price = {**view, "price_evidence": {"status": "confirmed", "verified_price_ts": [0]}}
    assert estimate(missing_price, house, bands, prices, 1800.0, all_weather)["heating_cost"] is None
    missing_cop = estimate(view, house, {}, prices, 1800.0, all_weather)
    assert missing_cop["heat_kwh"] == 4.35 and missing_cop["cop"] is None and missing_cop["heating_el_kwh"] is None
    partial = estimate(view, house, bands, prices, 1800.0, lambda start, end: 5.0 if start < 3600 else None)
    assert partial["heat_kwh"] == 1.45 and partial["complete"] is False and partial["hours"] == 0.5
    assert estimate(view, house, bands, prices, 1800.0, lambda start, end: None) is None
    assert estimate({**view, "price": [{"ts": 3600}]}, house, bands, prices, 1800.0, all_weather) is None
    assert estimate(view, {**house, "room_c": 17.0}, bands, prices, 1800.0, all_weather) is None
    assert estimate({**view, "house": {"ok": False}}, house, bands, prices, 1800.0, all_weather) is None
    warm = estimate(view, house, bands, prices, 1800.0, lambda start, end: 25.0)
    assert warm["heat_kwh"] == warm["heating_el_kwh"] == 0 and warm["cop"] is None


def test_forecast_validation_requires_prior_day_log_and_finalised_actuals():
    import datetime as dt

    from custom_components.daikin_cycle_ml.engine.steady_heat import prospective_score
    day = "2026-12-06"
    made = dt.datetime(2026, 12, 5, 23, tzinfo=dt.UTC).timestamp()
    expect = {"forecast_source": "weather", "forecast_error_pct": 10.0,
              "forecast_heat_kwh": 40.0, "heat_kwh": 43.0, "forecast_el_kwh": 10.0, "el_kwh": 11.0}
    all_row = {"finalised": True, "data": {"expect": expect, "el_kwh": 11.0}}
    heating = {"finalised": True, "data": {"th_kwh": 43.0}}
    days = {day: {"all": all_row, "heating": heating}}
    logs = {day: {"made_ts": made, "heat_kwh": 40.0, "el_kwh": 10.0}}
    score = prospective_score(days, logs, dt.UTC)
    assert score["heat"]["days"] == 1 and score["heat"]["mae_kwh"] == 3
    assert score["electricity"]["bias_kwh"] == 1
    assert score["heat"]["predicted_kwh"] == 40 and score["heat"]["actual_kwh"] == 43
    assert prospective_score(days, {day: {**logs[day], "made_ts": made + 7200}}, dt.UTC)["heat"]["days"] == 0
    assert prospective_score(days, {day: {**logs[day], "heat_kwh": 41}}, dt.UTC)["heat"]["days"] == 0
    heating["finalised"] = False
    assert prospective_score(days, logs, dt.UTC)["heat"]["days"] == 0


async def test_prospective_score_reads_saved_forecasts_and_qualified_daily_rows(tmp_path):
    import datetime as dt

    from custom_components.daikin_cycle_ml.storage import report_builder as rb
    from custom_components.daikin_cycle_ml.storage import reports as store
    from tests.test_547_heat_forecast import _mk_db

    db = await _mk_db(tmp_path)
    try:
        day = "2026-12-06"
        made = dt.datetime(2026, 12, 5, 23, tzinfo=dt.UTC).timestamp()
        await db.async_set_model_state(f"forecast_log.{day}", {"made_ts": made, "heat_kwh": 40.0, "el_kwh": 10.0})
        expect = {"forecast_source": "weather", "forecast_error_pct": 10.0, "forecast_heat_kwh": 40.0,
                  "heat_kwh": 43.0, "forecast_el_kwh": 10.0, "el_kwh": 11.0}
        conn = db._require()
        await store.upsert_days(conn, [(day, "all", {"expect": expect, "el_kwh": 11.0}, [], True),
                                      (day, "heating", {"th_kwh": 43.0}, [], True)])
        await conn.commit()
        models = await rb.expect_models(conn, "2026-12-10", dt.UTC)
        assert models["forecast_validation"]["heat"]["mae_kwh"] == 3.0
        assert models["forecast_validation"]["electricity"]["actual_kwh"] == 11.0
    finally:
        await db.async_close()


async def test_independent_room_evidence_quality_and_target_binding(hass):
    from types import SimpleNamespace

    from custom_components.daikin_cycle_ml.steady_room_evidence import observation, read

    room = "sensor.temperature"
    hass.states.async_set(room, "68", {"unit_of_measurement": "°F"})
    now = hass.states.get(room).last_reported.timestamp()
    climate = "climate.target"
    hass.states.async_set(climate, "heat", {"temperature_unit": "°F", "temperature": 68})
    now = max(now, hass.states.get(climate).last_reported.timestamp())
    c = SimpleNamespace(indoor_temp_entity=room, options={"room_setpoint_entity": climate})
    evidence = read(hass, c, now)
    assert evidence.room_c == evidence.target_c == 20.0
    assert observation(hass, room, now)[0] == "fresh"
    assert observation(hass, room, now + 181)[0] == "stale"
    assert observation(hass, "sensor.missing", now)[0] == "missing"
    assert observation(hass, room, now - 1)[0] == "stale"
    c.options["room_setpoint_entity"] = 1
    assert read(hass, c, now) is None
    c.options = {"room_source": "unit", "ref_indoor_c": 20.0}
    assert read(hass, c, now) is None
    c.options = {"room_setpoint_c": 20.0}
    assert read(hass, c, now).target_c == 20.0
    c.options = {"ref_indoor_c": 99.0}
    assert read(hass, c, now) is None
    hass.states.async_set(room, "99", {"unit_of_measurement": "°C"})
    assert observation(hass, room, now)[0] == "invalid"
