"""#596 PR 1: forecast-aware leaving-water trim advice, opt-in, shadow mode."""
from __future__ import annotations

import time
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine import lwt_trim_forecast as m

# 5 Dec, Brussels-like latitude; local times built with mktime
LAT, LON = 51.0, 4.4
FIT = {"published": True, "ua_w_k": 200.0, "gains_w": 300.0, "solar_w": 1500.0}


def _at(hour: int, day: int = 5, month: int = 12) -> float:
    return time.mktime((2026, month, day, hour, 0, 0, 0, 0, -1))


def _rows(now: float, temp: Any, cloud: float | None = 100.0, n: int = 30) -> list[dict[str, Any]]:
    return [{"ts": now - 3600 + i * 3600, "t": temp(i) if callable(temp) else temp, "cloud": cloud}
            for i in range(n)]


def _inp(now: float, temp: Any = 3.0, cloud: float | None = 100.0, **over: Any) -> dict[str, Any]:
    base = {"fit": dict(FIT), "mode": "heating", "defrost": False, "source_stale": False,
            "curve_advice": "keep", "room_c": 21.0, "target_c": 21.0, "lwt_c": 32.0,
            "outdoor_c": 3.0, "heating_system": "underfloor", "screed_cm": 6, "lat": LAT, "lon": LON,
            "weather": {"rows": _rows(now, temp, cloud), "ok_ts": now}}
    base.update(over)
    return base


# ---------- the calculation ----------

def test_window_follows_the_emitters() -> None:
    assert m.window_h("radiators") == 1.0 and m.window_h("fan_coils") == 1.0
    assert m.window_h("mixed") == 3.0 and m.window_h(None) == 2.0 and m.window_h("weird") == 2.0
    assert m.window_h("underfloor", 6) == 6.0                 # screed cm -> hours
    assert m.window_h("underfloor", 2) == 3.0 and m.window_h("underfloor", 20) == 12.0
    assert m.window_h("underfloor", None) == m.DEFAULT_SCREED_CM


def test_solar_elevation_is_about_right() -> None:
    # midsummer solar noon at 51 N: 90 - 51 + 23.4 = 62.4 degrees
    noon = time.mktime(time.strptime("2026-06-21 11:42", "%Y-%m-%d %H:%M")) - time.timezone
    assert abs(m.solar_elevation(noon, LAT, LON) - 62.4) < 1.5
    midnight = time.mktime(time.strptime("2026-12-05 23:40", "%Y-%m-%d %H:%M")) - time.timezone
    assert m.solar_elevation(midnight, LAT, LON) < -50


def test_sun_share_inputs() -> None:
    now = _at(11)
    assert m.sun_share(now, now + 3600, None, LON) is None
    assert m.sun_share(now, now, LAT, LON) is None
    clear = m.sun_share(now, now + 3600, LAT, LON)                    # no forecast clouds
    cloudy = m.sun_share(now, now + 3600, LAT, LON, [(3600.0, 3.0, 100.0)])
    assert clear and cloudy and cloudy == pytest.approx(clear * 0.25, rel=0.01)
    # a step without cloud keeps the last known one; past the window: the last
    assert m._cloud_at([(1800.0, 3.0, 50.0), (1800.0, 3.0, None)], 0.0, 2000.0) == 50.0
    assert m._cloud_at([(1800.0, 3.0, 50.0)], 0.0, 9000.0) == 50.0


def test_flat_overcast_day_needs_almost_no_trim() -> None:
    now = _at(11)
    r = m.compute(_inp(now), now)
    assert abs(r["raw_k"]) < 0.5 and r["window_h"] == 6.0 and r["heating_system"] == "underfloor"
    assert r["drivers"]["cold_ahead"] == 0 and r["drivers"]["mild_ahead"] == 0


def test_sunny_afternoon_lowers_the_water_ahead() -> None:
    now = _at(8)
    r = m.compute(_inp(now, cloud=0.0), now)
    assert r["drivers"]["sun"] <= -0.75 and r["raw_k"] <= -0.75
    assert r["effective_outdoor_c"] < r["outdoor_ahead_c"] - 1      # sun as warmer outdoor
    assert r["required_lwt_c"] < r["curve_lwt_c"]


def test_cold_clear_night_raises_it_early() -> None:
    now = _at(20)
    r = m.compute(_inp(now, temp=lambda i: 3.0 - 0.8 * i, cloud=0.0), now)
    assert r["drivers"]["cold_ahead"] >= 1.0 and r["drivers"]["sun"] == 0 and r["raw_k"] >= 1.0
    assert r["outdoor_ahead_c"] < r["outdoor_now_c"]


