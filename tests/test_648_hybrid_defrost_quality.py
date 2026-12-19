"""#648 (discussion #647): every defrost split a hybrid's run and lowered its quality.

Altherma R Hybrid EVLQ08CV3 on the P1/P2 bridge, no tank, heating 24 h a
day, 25 defrosts a day at 0-2 °C. During a defrost the gas boiler heats the
water; the compressor stops. The boiler-only rule (#218) closed the run
before the defrost hold (#454) was checked. The pieces were merged back
(#131) but their counters stayed (diagnostics: 10 short pauses, 5 good / 5
bad, no cycle stored that day), the day's short-run ratio hit its maximum
and the merged run kept the score of its first piece.
"""
from __future__ import annotations

import html as html_mod
import json
import time
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.coordinator import _compute_daily_summary_recent, score_and_count
from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_daily_summary_native_card import _fixture, _run, _text
from tests.test_v1129_131_pr2_coordinator import _Coord, _Snap

FIXTURE = Path(__file__).parent / "fixtures" / "diagnostics" / "evlq08cv3_1_39_0_a5a9d45bf3_202612072000.json"


def _attrs() -> dict[str, Any]:
    """The reporter's live attributes (P1/P2 bridge, translated)."""
    return dict(json.loads(FIXTURE.read_text())["coordinator"]["attrs_sample"])


def _sample(on: bool, defrost: bool = False) -> dict[str, Any]:
    return {**_attrs(), "Compressor on (P1/P2)": "ON" if on else "OFF",
            "INV frequency (rps)": 58.0 if on else 0.0,
            "Defrost Operation": "ON" if defrost else "OFF"}


def _feed(det: CycleDetector, t: float, n: int, attrs: dict[str, Any], boiler: bool = False) -> tuple[float, list]:
    closed = []
    for _ in range(n):
        t += 30
        rec = det.update(attrs, t, boiler_active=boiler, boiler_heat_active=boiler)
        if rec:
            closed.append(rec)
    return t, closed


def test_boiler_during_defrost_keeps_the_hybrid_run() -> None:
    det = CycleDetector({}, dhw_present=False)
    t, closed = _feed(det, 1_000_000.0, 120, _sample(True))                     # 1 h heating
    for _ in range(3):                                                         # three defrosts
        t, c1 = _feed(det, t, 2, _sample(True, defrost=True))
        t, c2 = _feed(det, t, 6, _sample(False, defrost=True), boiler=True)    # 3 min boiler
        t, c3 = _feed(det, t, 120, _sample(True))
        closed += c1 + c2 + c3
    assert closed == [] and det.state == "running"                             # old code: 3 closes
    rec = det.partial_record(t)
    assert rec["defrost_used"] is True and rec["duration_s"] >= 4 * 3600 - 60


def test_boiler_without_defrost_still_ends_the_run() -> None:
    det = CycleDetector({}, dhw_present=False)
    t, _ = _feed(det, 2_000_000.0, 60, _sample(True))
    _, closed = _feed(det, t, 1, _sample(False), boiler=True)
    assert len(closed) == 1 and det.state == "idle"


# --- the merge: counters taken back, the merged run rescored -----------------

OPTS = {"action_advice_enabled": False}
T0 = 1_796_400_000.0


def _rec(start: float, end: float, **kw: Any) -> dict[str, Any]:
    return {"start_ts": start, "end_ts": end, "duration_s": int(end - start), "mode": "heating",
            "is_transient": 0, "dT_max": 7.2, "dT_avg": 3.0, "rps_max": 58, "rps_avg": 37,
            "outdoor_temp": 1.5, "buh_used": 0, "defrost_used": 1, "defrost_s": 240.0, **kw}


async def _close(c: _Coord, rec: dict[str, Any]) -> None:
    """What the coordinator does when the detector closes a cycle."""
    score_and_count(rec, OPTS, c.store, rec["end_ts"])
    c.store.add_cycle(rec)
    await c._process_new_cycle(rec, _Snap())


