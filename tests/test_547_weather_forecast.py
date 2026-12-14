"""#547 A PR 4: the optional weather forecast entity.

The answer of ``weather.get_forecasts`` (hourly), the forecast windows,
the heat forecast with them (rest of today, tomorrow, clouds), the hourly
read in the coordinator (throttle, errors, stale), the day-ahead log and
the day row judged by the logged forecast instead of persistence.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import sqlite3
import time
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import coordinator as coord_mod
from custom_components.daikin_cycle_ml.const import CONF_WEATHER_ENTITY, DOMAIN
from custom_components.daikin_cycle_ml.engine import day_expect as de
from custom_components.daikin_cycle_ml.engine import day_forecast as df
from custom_components.daikin_cycle_ml.engine import lwt_trim_forecast as lt
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.engine import weather_forecast as wf
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import reports as store
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.unit_system import METRIC_SYSTEM
from tests.test_508_period_reports_coordinator import _coord, _mk_db
from tests.test_547_day_expect import _day, _house
from tests.test_547_heat_forecast import _hours, _models

ENT = "weather.home"
T0 = dt.datetime(2026, 11, 30, 0, 0, tzinfo=dt.UTC).timestamp()


def _resp(temps, cloud=None, start=T0):
    return {ENT: {"forecast": [
        {"datetime": dt.datetime.fromtimestamp(start + 3600 * i, dt.UTC).isoformat(), "temperature": t,
         **({"cloud_coverage": cloud} if cloud is not None else {})} for i, t in enumerate(temps)]}}


def test_parse_and_window():
    raw = _resp([1.0, 2.0, 3.0], cloud=150)
    raw[ENT]["forecast"] += [{"datetime": "not a date", "temperature": 1}, {"datetime": 1764460800, "temperature": 1}, {"datetime": "2026-11-30T05:00:00",
                             "temperature": 99}, "junk", {"datetime": "2026-11-30T04:00:00", "temperature": 4}]
    rows = wf.parse(raw, ENT)
    assert [r["t"] for r in rows] == [1.0, 2.0, 3.0, 4.0]          # naive time read as UTC, sorted
    assert rows[0]["cloud"] == 100.0 and rows[3]["cloud"] is None
    assert wf.parse({}, ENT) == [] and wf.parse({ENT: {"forecast": "x"}}, ENT) == [] and wf.parse(None, ENT) == []
    w = wf.window(rows, T0 + 1800, T0 + 5 * 3600)                    # half of the first hour, 03:00 missing
    assert w["covered_s"] == pytest.approx(3.5 * 3600)
    assert w["t_mean"] == pytest.approx((0.5 * 1 + 2 + 3 + 4) / 3.5)
    assert w["cloud_pct"] == 100.0                                    # the hour without clouds is left out
    assert wf.window(rows, T0, T0 + 86400) is None                    # 4 of 24 hours: too little
    assert wf.window(rows, T0, T0) is None
    assert wf.window([{"ts": T0, "t": 1.0, "cloud": None}], T0, T0 + 3600)["cloud_pct"] is None
    assert wf.sun_factor(None) is None and wf.sun_factor(100.0) == pytest.approx(0.25)


def test_forecast_with_the_weather():
    base = dict(elapsed_s=12 * 3600, weekday=0, t_in=20.0, sun_h=0.0, el_so_far=20.2)
    rows = wf.parse(_resp([-5.0] * 48), ENT)
    weather = {"rest": wf.window(rows, T0, T0 + 12 * 3600), "tomorrow": wf.window(rows, T0, T0 + 86400)}
    plain = df.forecast(_models(), _hours(12), **base)
    cold = df.forecast(_models(), _hours(12), weather=weather, **base)
    assert plain["source"] == "persistence" and cold["source"] == "forecast"
    # rest of today at -5 °C: (250 x 25 - 200) W x 12 h = 72.6 kWh / COP 3 + 1 kWh hot water
    assert cold["today_el_kwh"] - cold["expected_so_far_kwh"] == pytest.approx(72.6 / 3 + 1.0, abs=0.02)
    assert cold["rest_t_out"] == -5.0 and plain["rest_t_out"] == 0.0
    assert cold["tomorrow_t_out"] == -5.0 and cold["tomorrow_el_kwh"] == pytest.approx(145.2 / 3 + 3.0, abs=0.02)
    # clouds: the clear-sky sun x the cloud factor comes off tomorrow's heat
    sunny = _models(fit={**_models()["fit"], "solar_w": 2000.0}, sun_clear_h=3.0)
    rows_c = wf.parse(_resp([-5.0] * 48, cloud=0), ENT)
    rows_o = wf.parse(_resp([-5.0] * 48, cloud=100), ENT)
    clear = df.forecast(sunny, _hours(12), weather={"tomorrow": wf.window(rows_c, T0, T0 + 86400)}, **base)
    grey = df.forecast(sunny, _hours(12), weather={"tomorrow": wf.window(rows_o, T0, T0 + 86400)}, **base)
    assert clear["tomorrow_sun_h"] == 3.0 and grey["tomorrow_sun_h"] == 0.75 and grey["tomorrow_cloud_pct"] == 100
    assert clear["tomorrow_heat_kwh"] == pytest.approx(145.2 - 6.0) and grey["tomorrow_heat_kwh"] == pytest.approx(145.2 - 1.5)
    # the rest of today with clouds and a clear-sky reference
    rest = df.forecast(sunny, _hours(12), weather={"rest": wf.window(rows_o, T0, T0 + 12 * 3600)}, **base)
    assert rest["today_heat_kwh"] == pytest.approx(57.6 + 72.6 - 2000 * 3.0 * 0.25 / 1000, abs=0.02)
    # a window that covers 20 of 24 hours: the other 4 at its mean
    part = wf.window(wf.parse(_resp([-5.0] * 20), ENT), T0, T0 + 86400)
    assert df.forecast(_models(), _hours(12), weather={"tomorrow": part}, **base)["tomorrow_heat_kwh"] == pytest.approx(145.2)
    # a window but no COP at those temperatures is still a forecast of heat
    nocop = df._window_energy(_models(cop={}), 20.0, weather["tomorrow"], 86400, 0.0)
    assert nocop[0] == pytest.approx(145.2) and nocop[1] is None


class _Services:
    def __init__(self, result=None, exc=None):
        self.calls = []
        self.result, self.exc = result, exc

    async def async_call(self, domain, service, data, **kw):
        self.calls.append((domain, service, data, kw))
        if self.exc:
            raise self.exc
        return self.result


async def test_coordinator_reads_hourly_logs_day_ahead_and_never_raises(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        today = time.strftime("%Y-%m-%d", time.localtime(time.time()))
        await _house(db, today, days=60)
        await rb.build_reports(db, today=today, full=True)
        c = _coord(db)
        await c.async_refresh_report_summary()
        start = (int(time.time()) // 3600) * 3600
        svc = _Services(result=_resp([-3.0] * 60, cloud=50, start=start))
        c.hass = MagicMock()
        c.hass.services = svc
        c.hass.states.get = lambda _e: None
        c.hass.config.units = METRIC_SYSTEM
        c.hass.config.time_zone = "UTC"
        now = time.time()
        c._forecast_acc(coord_mod._forecast_day(c.hass, now))
        c._forecast_hours = {str(time.localtime().tm_hour): {"out_sum": 3600.0 * 2, "out_s": 3600.0, "el": 1.0, "th": 3.0}}
        await c._maybe_refresh_weather(now)                      # no option: nothing read
        assert svc.calls == [] and c._weather is None
        c.options = {CONF_WEATHER_ENTITY: ENT}
        await c._maybe_refresh_weather(now)
        assert svc.calls[0][:3] == ("weather", "get_forecasts", {"type": "hourly"})
        assert svc.calls[0][3]["return_response"] is True and len(c._weather["rows"]) == 60
        await c._maybe_refresh_weather(now + 60)                 # within the hour: no new read
        assert len(svc.calls) == 1
        f = c.heat_forecast
        assert f["source"] == "forecast" and f["weather_entity"] == ENT and f["weather_error"] is None
        assert f["tomorrow_t_out"] == -3.0 and f["tomorrow_cloud_pct"] == 50
        tomorrow = time.strftime("%Y-%m-%d", time.localtime(now + 86400))
        log = await db.async_get_model_state(f"forecast_log.{tomorrow}")
        assert log["el_kwh"] == f["tomorrow_el_kwh"] and log["entity"] == ENT and log["t_out"] == -3.0

        # an error keeps the last forecast and says why; an empty answer too
        svc.exc = HomeAssistantError("entity not found")
        await c._maybe_refresh_weather(now + 3700)
        assert c._weather["error"] == "entity not found" and len(c._weather["rows"]) == 60
        assert c.heat_forecast["source"] == "forecast"
        svc.exc, svc.result = None, {ENT: {"forecast": []}}
        await c._maybe_refresh_weather(now + 7400)
        assert c._weather["error"] == "empty_forecast" and c._weather["rows"]
        # three hours after the last good read: back to persistence
        assert c._weather_windows(now + 3 * 3600 + 61) == {}
        # another entity: the old rows are not carried over
        c.options = {CONF_WEATHER_ENTITY: "weather.other"}
        svc.exc = HomeAssistantError("")
        await c._maybe_refresh_weather(now + 7500)
        assert c._weather == {"entity": "weather.other", "unit": "°C", "ts": now + 7500, "error": "HomeAssistantError"}
        assert c.heat_forecast["source"] == "persistence"

        # the log write never raises; nothing is logged without a weather forecast or a database
        c.db = MagicMock()
        c.db.async_set_model_state = AsyncMock(side_effect=sqlite3.OperationalError("locked"))
        c._weather = {"entity": ENT, "ts": now, "ok_ts": now, "rows": wf.parse(_resp([-3.0] * 60, start=start), ENT)}
        await c._log_day_ahead(now)
        c.db.async_set_model_state.assert_awaited()
        c._weather = None
        c.db.async_set_model_state.reset_mock()
        await c._log_day_ahead(now)
        c.db.async_set_model_state.assert_not_awaited()
        c.db = None
        await c._log_day_ahead(now)
        assert _coord()._weather_windows(now) == {}
        await _coord()._maybe_refresh_weather(now)               # no hass
    finally:
        await db.async_close()
        await asyncio.sleep(0.05)


async def test_day_row_judged_by_the_logged_forecast(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        today = "2026-11-29"
        await _house(db, today, days=60)
        day = _day(3, today)
        await db.async_set_model_state(f"forecast_log.{day}", {"el_kwh": 30.0, "heat_kwh": 80.0, "t_out": 4.0})
        await db.async_set_model_state(f"forecast_log.{_day(2, today)}", ["not", "a", "dict"])
        await db._require().execute(
            "INSERT INTO model_state (key, value_json, updated_ts) VALUES (?, ?, 0)",
            (f"forecast_log.{_day(4, today)}", "{broken"))
        await db._require().commit()
        await rb.build_reports(db, today=today, full=True)
        rows = {r["day"]: r["data"]["expect"] for r in await store.fetch_days(db._require(), _day(5, today), _day(1, today), pr.ALL)}
        e = rows[day]
        assert e["forecast_source"] == "weather" and e["forecast_el_kwh"] == 30.0 and e["forecast_t_out"] == 4.0
        assert e["forecast_persistence_el_kwh"] is not None
        assert e["forecast_error_pct"] == pytest.approx(100.0 * (e["el_kwh"] - 30.0) / 30.0, abs=0.2)
        assert rows[_day(2, today)]["forecast_source"] == "persistence" == rows[_day(4, today)]["forecast_source"]
        # cooling: no forecast to judge
        m = _models()
        cool = de.day_metrics(day, {"all": {"data": {"outdoor_mean": 25.0, "indoor_mean": 22.0, "el_kwh": 3.0},
                                            "checks": []},
                                    "cooling": {"data": {"el_kwh": 2.0}}}, m["fit"], m["cop"], m["dhw"], None,
                              {"el_kwh": 5.0})
        assert cool["forecast_el_kwh"] is None and cool["forecast_source"] == "weather"
    finally:
        await db.async_close()


async def test_home_profile_offers_the_weather_entity(hass):
    from unittest.mock import patch
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": "sensor.x", "model": "epra12eav3"}, options={})
    entry.add_to_hass(hass)
    with (patch.object(hass.config_entries, "async_reload", new=AsyncMock(return_value=True)),
          patch.object(hass.config_entries, "async_schedule_reload", new=lambda *a, **k: None)):
        r = await hass.config_entries.options.async_init(entry.entry_id)
        r = await hass.config_entries.options.async_configure(r["flow_id"], user_input={"next_step_id": "home_profile"})
        assert CONF_WEATHER_ENTITY in {str(k) for k in r["data_schema"].schema}
        r = await hass.config_entries.options.async_configure(r["flow_id"], user_input={
            "floor_area_m2": 0, "home_type": "unknown", "build_period": "unknown", "heating_system": "unknown",
            "screed_thickness_cm": 0, "design_temp_c": -7, "ref_indoor_c": 20, "calc_heat_loss_w": 0,
            "room_source": "auto", CONF_WEATHER_ENTITY: ENT})
        assert r["type"] == "create_entry" and entry.options[CONF_WEATHER_ENTITY] == ENT


def test_set_home_profile_takes_the_weather_entity():
    import voluptuous as vol

    from custom_components.daikin_cycle_ml import services_building as sb
    assert sb.SCHEMA_SET_HOME_PROFILE({CONF_WEATHER_ENTITY: ENT})[CONF_WEATHER_ENTITY] == ENT
    with pytest.raises(vol.Invalid):
        sb.SCHEMA_SET_HOME_PROFILE({CONF_WEATHER_ENTITY: "sensor.outside"})
    assert sb.merge_profile({CONF_WEATHER_ENTITY: ENT, "x": 1}, {CONF_WEATHER_ENTITY: None}) == {"x": 1}


def test_a_logged_forecast_is_scored_without_a_published_fit():
    """#570: install 2, 2026-12-03: the fit dropped to poor_fit (r2 0.39), the
    day had valid energy (15.35 kWh) and a forecast logged the night before
    (13.0 kWh); its error stayed null."""
    m = _models()
    unpublished = {**m["fit"], "published": False, "reason": "poor_fit"}
    modes = {"all": {"data": {"outdoor_mean": 8.6, "indoor_mean": 22.5, "el_kwh": 15.35}, "checks": []},
             "heating": {"data": {"el_kwh": 13.0, "th_kwh": 60.0}, "checks": []}}
    e = de.day_metrics("2026-12-03", modes, unpublished, m["cop"], m["dhw"], None, {"el_kwh": 13.0})
    assert e["reason"] == "no_fit" and e["el_delta_pct"] is None           # nothing to expect against
    assert e["forecast_error_pct"] == pytest.approx(18.1, abs=0.1) and e["forecast_judged_kwh"] == 13.0
    # a day whose energy failed a check is still not scored
    modes["heating"]["checks"] = ["no_energy"]
    e = de.day_metrics("2026-12-03", modes, unpublished, m["cop"], m["dhw"], None, {"el_kwh": 13.0})
    assert e["forecast_error_pct"] is None


# #680: use a local calendar that crosses both daylight-saving transitions.
@pytest.fixture
def brussels_clock(monkeypatch):
    with monkeypatch.context() as mp:
        mp.setenv("TZ", "Europe/Brussels")
        time.tzset()
        clock = MagicMock(wraps=time)
        mp.setattr(coord_mod, "time", clock)
        try:
            yield clock
        finally:
            mp.undo()
            time.tzset()


def _local_ts(month, day, hour=0):
    return dt.datetime(2026, month, day, hour, tzinfo=ZoneInfo("Europe/Brussels")).timestamp()


def _forecast_coord(response, *, zone="Europe/Brussels"):
    c = _coord(MagicMock())
    c.db.async_set_model_state = AsyncMock()
    c.hass = MagicMock()
    c.hass.services = _Services(result=response)
    c.hass.config.time_zone = zone
    c.hass.config.units = METRIC_SYSTEM
    c.hass.states.get.return_value = None
    c.options = {CONF_WEATHER_ENTITY: ENT}
    c._expect_models = _models(dhw={})
    c._forecast_acc(coord_mod._forecast_day(c.hass, coord_mod.time.time())).update(indoor_sum=3600.0 * 20.0, indoor_s=3600.0)
    c._forecast_hours = _hours(12)
    c._outdoor_now = lambda: None
    return c


def test_period_uses_measured_total_on_a_forecast_scored_without_a_fit():
    m = _models()
    modes = {"all": {"data": {"outdoor_mean": 8.6, "indoor_mean": 22.5, "el_kwh": 15.35}, "checks": []}}
    e = de.day_metrics("2026-12-03", modes, {"published": False}, m["cop"], m["dhw"], None, {"el_kwh": 13.0})
    assert e["forecast_error_pct"] == pytest.approx(18.1, abs=0.1)
    report = de.aggregate([e])
    assert report["el_days"] == 0 and report["forecast_days"] == 1
    assert report["forecast_wape_pct"] == pytest.approx(18.1)
    assert report["forecast_bias_pct"] == pytest.approx(18.1)


async def test_weather_only_for_today_does_not_log_a_tomorrow_forecast(brussels_clock):
    now = brussels_clock.time.return_value = _local_ts(3, 10, 12)
    c = _forecast_coord(_resp([-5.0] * 12, start=now))
    await c._maybe_refresh_weather(now)
    assert c._weather_windows(now)["rest"] and c._weather_windows(now)["tomorrow"] is None
    c.db.async_set_model_state.assert_not_awaited()
    f = c.heat_forecast
    assert f["source"] == f["today_source"] == "forecast" and f["tomorrow_source"] == "persistence"
    assert f["tomorrow_t_out"] == 0.0


async def test_empty_new_provider_cannot_relabel_previous_providers_data(brussels_clock):
    now = brussels_clock.time.return_value = _local_ts(3, 10, 12)
    c = _forecast_coord(_resp([-5.0] * 36, start=now))
    await c._maybe_refresh_weather(now)
    c.db.async_set_model_state.assert_awaited_once()
    c.db.async_set_model_state.reset_mock()
    now = brussels_clock.time.return_value = now + 60.0
    c.options[CONF_WEATHER_ENTITY] = "weather.other"
    c.hass.services.result = {"weather.other": {"forecast": []}}
    await c._maybe_refresh_weather(now)
    assert c._weather["rows"] == [] and c._weather["ok_ts"] is None
    assert c.heat_forecast["weather_entity"] == "weather.other"
    assert c.heat_forecast["weather_error"] == "empty_forecast"
    assert c.heat_forecast["tomorrow_t_out"] == 0.0
    c.db.async_set_model_state.assert_not_awaited()


def test_mild_forecast_needs_complete_unique_coverage():
    now = T0
    rows = wf.parse(_resp([12.0] * 6), ENT)
    gapped = [r for i, r in enumerate(rows) if i != 3]
    assert wf.window(gapped, now, now + 6 * 3600)["covered_s"] == 5 * 3600  # energy estimate can fill one gap
    assert lt.mild_ahead({"rows": gapped, "ok_ts": now}, now, 8.0, "underfloor", 6)["mild_ahead"] is None
    assert lt.mild_ahead({"rows": rows, "ok_ts": now}, now, 8.0, "underfloor", 6)["mild_ahead"] is True


def test_overlapping_weather_rows_do_not_double_count_coverage():
    rows = wf.parse(_resp([12.0]), ENT)
    assert wf.window(rows * 3, T0, T0 + 3 * 3600) is None
    # Out-of-order overlapping intervals: 00:00–01:00 and 00:30–01:30.
    mixed = wf.parse(_resp([12.0], start=T0 + 1800), ENT) + rows
    w = wf.window(mixed, T0, T0 + 2 * 3600)
    assert w["covered_s"] == 5400.0 and w["t_mean"] == 12.0
    assert lt.mild_ahead({"rows": rows * 3, "ok_ts": T0}, T0, 8.0, "radiators")["mild_ahead"] is None


@pytest.mark.parametrize(("month", "eve", "hours"), [(3, 28, 23), (10, 24, 25)])
@pytest.mark.parametrize("weather_kind", ["full", "partial", "none", "floor"])
async def test_tomorrow_integrates_over_its_actual_local_day(brussels_clock, month, eve, hours, weather_kind):
    now = brussels_clock.time.return_value = _local_ts(month, eve, 12)
    start, end = _local_ts(month, eve + 1), _local_ts(month, eve + 2)
    assert end - start == hours * 3600
    real_weather = weather_kind != "none"
    count = hours - 3 if weather_kind == "partial" else hours
    c = _forecast_coord(_resp([0.0] * count, start=start))
    heat_per_h = 4.8  # (250 W/K × 20 K − 200 W) / 1000
    if weather_kind == "floor":
        heat_per_h = 6.0
        c._expect_models.update(continuous=True, pmin={"a_kw": heat_per_h})
    if real_weather:
        await c._maybe_refresh_weather(now)
        assert c._weather_windows(now)["tomorrow"]["covered_s"] == count * 3600
    f = c.heat_forecast
    assert f["tomorrow_heat_kwh"] == pytest.approx(heat_per_h * hours, abs=0.01)
    assert f["tomorrow_el_kwh"] == pytest.approx(heat_per_h * hours / 3.0, abs=0.01)
    if real_weather:
        c.db.async_set_model_state.assert_awaited_once()
        key, record = c.db.async_set_model_state.await_args.args
        assert key == f"forecast_log.2026-{month:02d}-{eve + 1:02d}"
        assert record["el_kwh"] == f["tomorrow_el_kwh"]
    else:
        c.db.async_set_model_state.assert_not_awaited()


@pytest.mark.parametrize("published", [True, False])
def test_logged_heat_forecast_excludes_cooling_without_a_fit(published: bool) -> None:
    models = _models()
    fit = {**models["fit"], "published": published}
    data = {"outdoor_mean": 5.0, "indoor_mean": 20.0, "el_kwh": 22.0}
    modes = {"all": {"data": data, "checks": []},
             "heating": {"data": {"el_kwh": 12.0, "th_kwh": 36.0}, "checks": []},
             "cooling": {"data": {"el_kwh": 10.0}, "checks": []}}
    log = {"el_kwh": 12.0}
    mixed = de.day_metrics("2026-03-11", modes, fit, models["cop"], {}, None, log)
    assert mixed["reason"] == "cooling"
    assert mixed["forecast_el_kwh"] is None and mixed["forecast_error_pct"] is None
    assert de.aggregate([mixed])["forecast_days"] == 0

    # Valid heating-only history remains scoreable even without a current fit.
    del modes["cooling"]
    data["el_kwh"] = 12.0
    heating = de.day_metrics("2026-03-11", modes, fit, models["cop"], {}, None, log)
    assert heating["forecast_error_pct"] == 0.0
    assert de.aggregate([heating])["forecast_days"] == 1


async def test_score_upgrade_repairs_finalised_cooling_day(tmp_path) -> None:
    db = await _mk_db(tmp_path)
    try:
        today = "2026-03-16"
        day = _day(5, today)
        await _house(db, today, days=5)
        key = f"energy_acc.{day}"
        acc = await db.async_get_model_state(key)
        await db.async_set_model_state(key, {**acc, "cooling_el_kwh": 10.0, "cooling_th_kwh": 30.0})
        logged = acc["heating_el_kwh"] + acc["dhw_el_kwh"]
        await db.async_set_model_state(f"forecast_log.{day}", {"el_kwh": logged})
        state = await rb.build_reports(db, today=today, full=True)
        conn = db._require()
        row, = await store.fetch_days(conn, day, day, pr.ALL)
        assert row["finalised"]
        old_error = round(100.0 * 10.0 / logged, 1)
        # Simulate the frozen day and its daily period from format version 2.
        data = row["data"]
        data["expect"].update(v=2, reason="no_fit", forecast_el_kwh=logged, forecast_judged_kwh=logged,
                              forecast_error_pct=old_error)
        await store.set_day_data(conn, [(day, pr.ALL, data)])
        await conn.execute(
            "UPDATE period_reports SET data_json = json_set(data_json, '$.expect.forecast_days', 1) "
            "WHERE period_type = 'day' AND period_key = ? AND mode = ?",
            (day, pr.ALL),
        )
        await conn.commit()
        await db.async_set_model_state(rb.REPORTS_STATE_KEY, {**state, "expect_v": 2})

        await rb.build_reports(db, today=today)
        current, = await store.fetch_days(conn, day, day, pr.ALL)
        assert current["data"]["expect"]["v"] == de.EXPECT_VERSION
        assert current["data"]["expect"]["reason"] == "cooling"
        assert current["data"]["expect"]["forecast_error_pct"] is None
        report, = await store.fetch_periods(conn, "day", [day], pr.ALL)
        assert report["data"]["expect"]["forecast_days"] == 0
    finally:
        await db.async_close()
