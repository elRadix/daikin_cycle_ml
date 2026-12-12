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
    """prod-1 ran an almost flat LWT (~30 °C): cool on cold days, warm on
    mild days. The house and emitter fit gives -10 -> 38, +15 -> 26 (±1)."""
    pts = ca.points(_rows())
    assert len(pts) >= 30
    r = c2.advise(pts, house=HOUSE, target_c=21.9, heating_system="fan_coils")
    assert r["reason_unknown"] is None and r["basis"] == "heat_model"
    assert abs(r["low_lwt_c"] - 38) <= 1 and abs(r["high_lwt_c"] - 26) <= 1
    assert r["confidence"]["low"] == "extrapolated"
    assert r["table"]["-10"] > r["table"]["0"] > r["table"]["10"] and r["delta_per_5k"] < 0
    assert sum(r["days_by_band"].values()) == len(pts)


def test_radiators_flatter_than_fan_coils_on_the_same_data() -> None:
    pts = ca.points(_rows())
    fc = c2.advise(pts, house=HOUSE, target_c=21.9, heating_system="fan_coils")
    rad = c2.advise(pts, house=HOUSE, target_c=21.9, heating_system="radiators")
    assert rad["high_lwt_c"] > fc["high_lwt_c"] and rad["fit"]["n"] > fc["fit"]["n"]


def test_measured_basis_gaps_and_current_curve() -> None:
    pts = ca.points(_rows())
    r = c2.advise(pts, house=None, target_c=21.9, heating_system="underfloor", tracking_gap_k=1.0,
                  trim_offset_k=0.5, current={"low_lwt_c": 39, "high_lwt_c": 28})
    assert r["basis"] == "measured" and r["reason_unknown"] is None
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
    assert res["reason_unknown"] is None and res["basis"] == "heat_model"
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
