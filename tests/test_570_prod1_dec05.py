"""#570: prod-1 (EPRA12EAV3, fan coils, 24/7 heating), diagnostics of 2026-12-05
on v1.36.1, replayed.

Fixture: tests/fixtures/diagnostics/epra12eav3_1_36_1_441e207ca5_202612050848.json

Seen in that file:
- every day of expect_last14 carries ``cop_out_of_range`` (fixed in #579);
- the month 2026-11 reads COP 3.91 (the hot water's) against 3461 / 644 kWh
  = 5.37, ``el_per_dd`` 0.259 and verdict "act";
- the degradation sensor excluded 157 of 168 hours and stayed invalid;
- one tick of 36 s, 33 s of it in ``alerts_today``;
- the home profile in entity attributes, past the diagnostics redaction.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine import cop_degradation as cd
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.engine import physics
from custom_components.daikin_cycle_ml.engine import report_compare as rc
from tests.test_c5_coordinator_methods import _bare

FIX = Path(__file__).parent / "fixtures/diagnostics/epra12eav3_1_36_1_441e207ca5_202612050848.json"
DOC = json.loads(FIX.read_text())
REP = DOC["period_reports"]


def _band_t(label: str) -> float:
    lo = -float(label[1:].split("-", 1)[0]) if label.startswith("-") else float(label.split("-", 1)[0])
    return lo + 1.0


def _old_ceiling(t_out: float, lwt: float) -> float | None:
    ideal = physics.carnot_lift_factor(t_out, lwt)
    return ideal * physics.CARNOT_EFFICIENCY_FACTOR * physics.ACCEPT_MARGIN if ideal else None


def test_every_day_was_flagged_in_the_file():
    days = [d for d in REP["expect_last14"] if d.get("el_kwh")]
    assert len(days) == 14
    assert all("cop_out_of_range" in d["checks"]["all"] for d in days)


def test_the_installs_own_band_means_pass_the_day_check():
    """The heating COP of every outdoor band (12 953 samples) against the day
    ceiling: the old one rejected 10 of 12, the per-sample one none (#579)."""
    buckets = DOC["cop_analysis"]["buckets"]
    old_fail = new_fail = 0
    for label, b in buckets.items():
        t = _band_t(label)
        old_fail += b["cop"] > _old_ceiling(t, b["lwt"])
        row = {"el_kwh": 10.0, "th_kwh": 10.0 * b["cop"], "cop": b["cop"], "lwt_mean": b["lwt"],
               "outdoor_run_mean": t, "runtime_s": 80000}
        new_fail += "cop_out_of_range" in pr.check_mode_row(row, 86400)
    assert (old_fail, new_fail) == (10, 0)


# --- whole-day / month COP ------------------------------------------------------

def _day_modes(heat_checks):
    # 12-05 so far (source Stats): heating 3.87 kWh in / 21.2 out, DHW 3.53 / 13.66
    return {
        "heating": {"el_kwh": 3.87, "th_kwh": 21.2, "checks": heat_checks},
        "dhw": {"el_kwh": 3.53, "th_kwh": 13.66, "checks": []},
    }


def test_a_flagged_heating_day_has_no_whole_day_cop():
    el = 3.87 + 3.53
    # before: the valid modes only -> the hot water's 3.87 as "the day"
    assert round(13.66 / 3.53, 2) == 3.87
    assert pr.all_row_cop(_day_modes(["cop_out_of_range"]).values(), el) == {
        "cop": None, "cop_el_kwh": 0.0, "cop_th_kwh": 0.0}
    ok = pr.all_row_cop(_day_modes([]).values(), el)
    assert ok["cop"] == pytest.approx((21.2 + 13.66) / el, abs=0.01)


def test_month_cop_and_el_per_dd_in_the_file():
    m = REP["last_month"]
    assert m["cop"] == 3.91 and round(m["th_kwh"] / m["el_kwh"], 2) == 5.37
    assert m["el_per_dd"] == 0.259 and m["verdict_vs_previous"] == "act"


def test_el_per_dd_divides_by_the_counted_days():
    """Two flagged days and one valid day: the valid day's electricity over
    the valid day's degree days, not over all three."""
    def day(cop_el, dd, checks=()):
        return {"data": {"el_kwh": 20.0, "th_kwh": 100.0, "runtime_s": 86000, "cop_el_kwh": cop_el,
                         "cop_th_kwh": cop_el * 5.0, "degree_days": {"be1515": dd}},
                "checks": list(checks)}
    days = [day(0.0, 12.0, ["cop_out_of_range"]), day(0.0, 11.0, ["cop_out_of_range"]), day(20.0, 10.0)]
    agg = pr.aggregate(days, n_days_in_period=3)
    assert agg["cop_el_kwh"] == 20.0 and agg["degree_days"]["be1515"] == 33.0
    assert agg["degree_days_valid"]["be1515"] == 10.0
    old = round(20.0 / 33.0, 3)                       # 0.606: a third of the real figure
    assert rc.derived({k: v for k, v in agg.items() if k != "degree_days_valid"}, "be1515")["el_per_dd"] == old
    assert rc.derived(agg, "be1515")["el_per_dd"] == 2.0
    none = pr.aggregate(days[:2], n_days_in_period=2)
    assert rc.derived(none, "be1515")["el_per_dd"] is None


# --- degradation: the hours of a 19 h run ---------------------------------------

def _week(start_h: int):
    """7 days of prod-1: one heating run a day of the file's length (68 676 s,
    12-02) with a defrost, four defrosts a day at the file's rate."""
    dur = next(r["duration_max"] for r in DOC["database"]["daily_summary"]
               if r["day"] == "2026-12-02" and r["mode"] == "heating")
    cycles, events, rows = [], set(), []
    for d in range(7):
        h0 = start_h + 24 * d
        cycles.append({"start_ts": h0 * 3600.0, "end_ts": h0 * 3600.0 + dur, "defrost_used": True})
        for k in range(4):
            cd.mark_event_hour(events, (h0 + 3 + 5 * k) * 3600.0 + 1200.0)
        rows += [{"ts_hour": h, "n_samples": 12, "cop_mean": 5.8, "outdoor_mean": 6.0, "lwt_mean": 30.0}
                 for h in range(h0, h0 + 24)]
    return cycles, events, rows


def test_a_long_run_keeps_its_clean_hours():
    cycles, events, rows = _week(500_000)
    old = cd.build_dirty_hours(cycles, whole_run_max_s=float("inf"))
    new = cd.build_dirty_hours(cycles, events)
    hours = {r["ts_hour"] for r in rows}
    assert len(old & hours) == 7 * 20                  # the whole run: 140 of 168
    assert len(new & hours) == 7 * 4                   # the defrost hours only
    pc, pe, prev = _week(500_000 - 168)
    dirty = cd.build_dirty_hours(cycles + pc, events | pe)
    res = cd.analyze_degradation(rows, prev, dirty, now=(500_000 + 168) * 3600.0)
    assert res["excluded_hours_recent"] == 28 and res["valid"] is True
    assert res["week_pct"] == pytest.approx(0.0, abs=0.01)


def test_a_short_run_with_a_defrost_stays_dirty_whole():
    c = [{"start_ts": 3600.0 * 10, "end_ts": 3600.0 * 12.5, "buh_used": True}]
    assert cd.build_dirty_hours(c) == {10, 11, 12}


def test_event_hours_mark_the_recovery_and_trim():
    hours: set[int] = set()
    assert cd.mark_event_hour(hours, 3600.0 * 5 + 3500.0) is True     # 15 min recovery -> hour 6
    assert hours == {5, 6}
    assert cd.mark_event_hour(hours, 3600.0 * 5 + 100.0) is False
    assert cd.trim_event_hours({1, 2, 10_000}, 10_000 * 3600.0) == {10_000}


def test_tick_marks_defrost_and_backup_heater_hours():
    c = _bare()
    c._buh_total_s = 0.0
    c._defrost_prior_s = 0.0
    c._buh_meter_kwh = 0.0
    c._tick_report_acc = lambda attrs, dt, now, **_kw: None
    t = 3600.0 * 1000 + 60.0
    c._tick_buh_and_defrost({"BUH Step1": "OFF", "BUH Step2": "OFF", "Defrost Operation": "OFF"}, t)
    c._tick_buh_and_defrost({"BUH Step1": "OFF", "BUH Step2": "OFF", "Defrost Operation": "ON"}, t + 30)
    assert c._event_hours == {1000} and c._event_hours_dirty is True
    c._tick_buh_and_defrost({"BUH Step1": "ON", "BUH Step2": "OFF", "Defrost Operation": "OFF"},
                            t + 3600)
    assert c._event_hours == {1000, 1001}


class _StateDB:
    def __init__(self, stored):
        self.stored = stored
        self.writes = []

    async def async_get_model_state(self, key):
        return self.stored

    async def async_set_model_state(self, key, value):
        self.writes.append((key, value))


@pytest.mark.asyncio
async def test_event_hours_are_stored_and_restored():
    now = 3600.0 * 500_000
    c = _bare(db=_StateDB([499_999, 1, "x"]))
    c._event_hours = {500_000}
    hours = await c._sync_event_hours(now)
    assert hours == {499_999, 500_000}                 # the stale hour 1 is trimmed
    assert c.db.writes == [("degradation_event_hours", [499_999, 500_000])]
    await c._sync_event_hours(now)
    assert len(c.db.writes) == 1                        # unchanged: not written again


# --- a slow step is bounded and named ------------------------------------------

def test_the_slow_tick_in_the_file():
    t = DOC["coordinator_timing"]
    assert t["tick_duration_ms_max"] > 36000
    assert t["tick_duration_max_phases_ms"]["alerts_today"] > 33000


@pytest.mark.asyncio
async def test_a_late_step_is_timed_for_the_diagnostics(monkeypatch):
    import custom_components.daikin_cycle_ml.coordinator as cm
    from custom_components.daikin_cycle_ml.diagnostics import _coordinator_timing
    monkeypatch.setattr(cm, "REFRESH_TICK_BUDGET_S", 0.01)
    monkeypatch.setattr(cm, "PERSIST_TICK_BUDGET_S", 0.01)
    c = _bare()
    c._persist_task = None

    async def slow():
        await asyncio.sleep(0.06)

    await asyncio.wait_for(c._bounded_refresh("alerts_today", slow()), 0.04)
    c._maybe_persist_accumulators = lambda now: slow()
    await asyncio.wait_for(c._persist_accumulators_bounded(1.0), 0.04)
    await asyncio.sleep(0.1)
    late = _coordinator_timing(c)["late_tasks"]
    assert set(late) == {"alerts_today", "persist_acc"}
    assert late["alerts_today"]["count"] == 1 and late["alerts_today"]["max_s"] >= 0.05
    await c._bounded_refresh("alerts_today", slow())
    await asyncio.sleep(0.1)
    assert c._late_tasks["alerts_today"]["count"] == 2


@pytest.mark.asyncio
async def test_alerts_today_is_bounded_in_the_tick(monkeypatch):
    """The tick's alerts_today read goes through the bounded refresh: a
    database held elsewhere costs the tick the budget, not 33 s."""
    import custom_components.daikin_cycle_ml.coordinator as cm
    monkeypatch.setattr(cm, "REFRESH_TICK_BUDGET_S", 0.02)
    c = _bare()
    gate = asyncio.Event()

    class SlowDB:
        async def async_count_alerts_since(self, ts):
            await gate.wait()
            return 0

        async def async_fetch_alerts_since(self, ts, limit):
            return []

    c.db = SlowDB()
    c._alerts_today_dirty = True
    c._alerts_today_cache_ts = 0.0
    c._alerts_today_cache = {}
    await asyncio.wait_for(c._bounded_refresh("alerts_today", c._refresh_alerts_today(100.0)), 0.2)
    gate.set()
    await asyncio.sleep(0.01)
    assert c._alerts_today_cache["total"] == 0


# --- the home profile stays private --------------------------------------------

def test_profile_values_redacted_in_every_corpus_file():
    from tools.ingest_diagnostics import REDACT_KEYS
    for f in FIX.parent.glob("*.json"):
        def walk(o):
            if isinstance(o, dict):
                for k, v in o.items():
                    assert not (k in REDACT_KEYS and isinstance(v, (int, float))), (f.name, k)
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(json.loads(f.read_text()))


@pytest.mark.asyncio
async def test_diagnostics_redact_the_profile_in_entity_attributes(hass, monkeypatch):
    from unittest.mock import MagicMock
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    import custom_components.daikin_cycle_ml.diagnostics as dg
    attrs = {"kw": 9.0, "installer_calc_w": 7000, "installer_diff_pct": -5.3,
             "profile": {"floor_area_m2": 150, "calc_heat_loss_w": 7000, "home_type": "detached"}}
    monkeypatch.setattr(dg, "_entities_registry", lambda hass, entry: {
        "entries": [{"entity_id": "sensor.daikin_cycle_ml_building_peak_load", "attributes": attrs}]})
    entry = MockConfigEntry(domain="daikin_cycle_ml", entry_id="diag_570", options={"floor_area_m2": 150})
    entry.runtime_data = MagicMock()
    diag = await dg.async_get_config_entry_diagnostics(hass, entry)
    got = diag["entities"]["entries"][0]["attributes"]
    assert got["kw"] == 9.0 and got["profile"]["home_type"] == "detached"
    assert got["installer_calc_w"] == got["installer_diff_pct"] == "**REDACTED**"
    assert got["profile"]["floor_area_m2"] == got["profile"]["calc_heat_loss_w"] == "**REDACTED**"
    assert "150" not in json.dumps(diag["entities"])
