"""#547: prod-1 on v1.36.0 (EPRA12, fan coils): the heat forecast read ~40 % low.

Replay of what the diagnostics of 2026-11-30 show:
- hourly heating COP per outdoor band (cop_analysis buckets, -8 to 16 °C):
  5.3 at 0-2 °C, 5.97 at 4-6 °C, 6.89 at 14-16 °C;
- the meter COP about 8 % below the sample COP (October: 5.54 metered);
- cold days (below 4 °C) whose heating energy failed a check, so the meter
  COP model had no band below 4 °C and carried 5.95 flat to 1 °C;
- recent days whose hot-water row failed a check: the whole day was skipped
  ("checks"), 13 of 14 days.

The old model assumed COP ~5.5-6 at 1 °C and judged almost no day; the
fixed one follows the hourly bands scaled to the meter and judges the
heating side.
"""
from __future__ import annotations

import datetime as dt

import pytest

from custom_components.daikin_cycle_ml.engine import day_expect as de
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import reports as store
from tests.test_508_period_reports_coordinator import _mk_db

TODAY = "2026-11-30"
# prod-1 cop_analysis buckets (band lower edge -> hourly COP)
HOURLY = {-8: 4.9, -6: 4.38, -4: 5.06, -2: 5.04, 0: 5.3, 2: 5.48, 4: 5.97, 6: 6.14, 8: 6.24,
          10: 6.34, 12: 6.53, 14: 6.89}
METER = 0.92                  # meter COP / sample COP
UA, GAINS, T_IN = 447.0, 3229.0, 21.5


def _day(n: int) -> str:
    return (dt.date.fromisoformat(TODAY) - dt.timedelta(days=n)).isoformat()


def _t_out(n: int) -> float:
    # a mild October into a cold late November, like prod-1's season
    return 12.0 - 0.18 * (60 - n) if n > 7 else (0.7, -0.3, 0.6, -0.2, -2.2, 1.9, 3.6)[7 - n]


