"""#660: two-point heating curve advice from the house's own days."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import curve_advice as ca
from custom_components.daikin_cycle_ml.engine import curve_2pt as c2
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tools.ingest_db import load

DB = Path(__file__).parent / "fixtures" / "db" / "epra12eav3_20261206.sql.gz"
# prod-1's heat-loss fit (diagnostics 2026-12-08, quoted in #660)
HOUSE = {"ua_w_k": 395.0, "gains_w": 2500.0, "published": True}


def _rows() -> list[dict[str, Any]]:
    conn = load(DB)
    return [{"day": d, "mode": m, "data": json.loads(j), "finalised": bool(f)}
            for d, m, j, f in conn.execute("SELECT day, mode, data_json, finalised FROM daily_stats ORDER BY day")]


def test_prod1_replay_fan_coils() -> None:
    """prod-1 ran an almost flat LWT (~30 °C) that held the room from -2 to 12 °C.
    #1572: the emitter law misses that water by 1.8 K (RMS) and asked 38 / 26;
    the days lead instead: 28 at +15, and at -10 the coldest days' emission
    (0.87 kW/K) with 11 K more to heat: 30.4 + 4.2 / 0.87 + 0.7 = 36."""
    pts = ca.points(_rows())
    assert len(pts) >= 30
    r = c2.advise(pts, house=HOUSE, target_c=21.9, heating_system="fan_coils")
    assert r["reason_unknown"] is None and r["basis"] == "days"
    assert r["fit"]["error_k"] == 1.8 and r["fit"]["days_error_k"] == 0.7
    assert (r["low_lwt_c"], r["high_lwt_c"]) == (36, 28)
    assert r["confidence"]["low"] == "extrapolated"
    assert r["table"]["-10"] > r["table"]["0"] > r["table"]["10"] and r["delta_per_5k"] < 0
    assert sum(r["days_by_band"].values()) == len(pts)


def _passive(n: float, k: float) -> list[dict[str, float]]:
    """Days of a house whose emitters follow Q = k x (water - room)^n."""
    out = []
    for i in range(40):
        t_out = -4.0 + i * 0.4
        q = (HOUSE["ua_w_k"] * (21.5 - t_out) - HOUSE["gains_w"]) / 1000.0
        out.append({"t_out": t_out, "t_in": 21.5, "dt": 4.0, "q_meas": q, "lwt": 21.5 + (q / k) ** (1 / n) + 2.0})
    return out


def test_radiators_flatter_than_fan_coils_on_the_same_data() -> None:
    """Emitters that do follow the law keep the law (#1572: it fits these days)."""
    fc = c2.advise(_passive(1.0, 0.6), house=HOUSE, target_c=21.5, heating_system="fan_coils")
    rad = c2.advise(_passive(1.3, 0.25), house=HOUSE, target_c=21.5, heating_system="radiators")
    assert fc["basis"] == rad["basis"] == "heat_model"
    assert fc["fit"]["n"] == 1.0 and rad["fit"]["n"] == 1.3
    assert fc["fit"]["error_k"] == rad["fit"]["error_k"] == 0.0


def test_measured_basis_gaps_and_current_curve() -> None:
    pts = ca.points(_rows())
    r = c2.advise(pts, house=None, target_c=21.9, heating_system="underfloor", tracking_gap_k=1.0,
                  trim_offset_k=0.5, current={"low_lwt_c": 39, "high_lwt_c": 28})
    assert r["basis"] == "days" and r["reason_unknown"] is None          # #1572: the law does not fit these days
    no_house = c2.advise(_passive(1.1, 0.5), house=None, target_c=21.5, heating_system="underfloor")
    assert no_house["basis"] == "measured"
    assert r["delta_at"] == {"low": r["low_lwt_c"] - 39, "high": r["high_lwt_c"] - 28}
    hot = c2.advise(pts, house=HOUSE, target_c=21.9, heating_system="fan_coils", lwt_range=(20.0, 30.0))
    assert hot["low_lwt_c"] == 30                              # the unit's maximum


def test_default_exponent_below_the_fit_threshold() -> None:
    pts = sorted(ca.points(_rows()), key=lambda p: p["t_out"])[:20]   # fewer than 30 days: n stays
    r = c2.advise(pts, house=HOUSE, target_c=21.9, heating_system="radiators")
    assert r["fit"]["n"] == 1.3


def test_not_enough_days() -> None:
    pts = ca.points(_rows())
    assert c2.advise(pts[:5], house=HOUSE, target_c=22)["reason_unknown"] == "few_days"
    same = [{**p, "t_out": 5.0} for p in pts]
    assert c2.advise(same, house=HOUSE, target_c=22)["reason_unknown"] == "few_days"
    cold_house = [{**p, "lwt": p["t_in"]} for p in pts]        # water no warmer than the room
    assert c2.advise(cold_house, house=HOUSE, target_c=22)["reason_unknown"] == "no_heat"


def test_day_point_filters() -> None:
    good = {"outdoor_mean": 3.0, "indoor_mean": 21.5, "coverage": 1.0, "indoor_drift": 0.2,
            "heat_sh_signed_kwh": 120.0}
    heat = {"lwt_mean": 31.0, "dt_mean": 4.0}
    p = c2.day_point(good, heat)
    assert p == {"t_out": 3.0, "t_in": 21.5, "lwt": 31.0, "dt": 4.0, "q_meas": 5.0}
    assert c2.day_point({**good, "indoor_drift": 2.0}, heat) is None
    assert c2.day_point({**good, "coverage": 0.4}, heat) is None
    assert c2.day_point(good, None) is None
    assert "q_meas" not in c2.day_point({**good, "heat_sh_signed_kwh": None}, heat)
    assert c2._confidence(3.0, [1.0, 2.0, 4.0]) == "measured"
    assert c2._confidence(3.0, [0.0, 9.0]) == "interpolated"
    assert c2._fit_k([], 1.0) is None and c2._line([(1.0, 2.0), (1.0, 3.0)]) == (2.5, 0.0)


async def test_sensor_and_diagnostics(hass: HomeAssistant) -> None:
    entry = await _setup(hass, {"compressor_rps_threshold": 3, "heating_system": "fan_coils", "comfort_min_c": 21.5})
    c = entry.runtime_data
    assert c.curve_2pt["reason_unknown"] == "few_days"          # a new install
    conn = c.db._require()
    for r in _rows():
        await conn.execute("INSERT OR REPLACE INTO daily_stats (day, mode, data_json, checks, finalised, updated_ts) "
                           "VALUES (?, ?, ?, '', ?, 0)", (r["day"], r["mode"], json.dumps(r["data"]), int(r["finalised"])))
    await conn.commit()
    c._heat_loss = HOUSE
    res = await ca.async_refresh(hass, c, now=load_now())
    assert res["reason_unknown"] is None and res["basis"] == "days"
    await c.async_refresh()
    await hass.async_block_till_done()
    st = next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("heating_curve_advice"))
    assert st.attributes["curve_2pt"]["low_lwt_c"] == res["low_lwt_c"]
    from custom_components.daikin_cycle_ml.diagnostics import _curve_2pt_diagnostics
    diag = _curve_2pt_diagnostics(c)
    assert diag is not None and diag["points"][0]["day"]
    assert ca.diagnostics(SimpleNamespace()) is None


