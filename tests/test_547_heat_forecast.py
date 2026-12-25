"""#547 A PR 2: the heat forecast sensor, today's progress and tomorrow.

The arithmetic on a house with round numbers (UA 250 W/K, 200 W gains,
COP 3, 2 kWh hot water a day), then the whole path: the simulated house of
PR 1 in the database, the coordinator's models refresh, the hour ticks and
the sensor (``hourly`` kept out of the recorder).
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import coordinator as c_mod
from custom_components.daikin_cycle_ml import sensor as s_mod
from custom_components.daikin_cycle_ml.engine import day_forecast as df
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from tests.test_508_period_reports_coordinator import _coord, _mk_db
from tests.test_547_day_expect import _house

FIT = {"published": True, "ua_w_k": 250.0, "gains_w": 200.0, "solar_w": 0.0, "t_in_mean": 20.0, "valid_days": 60}
COP = {"0": {"cop": 3.0, "days": 9}}
DHW = {"weekday": {0: 2.0, 1: 3.0}, "mean": 2.0, "days": 40}


def _models(**kw):
    return {"fit": FIT, "cop": COP, "dhw": DHW,
            "recent": {"forecast_wape_pct": 8.0, "forecast_days": 10, "forecast_hit_pct": 90.0},
            "yesterday": {"sun_h": 0.0, "expect": {"el_expected_kwh": 40.0, "el_kwh": 41.0, "forecast_error_pct": 2.5}},
            **kw}


def _hours(n: int, t_out: float = 0.0, el_per_h: float = 20.2 / 12):
    hours = df.new_hours()
    for h in range(n):
        df.tick_hours(hours, h, dt_s=3600.0, t_out=t_out, el_total=el_per_h * (h + 1), th_total=0.0)
    return hours


def test_hour_accumulator_and_restore():
    hours = df.new_hours()
    df.tick_hours(hours, 7, dt_s=30.0, t_out=4.0, el_total=1.0, th_total=3.0)
    df.tick_hours(hours, 7, dt_s=30.0, t_out=6.0, el_total=1.2, th_total=3.5)
    df.tick_hours(hours, 7, dt_s=30.0, t_out=None, el_total=0.5, th_total=0.0)   # no outdoor; totals never fall
    assert hours["7"] == {"out_sum": 300.0, "out_s": 60.0, "el": 1.2, "th": 3.5}
    assert df.restore_hours({"7": hours["7"], "24": {}, "x": {}, "8": "bad"}) == {"7": hours["7"]}
    assert df.restore_hours(None) == {}


def test_today_so_far_rest_and_tomorrow():
    # Monday 12:00, every hour at 0 °C, room 20 °C
    f = df.forecast(_models(), _hours(12), elapsed_s=12 * 3600, weekday=0, t_in=20.0, sun_h=0.0, el_so_far=20.2)
    # heat per hour (250 x 20 - 200) W = 4.8 kWh; 12 h = 57.6 kWh / COP 3 = 19.2 kWh + half the 2 kWh hot water
    assert f["expected_so_far_kwh"] == pytest.approx(20.2)
    assert f["delta_kwh"] == pytest.approx(0.0, abs=0.01) and f["delta_pct"] == pytest.approx(0.0, abs=0.1)
    assert f["today_el_kwh"] == pytest.approx(40.4) and f["state"] == f["today_el_kwh"]
    assert f["today_heat_kwh"] == pytest.approx(115.2)
    # tomorrow is Tuesday: 3 kWh hot water
    assert f["tomorrow_el_kwh"] == pytest.approx(38.4 + 3.0) and f["tomorrow_cop"] == pytest.approx(3.0)
    assert f["progress"] == 0.5 and f["confidence"] == "high" and f["source"] == "persistence"
    assert len(f["hourly"]) == 12 and f["hourly"][-1]["cum_exp"] == pytest.approx(20.2)
    assert f["hourly"][0] == {"h": 0, "t_out": 0.0, "heat_exp": 4.8, "el_exp": pytest.approx(1.68, abs=0.01),
                              "el": pytest.approx(1.68, abs=0.01), "cum_exp": pytest.approx(1.68, abs=0.01),
                              "cum_el": pytest.approx(1.68, abs=0.01)}
    assert f["yesterday"]["forecast_error_pct"] == 2.5
    # 10 % more than expected so far
    more = df.forecast(_models(), _hours(12), elapsed_s=12 * 3600, weekday=0, t_in=20.0, sun_h=0.0, el_so_far=22.22)
    assert more["delta_pct"] == pytest.approx(10.0, abs=0.1)


def test_a_disinfection_run_does_not_judge_the_heating():
    """#1663: 8.9 kWh used, 8.7 of it hot water, read as +134 % for a house that hardly heated."""
    kw = {"elapsed_s": 12 * 3600, "weekday": 0, "t_in": 20.0, "sun_h": 0.0}
    mild = _hours(12, t_out=17.0)                      # (250 x 3 - 200) W x 12 h / COP 3 = 2.2 kWh
    f = df.forecast(_models(), mild, el_so_far=8.9, dhw_el_so_far=6.5, **kw)
    assert f["delta_pct"] > 100                        # the total keeps its meaning
    assert f["heating_so_far_kwh"] == 2.4 and f["heating_expected_so_far_kwh"] == 2.2
    assert f["heating_delta_pct"] == pytest.approx(9.1, abs=0.1)
    assert f["dhw_so_far_kwh"] == 6.5 and f["dhw_kwh"] == 2.0
    # cooling is not heating; without the hot-water part, or with hardly any heat expected, no percentage
    assert df.forecast(_models(), mild, el_so_far=8.9, dhw_el_so_far=6.5, cooling_el_so_far=2.0,
                       **kw)["heating_so_far_kwh"] == 0.4
    unknown = df.forecast(_models(), mild, el_so_far=8.9, **kw)
    assert unknown["heating_so_far_kwh"] is unknown["heating_delta_pct"] is unknown["dhw_so_far_kwh"] is None
    assert df.forecast(_models(), _hours(12, t_out=19.0), el_so_far=8.9, dhw_el_so_far=8.7, **kw)["heating_delta_pct"] is None