@pytest.mark.asyncio
async def test_merge_takes_back_counters_and_rescores(tmp_path: Path) -> None:
    db = CycleDB(str(tmp_path / "t.db"))
    await db.async_initialize()
    try:
        c = _Coord(OPTS, db)
        c.store.daily_reset_if_needed(T0)
        c._maybe_rollup_day = _noop                                     # type: ignore[method-assign]
        c._collect_cycle_averages = _averages                           # type: ignore[method-assign]
        c._process_ml_pipeline = _noop                                  # type: ignore[attr-defined]
        await _close(c, _rec(T0, T0 + 600))                             # 10 min, then a defrost
        first = c.store.last_cycle()
        assert first and first["quality_score"] < 70                    # a short run at close
        await _close(c, _rec(T0 + 660, T0 + 6 * 3600))                  # 60 s later: one run
        cur = await db._require().execute("SELECT duration_s, quality_score FROM cycles")
        rows = [dict(r) for r in await cur.fetchall()]
        await cur.close()
        assert len(rows) == 1 and rows[0]["duration_s"] == 6 * 3600
        # old code: short_offs 1, short_runs 1, bad 2, score of the 10 min piece
        assert c.store.get("short_offs_today") == 0 and c.store.get("short_runs_today") == 0
        assert c.store.get("bad_cycles_today") == 0 and c.store.get("good_cycles_today") == 1
        assert rows[0]["quality_score"] == c.store.last_cycle()["quality_score"] == 100
    finally:
        await db.async_close()


async def _noop(*_a: Any, **_k: Any) -> None:
    return None


async def _averages(*_a: Any, **_k: Any) -> tuple[None, None, None]:
    return None, None, None


# --- a day only a run from an earlier day covered ---------------------------

def _local(day: str, seconds: float) -> float:
    return time.mktime(time.strptime(day, "%Y-%m-%d")) + seconds


# the reporter's daily_summary: a run from 1 Dec 12:14 (42334 s that day) to
# 6 Dec 09:15 (33327 s), then one to 7 Dec 19:42 (the last cycle, 85)
RUN_X = (_local("2026-12-01", 86400 - 42334), _local("2026-12-06", 33327), 52)
RUN_Y = (_local("2026-12-06", 86400 - 52742), _local("2026-12-07", 70943), 85)
DAYS = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07"]


async def _summary(tmp_path: Path) -> list[dict[str, Any]]:
    db = CycleDB(str(tmp_path / "s.db"))
    await db.async_initialize()
    try:
        for start, end, q in (RUN_X, RUN_Y):
            await db.async_insert_cycle(_rec(start, end, quality_score=q))
        for day in DAYS:
            await db.async_rollup_day(day)
        return await db.async_daily_summary(days=36500)
    finally:
        await db.async_close()


@pytest.mark.asyncio
async def test_days_of_a_long_run_carry_its_score(tmp_path: Path) -> None:
    rows = {r["day"]: r for r in await _summary(tmp_path)}
    got = {d: (rows[d]["quality_avg"], rows[d]["quality_run"]) for d in DAYS}
    assert got == {                                   # old code: no quality_run
        "2026-12-01": (52.0, None), "2026-12-02": (None, 52), "2026-12-03": (None, 52),
        "2026-12-04": (None, 52), "2026-12-05": (None, 52), "2026-12-06": (85.0, None),
        "2026-12-07": (None, 85),
    }
    recent = _compute_daily_summary_recent(list(rows.values()))
    by_day = {d["day"]: d for d in recent["days"]}
    assert by_day["2026-12-03"]["quality_run"] == 52 and by_day["2026-12-03"]["quality_avg"] is None
    assert by_day["2026-12-06"]["quality_run"] is None
    assert by_day["2026-12-03"]["quality_run_version"] == 2
    assert by_day["2026-12-06"]["quality_run_version"] is None