def test_mild_ahead_lowers_and_room_error_adds() -> None:
    now = _at(20)
    r = m.compute(_inp(now, temp=lambda i: 3.0 + 0.8 * i), now)
    assert r["drivers"]["mild_ahead"] <= -1.0
    cold_room = m.compute(_inp(now, room_c=20.6), now)               # 0.4 K cold: +0.8 K
    assert cold_room["drivers"]["room_error"] == 0.8
    assert m.compute(_inp(now, room_c=20.9), now)["drivers"]["room_error"] == 0   # deadband
    assert m.compute(_inp(now, room_c=18.0), now)["drivers"]["room_error"] == 2.0  # capped


def test_comfort_wins_over_the_forecast() -> None:
    now = _at(20)
    r = m.compute(_inp(now, temp=lambda i: 3.0 + 0.8 * i, room_c=20.5), now)   # mild ahead, room cold
    assert r["comfort_override"] is True and r["raw_k"] == r["drivers"]["room_error"] == 1.0


def test_no_heat_demand_and_short_forecast() -> None:
    now = _at(20)
    assert m.compute(_inp(now, outdoor_c=20.0), now)["reason"] == "no_heat_demand"
    short = _inp(now)
    short["weather"]["rows"] = _rows(now, 3.0, n=2)                  # covers 1 h of 6
    assert m.compute(short, now)["reason"] == "no_forecast"


@pytest.mark.parametrize(("over", "reason"), [
    ({"mode": "cooling"}, "cooling"),
    ({"source_stale": True}, "source_stale"),
    ({"fit": {"published": False, "ua_w_k": 200}}, "heat_loss_not_learned"),
    ({"weather": {}}, "no_forecast"),
    ({"curve_advice": "no_data"}, "curve_learning"),
    ({"mode": "dhw"}, "dhw"),
    ({"defrost": True}, "defrost"),
    ({"mode": "defrost"}, "defrost"),
    ({"room_c": None}, "no_room"),
    ({"target_c": "x"}, "no_target"),
    ({"lwt_c": float("nan")}, "no_lwt"),
    ({"outdoor_c": True}, "no_outdoor"),
])
def test_gate_reasons(over: dict[str, Any], reason: str) -> None:
    now = _at(11)
    assert m.gate(_inp(now, **over), now) == reason


def test_stale_forecast() -> None:
    now = _at(11)
    inp = _inp(now)
    inp["weather"]["ok_ts"] = now - 4 * 3600
    assert m.gate(inp, now) == "forecast_stale"


def test_confidence() -> None:
    now = _at(11)
    inp = _inp(now)
    assert m.confidence(inp, {"cloud_pct": 100}) == 1.0
    worse = _inp(now, fit={**FIT, "scatter": True, "solar_w": None}, heating_system=None, lat=None)
    assert m.confidence(worse, {"cloud_pct": None}) == pytest.approx(0.7 * 0.85 * 0.85 * 0.8 * 0.9, abs=0.01)


# ---------- the published state ----------

def _run(st: dict[str, Any], inp: dict[str, Any], now: float) -> bool:
    """One evaluation with the room settled at ``room_c`` (#623: the room
    error is the mean of the last hour, read once 15 min are in)."""
    if isinstance(inp.get("room_c"), (int, float)):
        st["room_hist"] = [[now - i * m.EVAL_S, inp["room_c"]] for i in (3, 2, 1)]
    return m.step(st, inp, now)


def test_room_error_is_the_mean_of_the_last_hour() -> None:
    # #623: one reading does not steer the water: the first 15 min only
    # collect, then the room error is the mean of the readings of the hour
    now = _at(20)
    st = m.new_state()
    assert m.step(st, _inp(now, room_c=21.0), now) and st["reason"] == "collecting_room"
    assert m.view(st)["state"] is None and m.view(st)["reason_unknown"] == "collecting_room"
    for k, room in enumerate((21.0, 21.0, 18.0), start=1):        # a door opens on the last one
        m.step(st, _inp(now, room_c=room), now + k * m.EVAL_S)
    d = st["detail"]
    assert d["room_live_c"] == 18.0 and d["room_window_min"] == 15
    assert d["room_error_k"] == pytest.approx(21.0 - 20.25, abs=0.01)   # mean 20.25, not 18
    # older than an hour drops; a missing reading adds nothing
    st["room_hist"] = [[now - 4000, 10.0], [now - 1000, 21.0]]
    assert m.room_window(st, None, now) is None and st["room_hist"] == []
    assert m.room_window(m.new_state(), None, now) is None


