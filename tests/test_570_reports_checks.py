"""#570: healthy days lost their COP to ``cop_out_of_range``.

The day check took Carnot with the lift offsets of the curve advice (#388,
+5 K / -8 K) x 0.65 x 1.05, a third below the per-sample gate (plain Carnot
x 0.65 x 1.05). Install 1 (EPRA12EAV3, fan coils), 2026-11-30 heating:
1.93 kWh in, 11.48 kWh out (5.95) at A2.6/W28.2; every one of its 241
samples passed (min 2.11, max 9.59), the day failed. 13 of 14 days lost
their COP, ``cop_el_kwh`` read 0.0 and ``forecast_error_pct`` stayed null.
"""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.engine import physics
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import reports as store
from tests.test_508_period_reports_engine import _src
from tests.test_508_report_services import _day, _db_with_history


def _old_ceiling(t_out: float, lwt: float) -> float | None:
    """The day ceiling before #570."""
    ideal = physics.carnot_lift_factor(t_out, lwt)
    return ideal * physics.CARNOT_EFFICIENCY_FACTOR * physics.ACCEPT_MARGIN if ideal else None


def _reporter_row() -> dict:
    src = _src(el_kwh=1.93, th_kwh=11.48, hourly={"lwt_mean": 28.2, "flow_mean": 12.7, "outdoor_mean": 2.6},
               samples={})
    return pr.build_mode_row(src, sample_interval_s=300.0)


def test_the_reporters_day_passes_like_its_samples():
    row = _reporter_row()
    assert row["cop"] == pytest.approx(5.95, abs=0.01)
    assert _old_ceiling(2.6, 28.2) == pytest.approx(5.42, abs=0.01)          # failed before
    assert physics.cop_accept_ceiling(2.6, 28.2) == pytest.approx(8.03, abs=0.01)
    assert pr.check_mode_row(row, 86400) == []
    # its highest sample (9.59) stays above the gate: only flagged, as before
    assert physics.classify_cop_sample("heating", 28.2, 2.6, 9.59) == "flag"
    assert physics.classify_cop_sample("heating", 28.2, 2.6, 8.0) == "accept"
    # a day above the per-sample gate is still out of range, and so is no lift
    row["cop"] = 8.2
    assert pr.check_mode_row(row, 86400) == ["cop_out_of_range"]
    assert physics.cop_accept_ceiling(30.0, 28.0) is None


def test_recheck_day_restores_the_cop_and_keeps_other_checks():
    heat = _reporter_row()
    dhw = {**_reporter_row(), "el_kwh": 1.0, "th_kwh": 3.0, "cop": 3.0}
    rows = {
        "heating": {"data": heat, "checks": ["cop_out_of_range", "heat_mismatch"]},
        "dhw": {"data": dhw, "checks": []},
        pr.ALL: {"data": {"el_kwh": 2.93, "th_kwh": 14.48, "cop": 3.0, "cop_el_kwh": 1.0, "cop_th_kwh": 3.0,
                          "coverage": 0.5, "day_len_s": 86400, "duty_pct": 20.0},
                 "checks": ["cop_out_of_range", "heat_mismatch", "low_coverage"]},
    }
    out = pr.recheck_day(rows)
    assert out["heating"][1] == ["heat_mismatch"]          # the cross-check stays
    assert out["dhw"] == (dhw, [])
    data, checks = out[pr.ALL]
    assert checks == ["heat_mismatch", "low_coverage"]
    # heat_mismatch is an energy check: heating stays out of the day COP. Hot
    # water alone carries 1.0 of 2.93 kWh (34 % < ALL_VALID_SHARE 90 %), so
    # the whole-day COP is unknown, not the hot water's 3.0 (#570 prod-1)
    assert data["cop"] is None and data["cop_el_kwh"] == 0.0
    rows["heating"]["checks"] = ["cop_out_of_range"]
    data, checks = pr.recheck_day(rows)[pr.ALL]
    assert checks == ["low_coverage"]
    assert data["cop_el_kwh"] == 2.93 and data["cop"] == pytest.approx(14.48 / 2.93, abs=0.01)
    # a day without an "all" row (only modes) is rechecked too
    assert set(pr.recheck_day({"dhw": {"data": dhw, "checks": ["cop_out_of_range"]}})) == {"dhw"}


async def test_stored_days_are_rechecked_once(tmp_path, monkeypatch, at_noon):
    """Days built and frozen with the old ceiling get their COP back on the
    first build after the update; periods and expectations follow."""
    # Pin all report days and sample timestamps to the same calendar.
    at_noon.move_to("2026-12-13 12:00:00")
    monkeypatch.setattr(pr, "cop_accept_ceiling", _old_ceiling)
    db = await _db_with_history(tmp_path, days=6)
    try:
        conn = db._require()
        # 3.6 a day at A-18/W28: old ceiling 3.43, the per-sample one 4.45
        for n in range(1, 7):
            t0 = int(store.day_start_ts(_day(n)))
            for i in range(12):
                await db.async_insert_cop_sample({"ts": t0 + 10 * 3600 + i * 300, "cop": 3.6, "lwt": 28.2,
                                                  "outdoor": -18.0, "flow_lmin": 14.0, "mode": "heating"})
            assert await db._rebuild_cop_hourly_for_hours([(t0 + 10 * 3600) // 3600]) == 1
        await rb.build_reports(db, today=_day(0), full=True)
        before = {r["day"]: r for r in await store.fetch_days(conn, _day(6), _day(1), pr.ALL)}
        assert set(before) == {_day(n) for n in range(1, 7)}
        assert all("cop_out_of_range" in r["checks"] and r["data"]["cop"] is None for r in before.values())
        assert all(r["finalised"] for r in before.values() if r["day"] <= _day(2))
        state = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        state.pop("checks_v")
        await db.async_set_model_state(rb.REPORTS_STATE_KEY, state)

        monkeypatch.undo()
        out = await rb.build_reports(db, today=_day(0))
        assert out["checks_v"] == pr.CHECKS_VERSION
        after = {r["day"]: r for r in await store.fetch_days(conn, _day(6), _day(1), pr.ALL)}
        for day, r in after.items():
            assert "cop_out_of_range" not in r["checks"], day
            assert r["data"]["cop"] == pytest.approx(3.6) and r["data"]["cop_el_kwh"] == 10.0
            assert "expect" in r["data"]                      # expectations rebuilt
        week = await store.fetch_periods(conn, "week")
        assert any((p["data"] or {}).get("n_days_valid") for p in week)
        # once: a second build finds nothing to recheck
        assert await rb.recheck_stored_days(conn, await db.async_get_model_state(rb.REPORTS_STATE_KEY)) == []
    finally:
        await db.async_close()