CARRIED = {"en": "run from an earlier day", "nl": "run van een eerdere dag",
           "fr": "cycle d'un jour précédent", "it": "ciclo di un giorno precedente", "de": "Takt vom Vortag"}


@pytest.mark.asyncio
async def test_card_shows_the_carried_score_outside_the_average(tmp_path: Path) -> None:
    recent = _compute_daily_summary_recent(await _summary(tmp_path))
    cases = {}
    for lang in CARRIED:
        case = _fixture(lang)
        eid = next(e for e, st in case["states"].items() if "totals_by_mode" in st.get("attributes", {}))
        st = case["states"][eid]
        case["states"] = {**case["states"], eid: {**st, "attributes": {**st["attributes"], "days": recent["days"]}}}
        cases[lang] = {**case, "now": "2026-12-07T20:00:00+01:00", "config": {"window": 7},
                       "ui": {"day": "2026-12-03"}}
    out = _run(cases)
    changelog = Path(__file__).resolve().parents[1] / "dashboard/cards/daikin-daily-summary-card/CHANGELOG.md"
    version = next(line.split("]", 1)[0][4:] for line in changelog.read_text().splitlines() if line.startswith("## ["))
    assert out["version"] == version
    for lang, text in CARRIED.items():
        r = out["cases"][lang]
        q = {d: q for d, q, *_ in r["dayq"]}
        assert q["2026-12-03"] is None and q["2026-12-01"] == 52        # the day keeps no own score
        assert round(r["stats"]["quality"]) == 68                       # (52 + 85) / 2: carried days left out
        html = r["html"]["quality"]
        assert 'stroke-dasharray="2 2"' in html and html.count('stroke-dasharray="2 2"') == 5
        assert text in html_mod.unescape(_text(html))                    # legend + day detail


# --- the boiler's turn is not a short pause ----------------------------------

def test_boiler_close_is_marked() -> None:
    det = CycleDetector({}, dhw_present=False)
    t, _ = _feed(det, 3_000_000.0, 60, _sample(True))
    _, closed = _feed(det, t, 1, _sample(False), boiler=True)
    assert closed[0]["ended_by"] == "boiler"


@pytest.mark.parametrize(("ended_by", "short_offs", "penalty"), [("boiler", 0, 0.0), (None, 1, 16.0)])
def test_pause_after_the_boiler_took_over(ended_by: str | None, short_offs: int, penalty: float) -> None:
    from custom_components.daikin_cycle_ml.storage.store import CycleStore
    store = CycleStore()
    store.daily_reset_if_needed(T0)
    store.add_cycle({**_rec(T0, T0 + 3 * 3600), "ended_by": ended_by})
    rec = _rec(T0 + 3 * 3600 + 240, T0 + 6 * 3600)                     # 4 min later
    score_and_count(rec, OPTS, store, rec["end_ts"])
    assert store.get("short_offs_today") == short_offs                 # old code: 1 for both
    assert rec["quality_penalties"]["short_off"] == penalty


# --- edges -------------------------------------------------------------------

def test_uncount_edges() -> None:
    from custom_components.daikin_cycle_ml.storage.store import CycleStore
    store = CycleStore()
    store.update_last_cycle({"x": 1})                                  # empty: nothing to change
    store.daily_reset_if_needed(T0)
    store.increment("short_offs_today")
    store.add_cycle({"counted": ["short_offs_today", "cycles_total", 3], "counted_day": store.day_key()})
    store.add_cycle({"counted": ["short_offs_today"], "counted_day": "2026-01-01"})   # another day
    store.add_cycle({"counted": "short_offs_today"})                                  # not a list
    assert store.rollback_last_cycles(3) == 3
    assert store.get("short_offs_today") == 0
    store._counters["_day_key"] = 5                                    # type: ignore[assignment]
    assert store.day_key() is None