def test_first_value_after_two_passes_then_throttled() -> None:
    now = _at(20)
    inp = _inp(now, temp=lambda i: 3.0 - 0.8 * i)
    st = m.new_state()
    assert _run(st, inp, now) and st["value"] is None and st["passes"] == 1
    assert not _run(st, inp, now + 10)                               # throttled
    assert _run(st, inp, now + m.EVAL_S) and st["value"] == round(st["detail"]["raw_k"])
    v = m.view(st)
    assert v["state"] == st["value"] and v["shadow"] is True and v["reason_unknown"] is None
    assert v["confidence"] == 1.0 and v["drivers"]["cold_ahead"] > 0


def test_one_step_per_change_and_range_clamp() -> None:
    now = _at(20)
    st = m.new_state()
    cold = _inp(now, temp=lambda i: 3.0 - 2.0 * i, room_c=19.0)      # raw far above +3
    for k in range(2):
        _run(st, cold, now + k * m.EVAL_S)
    assert st["value"] == 3                                          # first value: clamped
    mild = _inp(now, temp=lambda i: 3.0 + 2.0 * i, room_c=21.0)
    t = now + 2 * m.EVAL_S
    _run(st, mild, t)
    assert st["value"] == 3                                          # within MIN_CHANGE_S
    _run(st, mild, now + m.MIN_CHANGE_S + m.EVAL_S)
    assert st["value"] == 2                                          # one kelvin at a time


def test_hysteresis_keeps_the_value() -> None:
    now = _at(20)
    st = {**m.new_state(), "value": 1, "value_ts": now - 7200, "passes": 5}
    _run(st, _inp(now, room_c=20.79), now)                           # raw 0.42: rounds to 0
    assert st["detail"]["raw_k"] == pytest.approx(0.42, abs=0.02) and st["value"] == 1
    _run(st, _inp(now), now + m.EVAL_S)                              # raw 0: 1 K away, moves
    assert st["value"] == 0


def test_dhw_holds_then_unknown_and_grace() -> None:
    now = _at(20)
    st = {**m.new_state(), "value": 1, "value_ts": now - 7200, "ok_ts": now}
    _run(st, _inp(now, mode="dhw"), now + m.EVAL_S)
    v = m.view(st)
    assert v["state"] == 1 and v["held_by"] == "dhw"
    _run(st, _inp(now, mode="dhw"), now + m.HOLD_S + m.EVAL_S)
    assert m.view(st)["state"] is None and m.view(st)["reason_unknown"] == "dhw"
    # a stale forecast keeps the value for GRACE_S only
    st = {**m.new_state(), "value": -1, "value_ts": now - 7200, "ok_ts": now}
    _run(st, _inp(now, curve_advice="no_data"), now + m.EVAL_S)
    assert st["value"] == -1 and st["held"] == "curve_learning"
    _run(st, _inp(now, curve_advice="no_data"), now + m.GRACE_S + m.EVAL_S)
    assert st["value"] is None


def test_unknown_without_a_previous_value() -> None:
    now = _at(20)
    for over, reason in (({"mode": "dhw"}, "dhw"), ({"mode": "cooling"}, "cooling"),
                         ({"outdoor_c": 25.0}, "no_heat_demand")):
        st = m.new_state()
        _run(st, _inp(now, **over), now)
        assert m.view(st)["state"] is None and m.view(st)["reason_unknown"] == reason
    st = m.new_state()
    _run(st, _inp(now, outdoor_c=25.0), now)
    assert st["detail"]["reason"] == "no_heat_demand"                  # the parts stay visible


def test_sparse_room_readings_and_long_poll_gaps_restart_collection():
    now = _at(20)
    st = m.new_state()
    for i, room in enumerate((20, None, None, 20, 20)):
        ts = now + i * m.EVAL_S
        assert m.step(st, _inp(ts, room_c=room), ts)
    assert st["value"] is None and st["reason"] == "collecting_room"
    assert st["passes"] == 0
    now += 10 * m.EVAL_S
    for i in range(5):
        ts = now + i * (m.EVAL_S + 15)
        assert m.step(st, _inp(ts, room_c=20), ts)
        if i < 4:
            assert st["value"] is None
        if i == 3:
            assert st["detail"]["room_window_min"] == 15 and st["passes"] == 1
    assert st["value"] == 2
