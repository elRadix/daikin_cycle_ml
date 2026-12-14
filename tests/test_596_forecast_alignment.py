"""#596: the forecast is aligned to the local outdoor sensor before the
trim advice, the turnover look-ahead and the day forecast read it.

prod-1 (v1.37.0, 2026-12-05 evening): the outdoor sensor read 4.7 °C while
Open-Meteo gave 3.6 °C for that hour, falling to 3.1 °C. Read as given, the
advice saw about 1 K "colder ahead" that was only the gap between the grid
cell and the wall."""
from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import diagnostics as dg
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.engine import lwt_trim_forecast as m
from custom_components.daikin_cycle_ml.engine import weather_forecast as wf

NOW = time.mktime((2026, 12, 5, 21, 0, 0, 0, 0, -1))
# Open-Meteo hourly for prod-1 from 21:00 (the shape of the pasted forecast)
OM = [3.6, 3.5, 3.4, 3.3, 3.2, 3.1, 3.1, 3.2, 3.2, 3.3]
FIT = {"published": True, "ua_w_k": 200.0, "gains_w": 300.0, "solar_w": 1500.0}


def _rows() -> list[dict[str, Any]]:
    return [{"ts": NOW + i * 3600, "t": t, "cloud": 100.0} for i, t in enumerate(OM)]


def _inp(weather: dict[str, Any]) -> dict[str, Any]:
    return {"fit": dict(FIT), "mode": "heating", "defrost": False, "source_stale": False,
            "curve_advice": "keep", "room_c": 21.5, "target_c": 21.5, "lwt_c": 30.0,
            "outdoor_c": 4.7, "heating_system": "underfloor", "screed_cm": 6, "lat": 51.0, "lon": 4.4,
            "weather": weather}


def test_t_at_interpolates_inside_the_forecast() -> None:
    rows = _rows()
    assert wf.t_at(rows, NOW) == 3.6 and wf.t_at(rows, NOW + 1800) == pytest.approx(3.55)
    assert wf.t_at(rows, NOW - 60) is None                            # before the forecast
    assert wf.t_at(rows, NOW + 9 * 3600 + 1800) == 3.3                # the last hour holds
    assert wf.t_at(rows, NOW + 11 * 3600) is None
    gap = [{"ts": NOW, "t": 1.0}, {"ts": NOW + 4 * 3600, "t": 5.0}]
    assert wf.t_at(gap, NOW + 3600) is None                           # a hole is not bridged
    assert wf.t_at([], NOW) is None


def test_bias_is_smoothed_and_bounded() -> None:
    w: dict[str, Any] = {"rows": _rows()}
    wf.update_bias(w, 4.7, NOW)
    assert w["bias_k"] == pytest.approx(1.1) and w["sensor_c"] == 4.7 and w["forecast_now_c"] == 3.6
    wf.update_bias(w, 9.0, NOW + 600)                                 # sun on the sensor: 5.4 K now
    assert 1.1 < w["bias_k"] < 2.0                                    # smoothed over an hour
    k = w["bias_k"]
    wf.update_bias(w, 20.0, NOW + 900)                                # implausible: ignored
    wf.update_bias(w, None, NOW + 900)
    wf.update_bias(w, "x", NOW + 900)
    assert w["bias_k"] == k
    wf.update_bias(w, 4.0, NOW + 900 + wf.STALE_S + 1)                # old shift: starts over
    assert w["bias_k"] == pytest.approx(4.0 - wf.t_at(w["rows"], NOW + 900 + wf.STALE_S + 1))


def test_aligned_shifts_every_hour_only_when_fresh() -> None:
    w: dict[str, Any] = {"rows": _rows()}
    assert wf.aligned(w, NOW)["shift_k"] == 0.0 and wf.aligned(w, NOW)["rows"] == w["rows"]
    wf.update_bias(w, 4.7, NOW)
    al = wf.aligned(w, NOW)
    assert al["shift_k"] == pytest.approx(1.1)
    assert [round(r["t"], 1) for r in al["rows"]] == [round(t + 1.1, 1) for t in OM]
    assert w["rows"][0]["t"] == 3.6                                   # the stored forecast stays as given
    assert wf.aligned(w, NOW + wf.STALE_S + 1)["shift_k"] == 0.0
    diag = wf.alignment(w, NOW + 1800, hours=2)
    assert diag["shift_k"] == 1.1 and diag["sensor_c"] == 4.7 and diag["forecast_now_c"] == 3.6
    assert [(h["t"], h["t_aligned"]) for h in diag["first_hours"]] == [(3.6, 4.7), (3.5, 4.6)]