def test_rescore_merged_without_keeper() -> None:
    from custom_components.daikin_cycle_ml.coordinator import rescore_merged
    score, pen = rescore_merged(None, _rec(T0, T0 + 6 * 3600), OPTS)
    assert score == 100 and pen["short_off"] == 0.0
    score, pen = rescore_merged({"quality_penalties": {"short_off": True, "short_ratio": 8.0}},
                                _rec(T0, T0 + 6 * 3600), OPTS)
    assert (score, pen["short_off"], pen["short_ratio"]) == (92, 0.0, 8.0)


@pytest.mark.asyncio
async def test_rescore_keeper_guards_and_earlier_day(tmp_path: Path) -> None:
    db = CycleDB(str(tmp_path / "g.db"))
    await db.async_initialize()
    try:
        c = _Coord(OPTS, db)
        c.store.daily_reset_if_needed(T0)
        await c._rescore_merged_keeper({"start_ts": T0})               # empty store
        c.store.add_cycle(_rec(T0, T0 + 600))
        await c._rescore_merged_keeper(None)                           # no keeper
        await c._rescore_merged_keeper({"start_ts": T0 + 1})           # another run
        await c._rescore_merged_keeper({"start_ts": T0})               # no id: not from the DB
        cid = await db.async_insert_cycle(_rec(T0, T0 + 6 * 3600, quality_score=40))
        c.store.update_last_cycle({"id": cid, "duration_s": 6 * 3600, "end_ts": T0 + 6 * 3600,
                                   "quality_score": 40})
        keeper = {"start_ts": T0, "counted": ["bad_cycles_today"], "counted_day": "2026-01-01",
                  "quality_penalties": {"short_off": 10.0, "short_ratio": 20.0}}
        await c._rescore_merged_keeper(keeper)                         # an earlier day: ratio kept
        assert c.store.last_cycle()["quality_score"] == 70
        assert c.store.get("bad_cycles_today") == 0 and c.store.get("good_cycles_today") == 0
        # today, still short after the merge: the short run stays counted
        c.store.update_last_cycle({"duration_s": 600, "quality_score": 70})
        c.store.increment("short_runs_today")
        c.store.increment("cycles_today")
        keeper = {"start_ts": T0, "counted": ["short_runs_today", "good_cycles_today"],
                  "counted_day": c.store.day_key(), "quality_penalties": {}}
        await c._rescore_merged_keeper(keeper)
        assert c.store.get("short_runs_today") == 1
        assert c.store.last_cycle()["counted"] == ["short_runs_today", "bad_cycles_today"]
        # unchanged score: nothing moves
        keeper = {**keeper, "counted": ["short_runs_today", "bad_cycles_today"]}
        await c._rescore_merged_keeper(keeper)
        assert c.store.get("bad_cycles_today") == 1
        # a new score whose old category this piece never counted
        c.store.update_last_cycle({"quality_score": 99})
        await c._rescore_merged_keeper({**keeper, "counted": ["short_runs_today"]})
        assert c.store.last_cycle()["counted"] == ["short_runs_today"]
        await c._rescore_merged_keeper({**keeper, "counted": None})
        assert c.store.last_cycle()["counted"] is None
    finally:
        await db.async_close()


@pytest.mark.asyncio
async def test_carried_score_only_from_the_same_mode(tmp_path: Path) -> None:
    db = CycleDB(str(tmp_path / "m.db"))
    await db.async_initialize()
    try:
        start, end, _ = RUN_X
        await db.async_insert_cycle(_rec(start, end, quality_score=52))
        dhw = _local("2026-12-02", -1800)                              # 23:30 -> 00:30, hot water
        await db.async_insert_cycle(_rec(dhw, dhw + 3600, quality_score=90, mode="dhw"))
        for day in DAYS[:3]:
            await db.async_rollup_day(day)
        rows = {(r["day"], r["mode"]): r for r in await db.async_daily_summary(days=36500)}
        assert rows[("2026-12-02", "heating")]["quality_run"] == 52
        assert rows[("2026-12-02", "dhw")]["quality_run"] == 90
    finally:
        await db.async_close()