def load_now() -> float:
    """Noon of the fixture's last day (its days stay inside the window)."""
    import time
    last = max(r["day"] for r in _rows())
    return time.mktime(time.strptime(last + " 12", "%Y-%m-%d %H"))


async def test_target_from_the_room_setpoint(hass: HomeAssistant) -> None:
    hass.states.async_set("input_number.room_target", "21.0")
    c = SimpleNamespace(options={"room_setpoint_entity": "input_number.room_target"})
    assert ca.target_c(hass, c) == 21.0
    assert ca.target_c(hass, SimpleNamespace(options={"comfort_min_c": 20.5})) == 20.5
    assert ca.target_c(hass, SimpleNamespace(options={})) == 20.0


async def test_hourly_refresh(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    ticks: list[Any] = []
    monkeypatch.setattr(ca, "async_track_time_interval", lambda h, fn, every, **kw: ticks.append(fn) or (lambda: None))
    entry = await _setup(hass)
    entry.runtime_data.curve_2pt = None
    await ticks[0]()
    assert entry.runtime_data.curve_2pt["reason_unknown"] == "few_days"


async def test_setup_without_a_real_database_and_on_error(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
                                                         caplog: pytest.LogCaptureFixture) -> None:
    assert await ca.async_setup_curve_advice(hass, SimpleNamespace(db=None)) is None

    async def boom(hass: HomeAssistant, coordinator: Any) -> Any:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(ca, "async_setup_curve_advice", boom)
    await _setup(hass)
    assert "two-point curve advice not started" in caplog.text


@pytest.mark.parametrize(("seconds", "heat_kwh"), [(23 * 3600, 115.0), (25 * 3600, 125.0)])
def test_measured_curve_points_use_actual_civil_day_duration(seconds, heat_kwh):
    day = "2026-10-25"
    points = ca.points([
        {"day": day, "mode": "all", "finalised": True, "data": {
            "outdoor_mean": 3.0, "indoor_mean": 21.5, "coverage": 1.0,
            "heat_sh_signed_kwh": heat_kwh, "day_len_s": seconds}},
        {"day": day, "mode": "heating", "finalised": True,
         "data": {"lwt_mean": 31.0, "dt_mean": 4.0}},
    ])
    assert points[0]["q_meas"] == pytest.approx(5.0)


@pytest.mark.parametrize("seconds", [None, "86400", True, 0, -3600, float("nan"), float("inf")])
def test_invalid_civil_day_duration_has_no_measured_power(seconds):
    p = c2.day_point({"outdoor_mean": 3.0, "indoor_mean": 21.5, "coverage": 1.0,
                      "heat_sh_signed_kwh": 120.0, "day_len_s": seconds},
                     {"lwt_mean": 31.0, "dt_mean": 4.0})
    assert p is not None and "q_meas" not in p