def test_sun_missing_seconds_and_the_room_from_the_fit():
    sunny = _models(fit={**FIT, "solar_w": 1500.0})
    a = df.forecast(sunny, _hours(12), elapsed_s=12 * 3600, weekday=0, t_in=20.0, sun_h=2.0, el_so_far=0.0)
    assert a["today_heat_kwh"] < 115.2 and a["expected_so_far_kwh"] == pytest.approx((57.6 - 3.0) / 3 + 1.0, abs=0.02)
    # two hours without an outdoor value count at the day's mean
    gap = df.forecast(_models(), _hours(10), elapsed_s=12 * 3600, weekday=0, t_in=None, sun_h=None, el_so_far=0.0)
    assert gap["expected_so_far_kwh"] == pytest.approx(20.2, abs=0.01) and len(gap["hourly"]) == 10
    # summer: no heat needed, only the hot water
    warm = df.forecast(_models(), _hours(12, t_out=25.0), elapsed_s=12 * 3600, weekday=0, t_in=20.0,
                       sun_h=0.0, el_so_far=1.0)
    assert warm["expected_so_far_kwh"] == pytest.approx(1.0) and warm["tomorrow_cop"] == 3.0


@pytest.mark.parametrize("continuous", [True, False])
def test_imputed_elapsed_hours_keep_the_same_minimum_output(continuous: bool) -> None:
    models = _models(dhw={}, continuous=continuous, pmin={"a_kw": 6.0})
    partial = df.new_hours()
    for hour in range(4):
        df.tick_hours(partial, hour, dt_s=3600.0, t_out=None if hour in (1, 2) else 0.0,
                      el_total=2.0 * (hour + 1), th_total=6.0 * (hour + 1))
    args = {"elapsed_s": 4 * 3600.0, "weekday": 2, "t_in": 20.0, "sun_h": 0.0, "el_so_far": 8.0}
    complete = df.forecast(models, _hours(4, el_per_h=2.0), **args)
    missing = df.forecast(models, partial, **args)
    assert complete["t_out_so_far"] == missing["t_out_so_far"] == 0.0
    assert complete["expected_so_far_kwh"] == missing["expected_so_far_kwh"] == (8.0 if continuous else 6.4)
    assert complete["today_el_kwh"] == missing["today_el_kwh"] == (48.0 if continuous else 38.4)
    assert complete["today_heat_kwh"] == missing["today_heat_kwh"] == (144.0 if continuous else 115.2)
    assert complete["min_output_floor"] == missing["min_output_floor"]
    assert complete["delta_pct"] == missing["delta_pct"] == (0.0 if continuous else 25.0)