async def _prod1(tmp_path):
    db = await _mk_db(tmp_path)
    conn = db._require()
    await db.async_create_cop_hourly_v14()
    rows, hours = [], []
    for n in range(60, 0, -1):
        day, t = _day(n), _t_out(n)
        band = int(max(-8, min(14, (t // 2) * 2)))
        cop_h = HOURLY[band]
        heat = max(0.0, UA * (T_IN - t) - GAINS) * 24 / 1000
        el_heat = heat / (cop_h * METER)
        cold = t < 4.0
        heating = {"el_kwh": round(el_heat, 2), "th_kwh": round(heat, 2), "runtime_s": 80000, "outdoor_mean": t}
        dhw = {"el_kwh": 2.6, "th_kwh": 8.0, "runtime_s": 5400}
        all_data = {"el_kwh": round(el_heat + 2.6, 2), "th_kwh": round(heat + 8.0, 2), "outdoor_mean": t,
                    "indoor_mean": T_IN, "indoor_drift": 0.1, "heat_sh_signed_kwh": round(heat, 2),
                    "heat_sh_s": 85000, "heat_off_s": 5400, "day_len_s": 86400, "sun_h": 0.0}
        # the heating energy of the cold days failed a check (no meter band below
        # 4 °C); yesterday's did not, its hot water did
        h_checks = ["power_mismatch"] if cold and n != 1 else []
        d_checks = ["power_mismatch"] if n <= 7 else []
        rows += [(day, "heating", heating, h_checks, True), (day, "dhw", dhw, d_checks, True),
                 (day, pr.ALL, all_data, sorted(set(h_checks + d_checks)), True)]
        start = store.day_start_ts(day)
        hours += [(int(start // 3600) + h, "heating", 10, cop_h, t, 0.0) for h in range(24)]
    await store.upsert_days(conn, rows)
    await conn.executemany(
        "INSERT INTO cop_hourly (ts_hour, mode, n_samples, cop_mean, outdoor_mean, updated_ts) VALUES (?,?,?,?,?,?)",
        hours)
    await conn.commit()
    return db


async def test_cop_follows_the_hourly_bands_scaled_to_the_meter(tmp_path):
    db = await _prod1(tmp_path)
    try:
        models = await rb.expect_models(db._require(), TODAY)
        cop = models["cop"]
        # the meter knows only the warm bands; the cold ones come from the hours
        assert all(cop[k]["src"] == "meter" for k in ("4", "6", "8", "10"))
        assert cop["0"]["src"] == "hourly" and cop["0"]["scale"] == pytest.approx(METER, abs=0.01)
        # at 1.2 °C (prod-1 at midnight): about 5.3 x 0.92, not the 5.95 carried flat before
        assert de.cop_at(cop, 1.2) == pytest.approx(5.3 * METER, abs=0.1)
        old = {k: v for k, v in cop.items() if v["src"] == "meter"}
        assert de.cop_at(old, 1.2) > 5.4                     # what v1.36.0 assumed
    finally:
        await db.async_close()


async def test_recent_days_are_judged_on_heating(tmp_path):
    db = await _prod1(tmp_path)
    try:
        await rb.apply_expect(db._require(), _day(60), TODAY)
        rows = {r["day"]: r["data"]["expect"] for r in await store.fetch_days(db._require(), _day(14), _day(1), pr.ALL)}
        recent = [rows[_day(n)] for n in range(7, 0, -1)]
        # hot water failed on these days, heating did not (cold days with a heating failure stay skipped)
        judged = [e for e in recent if e["reason"] is None]
        assert judged and all(e["el_basis"] == "heating" for e in judged)
        # and the expected electricity now matches what the heat pump used
        for e in judged:
            assert e["el_delta_pct"] == pytest.approx(0.0, abs=6.0), e
        assert rows[_day(1)]["reason"] is None and rows[_day(1)]["cop_expected"] < 5.3
    finally:
        await db.async_close()


def test_combine_cop_edges():
    daily = {"4": {"cop": 5.5, "days": 5}}
    hourly = {"0": {"cop": 5.3, "hours": 30}, "4": {"cop": 6.0, "hours": 30}}
    c = de.combine_cop(daily, hourly)
    assert c["4"] == {"cop": 5.5, "days": 5, "src": "meter"} and c["0"]["cop"] == pytest.approx(5.3 * 5.5 / 6.0, abs=0.01)
    assert de.combine_cop(daily, {}) == {"4": {"cop": 5.5, "days": 5, "src": "meter"}}
    assert de.combine_cop({}, hourly)["0"] == {"cop": 5.3, "hours": 30, "src": "hourly", "scale": 1.0}
    assert "0" not in de.combine_cop(daily, {"0": {"cop": 5.3, "hours": 30}})          # nothing shared: no scale
    assert "0" not in de.combine_cop(daily, {"0": {"cop": 5.3, "hours": 9}, "4": {"cop": 15.0, "hours": 9}})  # odd scale
    assert de.hourly_bands([(1.0, 5.0, 10)] * 5) == {}                                # too few hours
    assert de.hourly_bands([(1.0, 5.0, 10)] * 6 + [(None, 5.0, 1), (1.0, None, 1), (1.0, -1.0, 1)]) == \
        {"0": {"cop": 5.0, "hours": 6}}


async def test_diagnostics_show_the_models_and_why_days_were_skipped(tmp_path):
    """The prod-1 diagnostics had no way to see the COP bands or why a day was
    not judged; both are in the report section now."""
    import time as _time

    from custom_components.daikin_cycle_ml import diagnostics as diag
    from tests.test_508_period_reports_coordinator import _coord
    db = await _prod1(tmp_path)
    try:
        today = _time.strftime("%Y-%m-%d", _time.localtime(_time.time()))
        conn = db._require()
        await rb.apply_expect(conn, _day(60), TODAY)
        # the replay's last days, moved to the last 14 days before now
        rows = await store.fetch_days(conn, _day(7), _day(1))
        shift = (dt.date.fromisoformat(today) - dt.date.fromisoformat(TODAY)).days
        moved = [((dt.date.fromisoformat(r["day"]) + dt.timedelta(days=shift)).isoformat(), r["mode"], r["data"],
                  r["checks"], True) for r in rows]
        await store.upsert_days(conn, moved)
        c = _coord(db)
        c._expect_models = await rb.expect_models(conn, TODAY)
        c._weather = {"entity": "weather.home", "ts": 1.0, "ok_ts": 1.0, "error": None, "rows": [1, 2]}
        out = await diag._reports_summary(c)
        fm = out["forecast_models"]
        assert fm["fit"]["published"] and fm["fit"]["ua_w_k"] == pytest.approx(UA, rel=0.02)
        assert fm["cop_bands"]["0"]["src"] == "hourly" and fm["weather"] == {
            "entity": "weather.home", "ts": 1.0, "ok_ts": 1.0, "error": None}
        last = {d["day"]: d for d in out["expect_last14"]}
        assert len(last) >= 7
        skipped = [d for d in last.values() if d["reason"] == "checks"]
        assert skipped and all("power_mismatch" in d["checks"]["heating"] for d in skipped)
        assert any(d["reason"] is None and d["el_basis"] == "heating" for d in last.values())
        c._expect_models = None
        assert (await diag._reports_summary(c))["forecast_models"] is None
    finally:
        await db.async_close()
