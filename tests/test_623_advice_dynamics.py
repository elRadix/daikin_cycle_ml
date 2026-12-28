"""#623: advice judged on a time frame, never on one reading (HVAC review).

A leaving water below its target is no shortfall while it warms up (the
maintainer's EPRA12: median 14 min, one run in ten an hour, the slowest 170 min to its plateau),
recovers from a defrost, follows a raised target, or sits below it at part
speed (the unit modulates itself). The guard collects the last hour and
judges its settled readings; the curve advice reads the room over an hour
and moves the curve on the room's own error.

- replay of the maintainer's database (R400): the old guard (one live
  reading 15 min into a run) called the unit "behind" in nearly every run;
  the window guard in none, as no run reached the compressor's top speed;
- the window guard (``engine/lwt_tracking.py``) case by case;
- the room override of ``analyze_stooklijn`` (warm room lowers, cold room
  raises only when the water reaches its target);
- the coordinator wiring (settled flags, room mean, attributes).
"""
from __future__ import annotations

import bisect
import sqlite3
import statistics
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.engine import lwt_tracking as lt
from custom_components.daikin_cycle_ml.engine.cop_analyzer import (
    StooklijnAdvies, _room_override, analyze_stooklijn,
)
from tests.test_b13_dynamic_step import _mk_settled
from tools import ingest_db

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "db" / "epra12eav3_20261206.sql.gz"
R1T = "Leaving water temp. before BUH (R1T)"
RPS_TOP = 74.0          # prod-1's model profile (manual rps_max)


# --- 1. replay of the maintainer's database (R400) -----------------------------