@pytest.mark.parametrize(("recent", "conf"), [
    ({"forecast_wape_pct": 20.0, "forecast_days": 10}, "medium"),
    ({"forecast_wape_pct": 30.0, "forecast_days": 10}, "low"),
    ({"forecast_wape_pct": 5.0, "forecast_days": 3}, "low"),
    ({}, "low"),
])
def test_confidence(recent, conf):
    assert df.confidence(_models(recent=recent)) == conf


def test_learning_and_no_temperature():
    none = df.forecast(None, {}, elapsed_s=3600, weekday=0, t_in=None, sun_h=None, el_so_far=0.5)
    assert none["state"] is None and none["reason"] == "no_fit" and none["confidence"] == "learning"
    assert none["actual_so_far_kwh"] == 0.5 and none["yesterday"] is None
    nocop = df.forecast(_models(cop={}), _hours(2), elapsed_s=7200, weekday=0, t_in=20.0, sun_h=0.0, el_so_far=0.0)
    assert nocop["reason"] == "no_cop_history" and nocop["learning"]["cop_bands"] == 0
    blind = df.forecast(_models(), {}, elapsed_s=7200, weekday=0, t_in=20.0, sun_h=0.0, el_so_far=0.0)
    assert blind["state"] is None and blind["reason"] == "no_temperature"


@pytest.fixture
def forecast_noon(hass):
    """Pin the simulated day and restore the zone before HA fixture teardown."""
    now = datetime(2026, 12, 15, 12, tzinfo=timezone.utc).timestamp()
    with pytest.MonkeyPatch.context() as clock:
        clock.setattr(c_mod.dt_util, "DEFAULT_TIME_ZONE", timezone.utc)
        clock.setattr(time, "time", lambda: now)
        yield now


async def test_coordinator_models_ticks_and_sensor(tmp_path, forecast_noon):
    # The simulated 300-second tick belongs entirely to one day.
    now = forecast_noon
    db = await _mk_db(tmp_path)
    try:
        today = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
        await _house(db, today, days=90)
        await rb.build_reports(db, today=today, full=True)
        models = await rb.expect_models(db._require(), today)
        assert models["fit"]["published"] and models["cop"] and models["recent"]["forecast_days"] >= 7
        assert models["yesterday"]["expect"]["reason"] is None

        c = _coord(db)
        await c.async_refresh_report_summary()
        assert c._expect_models["fit"]["ua_w_k"] == pytest.approx(250.0, rel=0.05)
        day = c_mod._forecast_day(None, now)
        c._forecast_acc(day).update(th=11.6, el=4.0, dhw=1.0, indoor_sum=20.5 * 600, indoor_s=600.0)
        c._forecast_from_midnight = True
        c._tick_forecast_hours({"Outdoor air temp.(R1T)": 3.0}, 300.0, now)
        c._tick_forecast_hours({"Outdoor air temp.(R1T)": 99.0}, 300.0, now)     # out of range: no outdoor
        hour = str(day.local.hour)
        assert c._forecast_hours[hour]["out_s"] == 300.0 and c._forecast_hours[hour]["el"] == 4.0
        f = c.heat_forecast
        assert f["actual_so_far_kwh"] == 4.0 and f["state"] is not None and f["confidence"] in ("high", "medium", "low")

        defs = {d["key"]: d for d in s_mod.SENSOR_DEFS}
        spec = defs["heat_forecast"]
        assert spec["value_fn"](None, c) == f["state"]
        attrs = spec["attr_fn"](None, c)
        assert "state" not in attrs and "hourly" in attrs and attrs["tomorrow_el_kwh"] is not None
        assert "heat_forecast" in s_mod.LARGE_ATTR_SENSORS
        assert "hourly" in s_mod.DaikinCycleMLLargeSensor._unrecorded_attributes
        # the hours survive a restart with the day's accumulators
        await c._persist_forecast_acc()
        fresh = _coord(db)
        await fresh._restore_forecast_acc(now)
        assert fresh._forecast_hours == c._forecast_hours
        # a fresh coordinator without models or hours: learning, never raises
        assert _coord().heat_forecast["confidence"] == "learning"
        assert _coord()._tick_forecast_hours({}, 30.0, now) is None
    finally:
        await db.async_close()
        await asyncio.sleep(0.05)


