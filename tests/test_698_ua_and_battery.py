"""Regression cases for building data and valid comparisons (#698)."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_FLOW_SENSOR,
    CONF_FLOOR_AREA_M2,
    CONF_HEATING_SYSTEM,
)
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.engine import building_day as bd
from custom_components.daikin_cycle_ml.engine import day_expect as de
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from custom_components.daikin_cycle_ml.storage import building_history as bh
from custom_components.daikin_cycle_ml.storage import reports as rs
from tests.test_495_building_history import _sample
from tests.test_508_period_reports_coordinator import _mk_db


def _day(dt_k=10, power=1350, sun=None):
    row = {"indoor_mean": 20, "outdoor_mean": 20 - dt_k, "heat_sh_s": 86400,
           "heat_sh_signed_kwh": power * 0.024, "indoor_drift": 0}
    if sun is not None:
        row["sun_h"] = sun * 24
    return row


def test_solar_and_internal_gains_stay_nonnegative_after_refit():
    rows = []
    for i in range(20):
        d = 8 + i * 0.8
        sun = 0.14 - i * 0.004 + (i % 3) * 0.008
        rows.append((i, _day(d, 200 * d + 600 - 100 * sun, sun)))
    fit = hl.fit(rows)
    assert fit["published"] and fit["gains_clamped"]
    assert fit["gains_w"] == 0 and fit["solar_w"] is None


def test_collinear_sun_falls_back_only_when_outdoor_spread_is_usable():
    def fit(warm, cold):
        vals = [(warm, .09), (cold, .03)] * 10
        return hl.fit((i, _day(d, 160 * d - 300 - 500 * sun, sun))
                      for i, (d, sun) in enumerate(vals))

    observed = fit(8, 18)
    assert observed["published"] and observed["solar_w"] is None
    assert observed["ua_w_k"] == pytest.approx(163.0)
    assert fit(8, 10)["reason"] == "small_outdoor_spread"


def test_temperature_sources_must_independently_cover_a_day():
    accum = bd.new_acc()
    accum.update(heat_sh_s=86400, heat_sh_kwh=30, indoor_s=30, indoor_sum=600, out_s=30, out_sum=600)
    days = bd.day_fields({"building": accum})
    assert days["outdoor_building_s"] == 30
    row = {**_day(), **days, "outdoor_reference_s": 86400}
    assert hl.day_point(row)[1] == "no_temperature"
    row["indoor_s"] = 86400
    point, why = hl.day_point(row)
    assert why is None and point["t_out"] == 10
    assert hl.day_point({**row, "outdoor_reference_s": 30})[1] == "no_temperature"
    point, why = hl.day_point({**row, "outdoor_building_mean": 7, "outdoor_building_s": 86400})
    assert why is None and point["t_out"] == 7


def test_missing_sun_is_unknown_but_measured_zero_is_known():
    acc = bd.new_acc()
    bd.tick(acc, {}, dt_s=86400, indoor=None, indoor_src=None, sun_elevation=None)
    daily = bd.day_fields({"building": acc})
    solar = {k: daily[k] for k in ("sun_h", "sun_s", "sun_observed_s")}
    assert solar == {"sun_h": None, "sun_s": 0, "sun_observed_s": 0}
    rows = []
    for i in range(20):
        d = 8 + i * 0.8
        if i % 2:
            rows.append((i, _day(d, 160 * d - 600, .065)))
        else:
            rows.append((i, {**_day(d, 160 * d - 200), **solar}))
    assert hl.fit(rows)["solar_w"] is None
    bd.tick(acc, {}, dt_s=86400, indoor=None, indoor_src=None, sun_elevation=-5)
    d = bd.day_fields({"building": acc})
    point, _ = hl.day_point({**_day(), **{k: d[k] for k in solar}})
    assert point["sun"] == 0 and point["sun_known"]
    assert not hl.day_point({**_day(sun=0), "sun_s": 0})[0]["sun_known"]


@pytest.mark.parametrize(("prior", "day", "next_gap", "second_s"), [
    ("2026-11-01", "2026-11-02", 300, 300),
    ("2026-10-25", "2026-10-26", 1500, 600),
])
async def test_rebuilt_history_splits_midnight_and_keeps_gap_cap(tmp_path, monkeypatch, prior, day, next_gap, second_s):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        try:
            with monkeypatch.context() as patched:
                patched.setenv("TZ", "Europe/Brussels")
                time.tzset()
                assert rs.day_length_s(prior) == (90000 if next_gap == 1500 else 86400)
                boundary = rs.day_start_ts(day)
                await _sample(conn, boundary - 300)
                await _sample(conn, boundary + next_gap, mode="dhw")
                by_day = bh._heat_totals(await bh._heat_samples(conn), split=True)
                kw = 5.023
                assert by_day[prior] == {"s": 300, "kwh": pytest.approx(kw * 300 / 3600)}
                assert by_day[day] == {"s": second_s, "kwh": pytest.approx(kw * second_s / 3600)}
        finally:
            time.tzset()
    finally:
        await db.async_close()


def test_unknown_heating_tick_never_drains_or_settles_floor():
    c = SimpleNamespace(detector=SimpleNamespace(state="running"),
                        options={CONF_HEATING_SYSTEM: "underfloor", CONF_FLOOR_AREA_M2: 100},
                        _heat_loss={"published": True, "ua_w_k": 250}, _battery_state={"stored_kwh": .1, "settled": False})
    DaikinCycleMLCoordinator._tick_battery(c, {}, 120, 20, 0)
    assert c._battery_state == {"stored_kwh": .1, "settled": False}
    assert c._battery_view["mode"] == "unknown" and c._battery_view["balance_kw"] is None
    DaikinCycleMLCoordinator._tick_battery(c, {ATTR_FLOW_SENSOR: 0}, 120, 20, 0)
    assert c._battery_state == {"stored_kwh": 0.0, "settled": True}
    assert c._battery_view["mode"] == "off" and c._battery_view["balance_kw"] == -5


@pytest.mark.parametrize(("actual", "baseline", "basis"), [(0, None, "total"), (5, None, "heating"), (5, 5, "total")])
def test_day_compares_only_electricity_with_a_known_baseline(actual, baseline, basis):
    fit = {"published": True, "ua_w_k": 320, "gains_w": 0}
    def mode(**data):
        return {"data": data}
    rows = {"all": mode(indoor_mean=20, outdoor_mean=0, el_kwh=38.4 + actual),
            "heating": mode(el_kwh=38.4), "dhw": mode(el_kwh=actual)}
    cop = {"0.0": {"cop": 4.0, "days": 20}}
    dhw = {} if baseline is None else {"mean": baseline}
    out = de.day_metrics("2026-11-10", rows, fit, cop, dhw, None)
    assert out["el_basis"] == basis
    assert out["el_delta_pct"] == 0
    assert out["el_judged_kwh"] == (38.4 if basis == "heating" else 38.4 + actual)


def test_unidentifiable_constrained_refit_stays_unpublished(monkeypatch):
    # Exercise the guard when a solver cannot return coefficients for the
    # reduced model. Do not retain the nonphysical unconstrained fit.
    fits = iter(([200.0, -600.0], None))
    monkeypatch.setattr(hl, "_solve", lambda *_: next(fits))
    rows = [(i, _day(8 + i, 200 * (8 + i) + 600)) for i in range(20)]
    out = hl.fit(rows)
    assert not out["published"] and out["reason"] == "no_spread"
    assert "gains_w" not in out
