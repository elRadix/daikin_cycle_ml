"""Forecast inputs through the HA weather action and local-day sensor."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from homeassistant.components.weather import WeatherEntity, WeatherEntityFeature
from homeassistant.const import UnitOfTemperature
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM

from custom_components.daikin_cycle_ml import coordinator as coord_mod
from custom_components.daikin_cycle_ml.engine import weather_forecast as wf
from tests.test_547_weather_forecast import ENT, T0, _forecast_coord, _resp


try:
    from homeassistant.components.weather.services import _async_get_forecasts_service as async_get_forecasts_service
except ModuleNotFoundError:  # HA 2026.9 still registers the service in the component.
    from homeassistant.components.weather import async_get_forecasts_service


class _Weather(WeatherEntity):
    entity_id = ENT
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = WeatherEntityFeature.FORECAST_HOURLY

    async def async_forecast_hourly(self):
        return [
            {"datetime": dt.datetime.fromtimestamp(T0 + i * 3600, dt.UTC).isoformat(),
             "native_temperature": value}
            for i, value in enumerate((10, 10, 20, 20))
        ]


@pytest.mark.parametrize("units,override", [
    (METRIC_SYSTEM, None), (US_CUSTOMARY_SYSTEM, None),
    (METRIC_SYSTEM, UnitOfTemperature.FAHRENHEIT),
    (US_CUSTOMARY_SYSTEM, UnitOfTemperature.CELSIUS),
])
async def test_real_weather_action_is_normalized_before_coverage(units, override):
    provider = _Weather()
    provider.hass = SimpleNamespace(config=SimpleNamespace(units=units))
    if override is not None:
        provider._weather_option_temperature_unit = override
    response = await async_get_forecasts_service(provider, SimpleNamespace(data={"type": "hourly"}))
    c = _forecast_coord({ENT: response})
    c.hass.config.units = units
    # HA publishes capabilities alongside state attributes. Newer versions
    # expose the presentation unit only in the capability mapping.
    attrs = {**(provider.capability_attributes or {}), **(provider.state_attributes or {})}
    assert attrs["temperature_unit"] == (override or units.temperature_unit)
    c.hass.states.get.return_value = SimpleNamespace(attributes=attrs)
    await c._maybe_refresh_weather(T0)
    rows = c._weather["rows"]
    assert [row["t"] for row in rows] == [10, 10, 20, 20]
    assert wf.window(rows, T0, T0 + 4 * 3600)["t_mean"] == 15


@pytest.mark.parametrize("zone,date,hour,minute,fold,elapsed,remain", [
    ("Europe/Brussels", (2026, 12, 14), 0, 30, 0, 0.5, 23.5),
    ("Europe/Brussels", (2026, 10, 25), 2, 30, 1, 3.5, 21.5),
    ("Asia/Kolkata", (2026, 12, 14), 0, 30, 0, 0.5, 23.5),
    ("UTC", (2026, 12, 14), 0, 30, 0, 0.5, 23.5),
])
async def test_forecast_window_progress_and_log_share_ha_day(
    monkeypatch, zone, date, hour, minute, fold, elapsed, remain,
):
    tz = ZoneInfo(zone)
    start = dt.datetime(*date, tzinfo=tz)
    tomorrow = start + dt.timedelta(days=1)
    now = dt.datetime(*date, hour, minute, fold=fold, tzinfo=tz).timestamp()
    monkeypatch.setattr(coord_mod.time, "time", lambda: now)
    c = _forecast_coord(_resp([10] * (int(elapsed + remain)) + [0] * 25, start=start.timestamp()), zone=zone)
    c.hass.config.time_zone = zone
    c.hass.config.units = METRIC_SYSTEM
    c.hass.states.get.return_value = None
    await c._maybe_refresh_weather(now)
    out = c._weather_windows(now)
    assert out["rest"]["covered_s"] == remain * 3600
    assert out["tomorrow"]["t_mean"] == 0
    assert c.heat_forecast["progress"] == round(elapsed / (elapsed + remain), 3)
    key, record = c.db.async_set_model_state.await_args.args
    assert key == f"forecast_log.{tomorrow.date().isoformat()}"
    assert record["t_out"] == 0


async def test_weather_unit_errors_drop_provenance_and_retry(monkeypatch):
    now = T0 + 12 * 3600
    monkeypatch.setattr(coord_mod.time, "time", lambda: now)
    c = _forecast_coord(_resp([50] * 37, start=now), zone="UTC")
    c.hass.states.get.return_value = SimpleNamespace(attributes={"temperature_unit": "°F"})
    await c._maybe_refresh_weather(now)
    assert c._weather["rows"][0]["t"] == 10
    c.db.async_set_model_state.assert_awaited_once()

    # Unit metadata is changed even within the throttle interval.
    c.db.async_set_model_state.reset_mock()
    c.hass.states.get.return_value.attributes["temperature_unit"] = "K"
    await c._maybe_refresh_weather(now + 1)
    assert c.heat_forecast["weather_error"] == "unknown_temperature_unit"
    assert c.heat_forecast["tomorrow_source"] == "persistence"
    c.db.async_set_model_state.assert_not_awaited()

    c.hass.config.units = None
    c.hass.states.get.return_value = None
    await c._maybe_refresh_weather(now + 2)
    assert c.heat_forecast["weather_error"] == "unknown_temperature_unit"

    c.hass.config.units = METRIC_SYSTEM
    c.hass.states.get.side_effect = [
        SimpleNamespace(attributes={"temperature_unit": "°C"}),
        SimpleNamespace(attributes={"temperature_unit": "°F"}),
    ]
    await c._maybe_refresh_weather(now + 3)
    assert c.heat_forecast["weather_error"] == "changed_temperature_unit"
    assert c.heat_forecast["tomorrow_source"] == "persistence"
    c.db.async_set_model_state.assert_not_awaited()


def test_nonfinite_and_out_of_range_weather_is_not_accepted():
    response = _resp([float("inf"), float("nan"), True, -59, 140, 141])
    assert [r["t"] for r in wf.parse(response, ENT, temperature_unit="°F")] == [60]
    assert wf.parse(response, ENT, temperature_unit="K") == []


async def test_local_day_progress_survives_host_midnight_and_restart(monkeypatch, tmp_path):
    from tests.test_508_period_reports_coordinator import _mk_db

    # HA midnight first; host UTC midnight an hour later.
    midnight = dt.datetime(2026, 12, 14, tzinfo=ZoneInfo("Europe/Brussels")).timestamp()
    now = midnight - 200
    monkeypatch.setattr(coord_mod.time, "time", lambda: now)
    c = _forecast_coord({}, zone="Europe/Brussels")
    async_db = await _mk_db(tmp_path)
    try:
        c.db = async_db
        c.detector = SimpleNamespace(state="running")
        c._last_energy_tick_ts = now - 300
        monkeypatch.setattr(coord_mod, "_compute_thermal_power_live", lambda **_: (5.4, "fixture"))
        c._tick_energy({}, now, "heating", power_w=1800, cop=3.0)
        assert c.heat_forecast["actual_so_far_kwh"] is None
        assert c.heat_forecast["actual_since_midnight"] is False

        # The DHW transition is witnessed before the long interval. Without
        # this endpoint, #1965 correctly refuses to assign 300s to a new mode.
        c._tick_energy({}, now, "dhw", power_w=1800, cop=3.0)
        assert c._energy_acc["dhw"]["el"] == 0.0
        now = midnight + 100
        assert c.heat_forecast["actual_so_far_kwh"] is None
        c._tick_report_acc({"Outdoor air temp.(R1T)": 3}, 300, now)
        c._tick_energy({}, now, "dhw", power_w=1800, cop=3.0)
        assert c._energy_acc["heating"]["el"] == pytest.approx(0.15)
        assert c._energy_acc["dhw"]["el"] == pytest.approx(0.15)
        assert c.heat_forecast["actual_so_far_kwh"] == 0.05
        assert c.heat_forecast["actual_since_midnight"] is True
        assert c._forecast_hours["0"]["out_s"] == 100
        assert c._forecast_totals["dhw"] == pytest.approx(0.05)

        c._maybe_reset_daily_accumulators(midnight + 3600)
        now = midnight + 3610
        assert c.heat_forecast["actual_so_far_kwh"] == 0.05
        await c._persist_forecast_acc()
        fresh = _forecast_coord({}, zone="Europe/Brussels")
        fresh.db = async_db
        fresh._forecast_start = None
        await fresh._restore_forecast_acc(now)
        assert fresh.heat_forecast["actual_so_far_kwh"] == 0.05
        assert fresh._forecast_hours["0"]["out_s"] == 100

        now += 86400
        other = _forecast_coord({}, zone="Europe/Brussels")
        other.db = async_db
        other._forecast_start = None
        await other._restore_forecast_acc(now)
        assert other.heat_forecast["actual_so_far_kwh"] is None
    finally:
        await async_db.async_close()


async def test_forecast_restore_rejects_bad_payload_and_handles_storage_errors(monkeypatch):
    monkeypatch.setattr(coord_mod.time, "time", lambda: T0)
    c = _forecast_coord({}, zone="UTC")
    c._forecast_start = None
    await c._persist_forecast_acc()
    c.db.async_set_model_state.assert_not_awaited()

    c.db.async_get_model_state = AsyncMock(return_value=None)
    await c._restore_forecast_acc(T0)
    assert c._forecast_start is None
    c.db.async_get_model_state.return_value = {"start": T0, "zone": "UTC", "totals": []}
    await c._restore_forecast_acc(T0)
    assert c._forecast_start is None

    c.db.async_get_model_state.return_value["totals"] = {"el": float("inf"), "dhw": 0.2}
    await c._restore_forecast_acc(T0)
    assert c._forecast_totals["el"] == 0.0 and c._forecast_totals["dhw"] == 0.2

    c.db.async_get_model_state.side_effect = RuntimeError("database closed")
    c.db.async_set_model_state.side_effect = OSError("write")
    await c._persist_forecast_acc()
    await c._restore_forecast_acc(T0)
    c.db = None
    await c._persist_forecast_acc()
    await c._restore_forecast_acc(T0)


async def test_log_keeps_the_forecast_instant_even_if_wall_clock_moves(monkeypatch, tmp_path):
    from tests.test_508_period_reports_coordinator import _mk_db

    midnight = dt.datetime(2026, 12, 14, tzinfo=ZoneInfo("Asia/Kolkata")).timestamp()
    made_ts = midnight + 3 * 3600
    monkeypatch.setattr(coord_mod.time, "time", lambda: made_ts)
    c = _forecast_coord(_resp([10] * 24 + [0] * 24, start=midnight), zone="Asia/Kolkata")
    c.db = await _mk_db(tmp_path)
    try:
        # Keep a completed record intact; host was still on yesterday.
        await c.db.async_set_model_state("forecast_log.2026-12-14", {"el_kwh": 7})
        await c._maybe_refresh_weather(made_ts)
        assert await c.db.async_get_model_state("forecast_log.2026-12-14") == {"el_kwh": 7}
        first = await c.db.async_get_model_state("forecast_log.2026-12-15")
        assert first["t_out"] == 0 and first["made_ts"] == made_ts
        # The logger scores the instant it receives, not a second wall-clock read.
        monkeypatch.setattr(coord_mod.time, "time", lambda: made_ts + 86400)
        await c._log_day_ahead(made_ts)
        assert await c.db.async_get_model_state("forecast_log.2026-12-15") == first
        assert await c.db.async_get_model_state("forecast_log.2026-12-16") is None
    finally:
        await c.db.async_close()


@pytest.mark.parametrize("zone", ["UTC", "Asia/Kolkata"])
async def test_midday_upgrade_does_not_compare_partial_usage_as_a_daily_total(monkeypatch, zone):
    now = dt.datetime(2026, 12, 14, 15, tzinfo=ZoneInfo(zone)).timestamp()
    monkeypatch.setattr(coord_mod.time, "time", lambda: now)
    c = _forecast_coord(_resp([0.0] * 40, start=now), zone=zone)
    c._forecast_start = None
    c._forecast_zone = None
    c._forecast_hours = None
    c._forecast_totals = None
    c._energy_day_key = "2026-12-14"
    c._energy_acc = {"heating": {"el": 12.0, "th": 36.0}}
    c.detector = SimpleNamespace(state="running")
    c._last_energy_tick_ts = now - 30
    c._tick_report_acc({"Outdoor air temp.(R1T)": 3}, 30, now)
    monkeypatch.setattr(coord_mod, "_compute_thermal_power_live", lambda **_: (5.4, "fixture"))
    c._tick_energy({}, now, "heating", power_w=1800, cop=3.0)
    await c._maybe_refresh_weather(now)
    f = c.heat_forecast
    assert c._energy_acc["heating"]["el"] > 12
    assert f["actual_since_midnight"] is False
    assert f["actual_so_far_kwh"] is f["delta_kwh"] is f["delta_pct"] is None
    assert f["hourly"] and all(r["el"] is None and r["cum_el"] is None for r in f["hourly"])
    assert f["tomorrow_source"] == "forecast" and f["tomorrow_el_kwh"] > 0
    await c._persist_forecast_acc()
    persisted = c.db.async_set_model_state.await_args.args[1]
    fresh = _forecast_coord({}, zone=zone)
    fresh.db.async_get_model_state = AsyncMock(return_value=persisted)
    await fresh._restore_forecast_acc(now)
    assert fresh.heat_forecast["actual_since_midnight"] is False


@pytest.mark.parametrize("date,fold,elapsed,span,remaining", [
    ((2026, 3, 29), 0, 3, 23, 20),
    ((2026, 10, 25), 1, 4, 25, 21),
])
def test_local_persistence_uses_elapsed_instants_on_dst_days(monkeypatch, date, fold, elapsed, span, remaining):
    tz = ZoneInfo("Europe/Brussels")
    now = dt.datetime(*date, 4 if span == 23 else 3, tzinfo=tz, fold=fold).timestamp()
    monkeypatch.setattr(coord_mod.time, "time", lambda: now)
    c = _forecast_coord({}, zone="Europe/Brussels")
    result = c.heat_forecast
    assert result["progress"] == round(elapsed / span, 3)
    assert result["today_source"] == "persistence"
    assert result["today_el_kwh"] - result["expected_so_far_kwh"] == pytest.approx(1.6 * remaining, abs=0.02)