async def test_a_day_saved_without_its_cooling_does_not_show_cooling_as_heating(monkeypatch):
    """#1663: an update halfway a day that cooled. The older version did not store how much."""
    now, saved = datetime(2026, 12, 21, 12, tzinfo=timezone.utc).timestamp(), {}

    class Store:
        async def async_get_model_state(self, key):
            return saved.get(key)

        async def async_set_model_state(self, key, value):
            saved[key] = {**value, "totals": dict(value["totals"])}

    def coordinator():
        c = _coord()
        c.db, c._expect_models = Store(), _models()
        return c

    monkeypatch.setattr(c_mod.time, "time", lambda: now)
    day = c_mod._forecast_day(None, now)
    old = {"start": day.today, "zone": day.zone_key, "totals": {"el": 4.0, "th": 0.0, "dhw": 1.0}, "hours": {},
           "from_midnight": True}
    for cooling, heating in ((3.0, 0.0), (0.0, 3.0), (None, None)):
        saved["forecast_acc"] = dict(old, totals={**old["totals"], **({} if cooling is None else {"cooling": cooling})})
        c = coordinator()
        await c._restore_forecast_acc(now)
        c._tick_forecast_hours({"Outdoor air temp.(R1T)": 3.0}, 300.0, now)
        for _ in range(2):                       # also after more cooling and another restart
            f = c.heat_forecast
            assert f["heating_so_far_kwh"] == heating
            assert heating is not None or f["heating_delta_pct"] is None
            assert f["dhw_so_far_kwh"] == 1.0 and f["actual_so_far_kwh"] is not None
            c._record_forecast_energy(now, 30.0, "cooling", el=0.2)
            await c._persist_forecast_acc()
            c = coordinator()
            await c._restore_forecast_acc(now)
    c._record_forecast_energy(now + 86400, 30.0, "cooling", el=0.2)
    assert c._forecast_totals["cooling"] > 0     # the next day counts everything again


@pytest.mark.parametrize(("cooling", "heating"), [(0.0, 3.0), (1.5, 1.5)])
async def test_the_day_counters_fill_in_the_cooling_an_older_version_did_not_save(monkeypatch, cooling, heating):
    """#1675: a winter day with an update showed no heating at all until midnight."""
    now = datetime(2026, 12, 21, 12, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(c_mod.time, "time", lambda: now)
    day = c_mod._forecast_day(None, now)
    saved = {"forecast_acc": {"start": day.today, "zone": day.zone_key, "hours": {}, "from_midnight": True,
                              "totals": {"el": 4.0, "th": 0.0, "dhw": 1.0}},
             f"energy_acc.{day.local.date().isoformat()}": {"cooling_el_kwh": cooling}}
    c = _coord()
    c.db, c._expect_models = AsyncMock(), _models()
    c.db.async_get_model_state.side_effect = saved.get
    await c._restore_forecast_acc(now)
    c._tick_forecast_hours({"Outdoor air temp.(R1T)": 3.0}, 300.0, now)
    assert c.heat_forecast["heating_so_far_kwh"] == heating