def test_prod_replay_no_false_cold_ahead() -> None:
    raw = {"rows": _rows(), "ok_ts": NOW}
    before = m.compute(_inp(raw), NOW)
    assert before["drivers"]["cold_ahead"] > 0.5                      # v1.37.0: about 1 K colder ahead
    w = {**raw}
    wf.update_bias(w, 4.7, NOW)
    after = m.compute(_inp(wf.aligned(w, NOW)), NOW)
    assert after["drivers"]["cold_ahead"] < 0.25 and after["forecast_shift_k"] == 1.1
    assert after["outdoor_ahead_c"] == pytest.approx(4.4, abs=0.1)    # the forecast's shape kept
    assert m.compute(_inp(raw), NOW)["forecast_shift_k"] == 0.0


def _coord(outdoor: float | None) -> Any:
    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c._weather = {"entity": "weather.open_meteo", "ts": NOW, "ok_ts": NOW, "rows": _rows()}
    c.data = SimpleNamespace(attrs={} if outdoor is None else {"Outdoor air temp.(R1T)": outdoor})
    return c


def test_coordinator_aligns_its_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    # the blueprint read uses the wall clock: pin it to NOW, or the hourly
    # forecast of 2026-12-05 lies in the past once that day is over
    monkeypatch.setattr(bs.time, "time", lambda: NOW)
    c = _coord(4.7)
    al = c._weather_aligned(NOW)
    assert al["shift_k"] == pytest.approx(1.1) and c._weather["bias_k"] == pytest.approx(1.1)
    assert _coord(None)._weather_aligned(NOW)["shift_k"] == 0.0       # no sensor: as given
    empty = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    empty._weather = None
    assert empty._weather_aligned(NOW) == {}
    win = c._weather_windows(NOW)
    assert win["rest"]["t_mean"] > 4.0                                # day forecast aligned too
    assert bs._aligned_weather(c)["shift_k"] > 1.0                    # read at the clock's time
    assert bs._aligned_weather(SimpleNamespace(_weather={"rows": []})) == {"rows": []}


def test_the_configured_outdoor_sensor_wins() -> None:
    """prod-1 (2026-12-05 23:41): a weather-station sensor is the home
    profile's outdoor sensor (the heat-loss model learns from it): the
    advice and the alignment read it, not the unit's R1T."""
    c = _coord(2.0)                                                   # R1T 2.0 (defrost, sun on the unit)
    c.options = {"outdoor_sensor_entity": "sensor.ws_temperature"}
    c.hass = SimpleNamespace(states=SimpleNamespace(get=lambda e: SimpleNamespace(state="4.7")))
    assert c._outdoor_now() == 4.7
    assert c._weather_aligned(NOW)["shift_k"] == pytest.approx(1.1)


def test_prod_replay_fan_coils_one_hour() -> None:
    """prod-1 23:41, fan coils (1 h window): sensor 5.0 °C, forecast 3.6 °C
    gave cold_ahead +1.32 K; aligned, the next hour is the sensor's."""
    rows = [{"ts": NOW + i * 3600, "t": 3.6, "cloud": 100.0} for i in range(4)]
    inp = {**_inp({"rows": rows, "ok_ts": NOW}), "outdoor_c": 5.0, "heating_system": "fan_coils", "room_c": 22.16}
    assert m.compute(inp, NOW)["drivers"]["cold_ahead"] > 0.5            # 1.32 K with the real fit
    w = {"rows": rows}
    wf.update_bias(w, 5.0, NOW)
    assert m.compute({**inp, "weather": wf.aligned(w, NOW)}, NOW)["drivers"]["cold_ahead"] == 0.0


async def test_shift_survives_a_new_read() -> None:
    c = _coord(4.7)
    c._weather_aligned(NOW)
    resp = {"weather.open_meteo": {"forecast": [
        {"datetime": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(NOW + 3600 * (i + 1))), "temperature": t}
        for i, t in enumerate(OM)]}}

    async def call(*_a: Any, **_k: Any) -> Any:
        return resp

    c.hass = SimpleNamespace(services=SimpleNamespace(async_call=call),
                             states=SimpleNamespace(get=lambda _: SimpleNamespace(attributes={"temperature_unit": "°C"})))
    c.options = {"weather_entity": "weather.open_meteo"}
    c.db = None
    await c._maybe_refresh_weather(NOW + 3700)
    assert c._weather["bias_k"] == pytest.approx(1.1) and c._weather["ts"] == NOW + 3700


def test_diagnostics_show_the_alignment() -> None:
    c = SimpleNamespace(_weather={"rows": _rows(), "bias_k": 1.1, "bias_ts": time.time(),
                                  "sensor_c": 4.7, "forecast_now_c": 3.6},
                        lwt_trim_advice={"state": 0})
    out = dg._lwt_trim_snapshot(c)
    assert out["forecast_alignment"]["shift_k"] == 1.1
    assert "forecast_alignment" not in dg._lwt_trim_snapshot(SimpleNamespace(_weather=None, lwt_trim_advice=None))