@pytest.fixture(scope="module")
def runs() -> list[dict[str, Any]]:
    """Heating runs of at least an hour with compressor speed, as 30 s ticks
    (each stored sample holds until the next, like the live attributes).
    The database has no water target: the run's plateau (median of its
    second half) stands in for it."""
    con = ingest_db.load(FIXTURE)
    con.row_factory = sqlite3.Row
    cyc = con.execute("SELECT start_ts, end_ts, outdoor_temp FROM cycles WHERE mode = 'heating' "
                      "AND duration_s >= 3600 ORDER BY start_ts").fetchall()
    smp = con.execute("SELECT ts, COALESCE(r1t, lwt) AS lwt, rps, buh_active FROM cop_samples "
                      "WHERE mode = 'heating' ORDER BY ts").fetchall()
    ts = [r["ts"] for r in smp]
    out = []
    for c in cyc:
        rows = [r for r in smp[bisect.bisect_left(ts, c["start_ts"]):bisect.bisect_right(ts, c["end_ts"])]
                if r["lwt"] is not None]
        if len(rows) < 6 or sum(r["rps"] is not None for r in rows) < 0.8 * len(rows):
            continue
        sp = statistics.median(r["lwt"] for r in rows[len(rows) // 2:])
        ticks, k, t = [], 0, float(c["start_ts"])
        while t <= c["end_ts"]:
            while k + 1 < len(rows) and rows[k + 1]["ts"] <= t:
                k += 1
            if rows[k]["ts"] <= t:
                ticks.append((t, rows[k]["lwt"], rows[k]["rps"], bool(rows[k]["buh_active"])))
            t += 30.0
        out.append({"start": float(c["start_ts"]), "sp": sp, "out": c["outdoor_temp"], "ticks": ticks})
    return out


def _replay(run: dict[str, Any]) -> tuple[bool, bool, int]:
    """(old guard said behind, window guard said behind, minutes to plateau)."""
    mo, old, new, settle = lt.LwtMotion(), False, False, None
    for t, lwt, rps, buh in run["ticks"]:
        steady = t - run["start"] >= 900 and not buh        # STEADY_RUN_S, no backup heater
        mo.record(t, lwt, run["sp"], rps, lt.settled_at(t, steady=steady, run_start=run["start"], last_defrost=None))
        if settle is None and run["sp"] - lwt <= 1.0:
            settle = round((t - run["start"]) / 60)
        if not steady:
            continue
        # before #623: the live R1T against the target, behind above 1.5 K
        old = old or run["sp"] - lwt > 1.5
        j = mo.judge(t, RPS_TOP)
        new = new or (j.hold is None and j.gap is not None and -j.gap > 1.5)
    return old, new, settle if settle is not None else 9999


def test_replay_one_reading_called_almost_every_run_behind(runs):
    assert len(runs) >= 50
    res = [_replay(r) for r in runs]
    old = sum(o for o, _, _ in res)
    new = sum(n for _, n, _ in res)
    # the old guard: "unit tracking behind" in 59 of 61 runs, in every
    # weather (12 warm, 38 mild, 9 cold); the advice held on a warm-up
    assert old >= 0.9 * len(runs)
    # the window guard: none. prod-1 never ran at its top speed (median 26
    # rps of 74): below its plateau it was warming up or modulating
    assert new == 0
    # minutes to come within 1 K of the plateau: half the runs 14 min or
    # more (the old guard judged from 15 min), one in ten an hour or more,
    # the slowest close to three hours (warm-up after hot water or a cold
    # floor): one reading at 15 min reads that as a shortfall
    settle = sorted(s for _, _, s in res)
    assert settle[len(settle) // 2] >= 14 and settle[int(len(settle) * 0.9)] >= 60 and settle[-1] >= 150


# --- 2. the window guard ---------------------------------------------------------

def _filled(minutes: int, lwt: float = 30.0, sp: float = 32.0, rps: float | None = 70.0,
            settled: bool = True, now: float = 10_000.0, step: float = 30.0) -> lt.LwtMotion:
    mo = lt.LwtMotion()
    n = int(minutes * 60 / step)
    for i in range(n + 1):
        mo.record(now - minutes * 60 + i * step, lwt, sp, rps, settled)
    return mo


def test_collects_30_minutes_of_settled_heating_first():
    now = 10_000.0
    j = _filled(20).judge(now, RPS_TOP)
    assert j.hold == "collecting" and j.collected_s == pytest.approx(1200, abs=30)
    assert _filled(60, settled=False).judge(now, RPS_TOP).hold == "collecting"
    # missed ticks count for at most 2 min each: 6 readings an hour apart are not an hour
    assert _filled(60, step=600).judge(now, RPS_TOP).hold == "collecting"
    assert lt.LwtMotion().judge(now, RPS_TOP).hold == "collecting"


def test_judged_on_the_mean_gap_at_top_speed():
    j = _filled(40).judge(10_000.0, RPS_TOP)
    assert j.hold is None and j.gap == -2.0 and j.rps == 70.0
    assert _filled(40, lwt=33.0).judge(10_000.0, RPS_TOP).gap == 1.0   # above: judged as is
    # unknown readings do not count; the window keeps one hour
    mo = _filled(40)
    mo.record(10_030.0, None, None, None, True)
    assert mo.judge(10_030.0, RPS_TOP).gap == -2.0
    mo.record(20_000.0, 30.0, 32.0, 70.0, True)
    assert len(mo.rows) == 1


def test_part_speed_is_held_back_not_short():
    j = _filled(40, rps=40.0).judge(10_000.0, RPS_TOP)                 # 54 % of 74
    assert j.hold == "held_back" and j.gap == -2.0
    # no top speed known, or no speed readings: judged on the gap
    assert _filled(40, rps=40.0).judge(10_000.0, None).hold is None
    assert _filled(40, rps=None).judge(10_000.0, RPS_TOP).hold is None


def test_rising_water_and_a_raised_target_wait():
    now = 10_000.0
    mo = _filled(40, now=now - 900)
    for i in range(31):                                                # +0.5 K per 10 min
        mo.record(now - 900 + i * 30, 30.0 + i * 30 / 1200, 32.0, 70.0, True)
    assert mo.rise(now) == pytest.approx(0.5, abs=0.01)
    assert mo.judge(now, RPS_TOP).hold == "rising"
    mo = _filled(40, now=now - 600)
    for i in range(21):
        mo.record(now - 600 + i * 30, 30.0, 33.0, 70.0, True)          # target +1 K
    assert mo.step_up(now) == 1.0 and mo.judge(now, RPS_TOP).hold == "target_raised"


def test_settled_readings():
    assert lt.settled_at(5000, steady=True, run_start=0, last_defrost=None)
    assert not lt.settled_at(5000, steady=False, run_start=0, last_defrost=None)
    assert not lt.settled_at(1000, steady=True, run_start=0, last_defrost=None)        # warm-up
    assert not lt.settled_at(5000, steady=True, run_start=0, last_defrost=4500)        # defrost recovery
    assert lt.settled_at(5000, steady=True, run_start=None, last_defrost=3000)
    assert lt.rise_per_10min([(0, 1.0), (10, 1.0), (20, 1.0)]) is None                # too short
    assert lt.rise_per_10min([(0, 1.0), (0, 1.0), (0, 1.0), (400, 1.0)]) == 0.0
    assert lt.rise_per_10min([(5, 1.0)] * 2 + [(5, 2.0)]) is None


def test_time_mean():
    tm = lt.TimeMean()
    tm.record(0.0, 21.0)
    tm.record(600.0, None)
    assert tm.mean(600.0) is None                                      # 10 min only
    tm.record(1800.0, 22.0)
    assert tm.mean(1800.0) is None                                    # the two endpoints don't cover the gap
    tm.record(5621.0, 20.0)                                            # the older evidence ages out
    assert tm.mean(5621.0) is None and len(tm.rows) == 1


# --- 3. the room override of the curve advice -------------------------------------

def _adv(indoor: float, rt: float = 20.5, tracking: Any = 30.0, sp: float = 30.0, hist: float = 30.0,
         settled: bool = True) -> StooklijnAdvies:
    return analyze_stooklijn(_mk_settled(11, hist, 30.0), comfort_min=19.0, indoor_avg=indoor,
                             setpoint_lwt=sp, comfort_max=24.0, rt_setpoint=rt, tracking_lwt=tracking,
                             room_settled=settled)


def test_warm_room_on_a_curve_equal_to_its_history_lowers():
    # before #623: target = history (30 = 30) -> "keep, within deadband"
    # forever, also with the room 1.5 K too warm (about 9 % energy)
    a = _adv(22.0)
    assert a.state == "lower_lwt" and a.reason == "room_above_setpoint"
    assert a.step_c == 3 and a.doel_setpoint == 27.0 and a.besparing_cop_pct == 6.0
    # within 1 K of the setpoint: comfortable, kept
    assert _adv(21.3).state == "keep"
    # one live reading (no settled hour): the old deadband
    assert _adv(22.0, settled=False).reason == "within_deadband"
    # the water below its target does not stop a lower curve for a warm room
    assert _adv(22.0, tracking=27.0).state == "lower_lwt"


def test_cold_room_raises_only_when_the_water_reaches_its_target():
    a = _adv(19.8)                                                     # 0.7 K cold, water on target
    assert a.state == "raise_lwt" and a.reason == "room_below_setpoint" and a.step_c == 1
    # the water not judged (warming up, collecting, held back): wait
    assert _adv(19.8, tracking=None).state == "keep"
    # the water behind its target: a higher target does not help
    b = _adv(19.8, tracking=27.0)
    assert b.state == "keep" and b.reason == "unit_tracking_behind"


def test_room_override_keeps_a_larger_step_and_skips_without_data():
    a = StooklijnAdvies(state="lower_lwt", reason="", step_c=3, huidige_lwt=30.0, err_indoor=-1.2)
    _room_override(a, 21.7, 19.0, 24.0, 30.0)
    assert a.step_c == 3 and a.reason == ""                            # its own step was larger
    a = StooklijnAdvies(state="lower_lwt", reason="", step_c=1, huidige_lwt=30.0, err_indoor=-1.5)
    _room_override(a, 22.0, 19.0, 24.0, 30.0)
    assert a.step_c == 3 and a.reason == "room_above_setpoint"
    for kw in ({"err_indoor": None}, {"huidige_lwt": None}, {"reason": "no_recent_heating"}):
        a = StooklijnAdvies(**{"state": "keep", "huidige_lwt": 30.0, "err_indoor": -2.0, **kw})
        _room_override(a, 22.0, 19.0, 24.0, 30.0)
        assert a.state == "keep"


# --- 4. coordinator wiring ---------------------------------------------------------

def _coord(attrs: dict[str, Any], start: float = 0.0, hass: Any = None, ient: str | None = None):
    c = object.__new__(DaikinCycleMLCoordinator)
    c.detector = SimpleNamespace(snapshot=lambda: {"state": "running", "mode": "heating", "start_ts": start})
    c.data = SimpleNamespace(attrs=attrs)
    c.hass = hass
    c.indoor_temp_entity = ient
    return c


def test_record_marks_settled_readings_and_the_room():
    attrs = {R1T: 30.0, "LW setpoint (main)": 32.0, "INV frequency (rps)": 60,
             "Defrost Operation": "OFF", "Indoor ambient temp. (R1T)": 21.0}
    c = _coord(attrs)
    c._record_lwt_motion(1000.0)                                       # 17 min into the run
    c._record_lwt_motion(4000.0)
    c._last_defrost_end_ts = 3900.0
    c._record_lwt_motion(4100.0)                                       # 3 min after a defrost
    assert [r.settled for r in c._lwt_motion().rows] == [False, True, False]
    assert c._lwt_motion().rows[1].rps == 60.0
    assert [v for _, v in c._room_mean().rows] == [21.0, 21.0, 21.0]


def test_room_from_the_indoor_sensor_of_the_options():
    states = {"sensor.room": SimpleNamespace(state="20.4"), "sensor.gone": SimpleNamespace(state="unavailable")}
    hass = SimpleNamespace(states=SimpleNamespace(get=states.get))
    attrs = {"Indoor ambient temp. (R1T)": 21.0}
    assert _coord(attrs, hass=hass, ient="sensor.room")._room_now(attrs) == 20.4
    assert _coord(attrs, hass=hass, ient="sensor.gone")._room_now(attrs) is None   # #1875: waited for, not replaced
    assert _coord(attrs)._room_now(attrs) == 21.0


def test_tracking_now_for_the_performance_card():
    attrs = {R1T: 30.0, "LW setpoint (main)": 32.0, "INV frequency (rps)": 60, "Defrost Operation": "OFF"}
    c = _coord(attrs)
    assert c.lwt_tracking_now() is None                                # no reading yet
    c._record_lwt_motion(1000.0)
    assert c.lwt_tracking_now() == {"hold": "collecting", "gap_k": None, "collected_min": 0, "rps": None}
