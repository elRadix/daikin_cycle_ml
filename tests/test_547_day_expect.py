"""#547 A PR 1: heat loss, expected electricity and a forecast per day.

A simulated house (UA 250 W/K, 200 W gains, sun) with a heat pump whose COP
rises with the outdoor temperature and a hot-water habit per weekday, fed
through the production path: the coordinator's ``energy_acc`` and
``runtime_acc`` (building accumulator) day payloads, then the report build.
Each day is judged with the days before it only.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import math
import random
import time
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.const import REPORTS_BACKFILL_MARKER
from custom_components.daikin_cycle_ml.engine import day_expect as de
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.engine import report_compare as rc
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import report_query as rq
from custom_components.daikin_cycle_ml.storage import reports as store
from tests.test_508_period_reports_coordinator import _coord, _mk_db

UA, GAINS, SOLAR = 250.0, 200.0, 1500.0


def _cop(t_out: float) -> float:
    return 3.2 + 0.08 * t_out


def _day(n: int, today: str) -> str:
    return (dt.date.fromisoformat(today) - dt.timedelta(days=n)).isoformat()


async def _house(db, today: str, days: int = 90, seed: int = 3) -> dict[str, dict[str, float]]:
    """``days`` finished days before ``today``; returns the truth per day."""
    rnd = random.Random(seed)
    truth: dict[str, dict[str, float]] = {}
    for n in range(days, 0, -1):
        day = _day(n, today)
        # a cold spell and a mild spell, so the outdoor spread passes the gate
        t_out = 5.0 + 6.0 * math.sin(n / 9.0) + rnd.uniform(-1.0, 1.0)
        t_in = 20.5 + rnd.uniform(-0.2, 0.2)
        sun = rnd.uniform(0.0, 0.12)
        heat = max(0.0, UA * (t_in - t_out) - GAINS - SOLAR * sun) * 24 / 1000
        el_heat = heat / _cop(t_out)
        dhw_el = 3.0 if dt.date.fromisoformat(day).weekday() == 6 else 2.0
        truth[day] = {"heat": heat, "el": el_heat + dhw_el, "t_out": t_out}
        await db.async_set_model_state(f"energy_acc.{day}", {
            "day": day, "heating_el_kwh": round(el_heat, 3), "heating_th_kwh": round(heat, 3),
            "dhw_el_kwh": dhw_el, "dhw_th_kwh": dhw_el * 2.6})
        await db.async_set_model_state(f"runtime_acc.{day}", {
            "day": day, "outdoor_sum": t_out * 86400, "outdoor_s": 86400.0, "outdoor_min": t_out - 2,
            "outdoor_max": t_out + 2, "source_fresh_s": 86400.0, "buh_total_s": 0.0,
            "building": {"indoor_sum": t_in * 86400, "indoor_s": 86400.0, "indoor_first": t_in, "indoor_last": t_in + 0.1,
                         "indoor_src": "sensor", "heat_sh_kwh": heat, "heat_sh_s": 86000.0, "heat_off_s": 0.0,
                         "sun_h": sun * 24, "sun_s": 40000.0, "out_sum": t_out * 86400, "out_s": 86400.0}})
    return truth


# ---------- pure model ----------

def test_cop_model_bands_and_interpolation():
    rows = [{"data": {"th_kwh": 30.0, "el_kwh": 10.0, "outdoor_run_mean": 1.0}, "checks": []} for _ in range(3)]
    rows += [{"data": {"th_kwh": 40.0, "el_kwh": 10.0, "outdoor_mean": 9.0}, "checks": []} for _ in range(3)]
    rows += [{"data": {"th_kwh": 99.0, "el_kwh": 1.0, "outdoor_run_mean": 1.0}, "checks": ["outlier"]},
             {"data": {"th_kwh": 50.0, "el_kwh": 10.0, "outdoor_run_mean": 5.0}, "checks": []},   # one day: no band
             {"data": {"th_kwh": 0.0, "el_kwh": 0.0, "outdoor_run_mean": 5.0}, "checks": []},
             {"data": {"th_kwh": 5.0, "el_kwh": 1.0}, "checks": []}]
    m = de.cop_model(rows)
    assert m == {"0": {"cop": 3.0, "days": 3}, "8": {"cop": 4.0, "days": 3}}
    assert de.cop_at(m, -5.0) == 3.0 and de.cop_at(m, 20.0) == 4.0          # flat beyond the bands
    assert de.cop_at(m, 5.0) == pytest.approx(3.5)                         # between the centres 1 and 9
    assert de.cop_at({}, 5.0) is None and de.cop_at(m, None) is None


def test_dhw_model_weekday_and_mean():
    m = de.dhw_model({"2026-11-01": 3.0, "2026-11-08": 3.4, "2026-11-02": 2.0})   # two Sundays, one Monday
    assert de.dhw_at(m, 6) == pytest.approx(3.2)
    assert de.dhw_at(m, 0) == pytest.approx(2.8)                           # one Monday: the overall mean
    assert de.dhw_at(de.dhw_model({}), 0) is None


def test_need_and_reasons():
    fit = {"published": True, "ua_w_k": 250.0, "gains_w": 200.0, "solar_w": 0.0, "t_in_mean": 20.0}
    assert de.need_kwh(fit, 20.0, 0.0, 0.0, 86400) == pytest.approx(4800 * 24 / 1000)
    assert de.need_kwh(fit, None, 0.0, 0.0, 86400) == pytest.approx(115.2)   # the fit's indoor
    assert de.need_kwh(fit, 20.0, 30.0, 0.0, 86400) == 0.0                   # summer: no need
    assert de.need_kwh({"published": False, "ua_w_k": 250.0}, 20.0, 0.0, 0.0, 86400) is None
    assert de.need_kwh({**fit, "t_in_mean": None}, None, 0.0, 0.0, 86400) is None

    cop_m = {"0": {"cop": 3.0, "days": 5}}
    dhw_m = de.dhw_model({"2026-11-01": 2.0, "2026-11-02": 2.0})
    base = {"day_len_s": 86400, "indoor_mean": 20.0, "outdoor_mean": 0.0, "el_kwh": 40.4}
    heating = {"data": {"th_kwh": 115.2}, "checks": []}

    def run(modes, fit_=fit, cop=cop_m, prev=None):
        return de.day_metrics("2026-11-03", modes, fit_, cop, dhw_m, prev)
    ok = run({"all": {"data": base, "checks": []}, "heating": heating}, prev={**base, "outdoor_mean": 2.0})
    assert ok["reason"] is None and ok["el_expected_kwh"] == pytest.approx(38.4 + 2.0)
    assert ok["el_delta_kwh"] == 0.0 and ok["heat_delta_pct"] == 0.0
    assert ok["forecast_t_out"] == 2.0 and ok["forecast_el_kwh"] < ok["el_expected_kwh"]   # a milder day before
    assert ok["ua_day_reason"] == "no_temperature" or ok["ua_day_w_k"] is None or ok["ua_day_w_k"] > 0
    cooling = run({"all": {"data": base, "checks": []}, "heating": heating, "cooling": {"data": {"el_kwh": 3.0}}})
    assert cooling["reason"] == "cooling" and cooling["el_expected_kwh"] is None and cooling["forecast_el_kwh"] is None
    # v2: the heating energy decides (the whole-day checks are the union of the modes)
    bad_heat = {"data": {"th_kwh": 115.2}, "checks": ["heat_mismatch"]}
    failed = run({"all": {"data": base, "checks": ["heat_mismatch"]}, "heating": bad_heat})
    assert failed["reason"] == "checks" and failed["el_delta_kwh"] is None and failed["heat_delta_pct"] is None
    assert failed["el_expected_kwh"] is not None
    # hot water failed a check: judged on heating alone (prod-1, 13 of 14 days skipped before)
    heat_el = {"data": {"th_kwh": 115.2, "el_kwh": 40.0}, "checks": []}
    dhw_bad = {"data": {"el_kwh": 0.4}, "checks": ["power_mismatch"]}
    only_heat = run({"all": {"data": base, "checks": ["power_mismatch"]}, "heating": heat_el, "dhw": dhw_bad},
                    prev={**base, "outdoor_mean": 0.0})
    assert only_heat["reason"] is None and only_heat["el_basis"] == "heating"
    assert only_heat["el_expected_judged_kwh"] == pytest.approx(38.4) and only_heat["el_judged_kwh"] == 40.0
    assert only_heat["el_delta_pct"] == pytest.approx(4.2, abs=0.1)
    assert only_heat["forecast_judged_kwh"] == pytest.approx(38.4)
    logged = de.day_metrics("2026-11-03", {"all": {"data": base, "checks": ["power_mismatch"]}, "heating": heat_el,
                                           "dhw": dhw_bad}, fit, cop_m, dhw_m, None, {"el_kwh": 41.0})
    assert logged["forecast_source"] == "weather" and logged["forecast_error_pct"] is None   # a total, not heating
    no_cop = run({"all": {"data": base, "checks": []}, "heating": heating}, cop={})
    assert no_cop["reason"] == "no_cop_history" and no_cop["heat_need_kwh"] is not None
    no_fit = run({"all": {"data": base, "checks": []}}, fit_={"published": False})
    assert no_fit["reason"] == "no_fit" and no_fit["forecast_el_kwh"] is None and no_fit["basis"]["fit_published"] is False
    no_temp = run({"all": {"data": {**base, "outdoor_mean": None}, "checks": []}})
    assert no_temp["reason"] == "no_temperature"
    warm = run({"all": {"data": {**base, "outdoor_mean": 25.0, "el_kwh": 2.0}, "checks": []}}, cop={})
    assert warm["reason"] is None and warm["el_expected_kwh"] == 2.0 and warm["el_delta_pct"] == 0.0


def test_aggregate_empty_and_mixed():
    assert de.aggregate([]) is None
    a = de.aggregate([
        {"ua_day_w_k": 200.0, "ua_day_dt_k": 10.0, "heat_need_kwh": 50.0, "heat_kwh": 55.0, "heat_delta_pct": 10.0,
         "el_expected_kwh": 20.0, "el_kwh": 22.0, "el_delta_kwh": 2.0, "forecast_el_kwh": 20.0, "forecast_error_pct": 10.0},
        {"ua_day_w_k": 300.0, "ua_day_dt_k": 20.0, "heat_need_kwh": 50.0, "heat_kwh": 45.0, "heat_delta_pct": -10.0,
         "el_expected_kwh": 20.0, "el_kwh": 18.0, "el_delta_kwh": -2.0, "forecast_el_kwh": 10.0, "forecast_error_pct": 80.0},
        {"ua_day_w_k": None, "reason": "no_fit"},
    ])
    assert a["ua_w_k"] == pytest.approx((200 * 10 + 300 * 20) / 30, abs=0.1) and a["ua_days"] == 2
    assert a["heat_delta_pct"] == 0.0 and a["el_delta_kwh"] == 0.0 and a["el_days"] == 2
    assert a["forecast_wape_pct"] == pytest.approx(100 * (2 + 8) / 30, abs=0.1) and a["forecast_hit_pct"] == 50.0
    assert de.aggregate([{"ua_day_w_k": None}])["el_expected_kwh"] is None


# ---------- through the report build ----------

async def test_backfill_learns_the_house(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        today = "2026-11-29"
        truth = await _house(db, today)
        state = await rb.build_reports(db, today=today, full=True)
        assert state["expect_v"] == de.EXPECT_VERSION
        conn = db._require()
        rows = {r["day"]: r["data"]["expect"] for r in await store.fetch_days(conn, _day(90, today), _day(1, today), pr.ALL)}
        assert len(rows) == 90
        first = rows[_day(90, today)]
        assert first["reason"] == "no_fit" and first["forecast_el_kwh"] is None    # nothing known before it
        judged = {d: e for d, e in rows.items() if e["reason"] is None}
        assert len(judged) >= 45
        late = [e for d, e in judged.items() if d >= _day(30, today)]
        assert late, "the last month is judged"
        for e in late:
            assert e["ua_day_w_k"] == pytest.approx(UA, rel=0.05)
            assert e["heat_delta_pct"] == pytest.approx(0.0, abs=6.0)
            assert e["el_delta_pct"] == pytest.approx(0.0, abs=8.0)
            assert e["forecast_source"] == "persistence" and e["forecast_error_pct"] is not None
        # the forecast follows yesterday's weather: wrong by the change in outdoor temperature
        d = max(late_d for late_d in judged if late_d >= _day(30, today))
        prev = _day((dt.date.fromisoformat(today) - dt.date.fromisoformat(d)).days + 1, today)
        assert rows[d]["forecast_t_out"] == pytest.approx(truth[prev]["t_out"], abs=0.06)

        # periods: the month carries the expect block, the comparison its metrics
        month = (await rq.get_report(conn, period_type="month", key=_day(5, today)[:7]))["data"]
        assert month["expect"]["el_days"] > 0 and month["expect"]["ua_w_k"] == pytest.approx(UA, rel=0.05)
        assert abs(month["expect"]["el_delta_pct"]) < 5.0
        assert 0.0 < month["expect"]["forecast_wape_pct"] < 40.0
        rep = await rq.get_report(conn, period_type="month", key=_day(5, today)[:7], against="previous")
        assert "el_delta_pct" in rep["compare"]["metrics"] and "ua_w_k" in rep["compare"]["metrics"]
        heating = (await rq.get_report(conn, period_type="month", key=_day(5, today)[:7], mode="heating"))["data"]
        assert heating["expect"] is None                                  # only whole-day rows carry it
        rng = await rq.get_range_report(conn, start=_day(14, today), end=_day(1, today))
        assert rng["data"]["expect"]["el_days"] > 0
        assert rc.derived(month, "nl18")["forecast_wape_pct"] == month["expect"]["forecast_wape_pct"]
    finally:
        await db.async_close()


async def test_a_day_is_judged_by_the_days_before_it(tmp_path):
    """A backfilled day reads as it would have that night: later days never change it."""
    db = await _mk_db(tmp_path)
    try:
        today = "2026-11-29"
        await _house(db, today, days=130)              # longer than the trailing window
        await rb.build_reports(db, today=today, full=True)
        conn = db._require()
        day = _day(20, today)
        old = (await store.fetch_days(conn, _day(1, today), _day(1, today), pr.ALL))[0]["data"]["expect"]
        assert old["basis"]["fit_days"] <= de.WINDOW_D
        before = (await store.fetch_days(conn, day, day, pr.ALL))[0]["data"]["expect"]
        # a much colder house afterwards (the room sensor moved, a door left open)
        later = await store.fetch_days(conn, _day(19, today), _day(1, today))
        await store.set_day_data(conn, [(r["day"], r["mode"], {**r["data"], "th_kwh": (r["data"].get("th_kwh") or 0) * 3})
                                        for r in later])
        await rb.apply_expect(conn, _day(40, today), today)
        assert (await store.fetch_days(conn, day, day, pr.ALL))[0]["data"]["expect"] == before
    finally:
        await db.async_close()


async def test_update_backfills_finalised_days_once(tmp_path):
    """After the update: days frozen by an earlier version get their expect
    block once (state without expect_v), then only the new days."""
    db = await _mk_db(tmp_path)
    try:
        today = "2026-11-29"
        await _house(db, today, days=60)
        await rb.build_reports(db, today=today, full=True)
        conn = db._require()
        rows = await store.fetch_days(conn, _day(60, today), _day(1, today), pr.ALL)
        await store.set_day_data(conn, [(r["day"], pr.ALL, {k: v for k, v in r["data"].items() if k != "expect"})
                                        for r in rows])
        await conn.execute("UPDATE period_reports SET data_json = json_remove(data_json, '$.expect')")
        await conn.commit()
        state = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        await db.async_set_model_state(rb.REPORTS_STATE_KEY, {k: v for k, v in state.items() if k != "expect_v"})
        await rb.build_reports(db, today=today)
        rows = await store.fetch_days(conn, _day(60, today), _day(1, today), pr.ALL)
        assert all("expect" in r["data"] and r["finalised"] for r in rows[:-2])
        month = (await rq.get_report(conn, period_type="month", key=_day(40, today)[:7]))["data"]
        assert month["expect"] is not None
        # next night: only the days just built
        spy_days = await rb.apply_expect(conn, _day(1, today), today)
        assert spy_days == [_day(1, today)]
    finally:
        await db.async_close()


async def test_restart_after_update_runs_the_backfill(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.async_refresh_report_summary = AsyncMock()
        today = time.strftime("%Y-%m-%d", time.localtime(time.time()))
        await _house(db, today, days=5)
        await db.async_set_model_state(REPORTS_BACKFILL_MARKER, {"completed": True})
        await rb.build_reports(db, today=today, full=True)
        state = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        await db.async_set_model_state(rb.REPORTS_STATE_KEY, {k: v for k, v in state.items() if k != "expect_v"})
        assert await c._maybe_backfill_reports() is False
        assert (await db.async_get_model_state(rb.REPORTS_STATE_KEY))["expect_v"] == de.EXPECT_VERSION
    finally:
        await db.async_close()
        await asyncio.sleep(0.05)
