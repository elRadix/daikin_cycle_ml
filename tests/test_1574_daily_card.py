"""#1574: the daily card around a change of the scoring rule, on one home's stored runs."""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import sensor as sens
from custom_components.daikin_cycle_ml.coordinator import _compute_daily_summary_recent
from custom_components.daikin_cycle_ml.storage import quality_now, run_lengths
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_daily_summary_native_card import _fixture, _run, _text

FIX = json.loads((Path(__file__).parent / "fixtures/quality_days_1574.json").read_text())
TZ = ZoneInfo("Europe/Amsterdam")
SOLAR = {"ts": 1798031338, "today": {"hp_kwh": 10.33, "green_kwh": 1.286, "green_pct": 12.4}}


async def _recent(tmp_path: Path, runs: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], list[Any]]:
    """The card's day rows, through the real database and its own day table."""
    runs = FIX["runs"] if runs is None else runs
    with patch("custom_components.daikin_cycle_ml.storage.db.time.time", return_value=FIX["now"]):
        db = CycleDB(str(tmp_path / "t.db"), report_tz=TZ)
        await db.async_open()
        await db.async_initialize()
        try:
            conn = db._require()
            for r in runs:
                await conn.execute(f"INSERT INTO cycles ({','.join(r)}) VALUES ({','.join('?' * len(r))})",  # noqa: S608
                                   tuple(r.values()))
            await conn.commit()
            for day in range(14, 24):
                await db.async_rollup_day(f"2026-12-{day}", open_cycle={
                    "start_ts": FIX["open_start"], "mode": "heating"} if day == 23 else None)
            rows = await db.async_daily_summary(days=30)
            await db.async_quality_now(rows, {})
            async with conn.execute("SELECT id, quality_score, quality_version FROM cycles ORDER BY id") as cur:
                stored = [tuple(x) for x in await cur.fetchall()]
            return _compute_daily_summary_recent(rows), stored
        finally:
            await db.async_close()


def _sub(path: Path) -> Path:
    (path / "b").mkdir()
    return path / "b"


def _row(recent: dict[str, Any], day: str, mode: str = "heating") -> dict[str, Any]:
    return next(d for d in recent["days"] if d["day"] == day and d["mode"] == mode)


def test_the_old_rule_reproduces_every_stored_score() -> None:
    """So taking one deduction out is exact, not an estimate."""
    from custom_components.daikin_cycle_ml.engine.quality_scorer import rescore_history
    from custom_components.daikin_cycle_ml.storage import reports
    runs = FIX["runs"]
    again = rescore_history(runs, {}, day_at=lambda ts: reports.local_day(ts, TZ))
    # the first run's pause is unknown here: the run before it is not in the sample
    assert {r["id"]: again[r["id"]] for r in runs[1:]} == {r["id"]: r["quality_score"] for r in runs[1:]}
    now = quality_now.scores_now(runs, {}, TZ)
    by = {r["id"]: r for r in runs}
    changed = {i: (by[i]["quality_score"], s) for i, s in now.items() if s != by[i]["quality_score"]}
    assert changed == {571: (96, 100), 574: (96, 100), 576: (96, 100), 580: (98, 100), 582: (97, 100),
                       586: (90, 95), 589: (98, 100), 591: (92, 99)}
    assert all(by[i]["dT_max"] < 5 and by[i]["mode"] == "heating" for i in changed)


async def test_old_days_get_a_score_under_the_current_rule(tmp_path: Path) -> None:
    recent, stored = await _recent(tmp_path)
    assert stored == [(r["id"], r["quality_score"], r["quality_version"]) for r in FIX["runs"]]  # nothing rewritten
    heat = _row(recent, "2026-12-17")
    assert (heat["quality_avg"], heat["quality_version"], heat["quality_now"]) == (97.5, 2, 99.8)  # 100 100 99 100
    dhw = _row(recent, "2026-12-17", "dhw")
    assert dhw["quality_now"] == dhw["quality_avg"] == 98.0
    assert "quality_now" not in _row(recent, "2026-12-22")  # already the current rule
    # the same runs as the home's own day table
    assert [(_row(recent, d)["cycles"], _row(recent, d)["runs"], _row(recent, d)["dur_min"])
            for d in ("2026-12-18", "2026-12-21", "2026-12-22")] == [(2, 3, 1283.6), (1, 2, 1369.5), (1, 2, 1357.4)]


async def test_whole_runs_on_the_day_they_started(tmp_path: Path) -> None:
    await run_lengths.annotate(None, [])  # no days: no query
    recent, _ = await _recent(tmp_path)
    got = [m for d in reversed(recent["days"]) if d["mode"] == "heating" for m in d["run_mins"]]
    assert got == [round((r["end_ts"] - r["start_ts"]) / 60, 1) for r in FIX["runs"] if r["mode"] == "heating" and not r["is_transient"]]
    assert _row(recent, "2026-12-22")["run_mins"] == [1356.8] and _row(recent, "2026-12-22")["dur_max"] == 694.4
    today = _row(recent, "2026-12-23")
    assert today["part_mins"][0] == 662.4 and today["part_open"] and round(sum(today["part_mins"]), 1) == today["dur_min"]
    for d in recent["days"]:        # the blocks add up to the day (pulses of a minute are not drawn)
        assert abs(sum(d["part_mins"]) - d["dur_min"]) <= 1.2 and len(d["part_mins"]) == d["runs"], d
    assert _row(recent, "2026-12-23")["run_mins"] == []                                    # that day's run is still going
    assert all(len(d["run_mins"]) == d["cycles"] for d in recent["days"])


async def test_a_carried_day_is_converted_too(tmp_path: Path) -> None:
    runs = [{**FIX["runs"][0], "start_ts": 1797300000.0, "end_ts": 1797500000.0, "duration_s": 200000,
             "dT_max": 4.0, "quality_score": 92, "defrost_used": 0, "defrost_s": 0}]
    recent, _ = await _recent(tmp_path, runs)
    row = _row(recent, "2026-12-16")
    assert (row["quality_avg"], row["quality_run"], row["quality_run_version"], row["quality_run_now"]) == (None, 92, 2, 96)
    await quality_now.annotate(None, [], {})  # nothing old: no query
    recent, _ = await _recent(_sub(tmp_path), [{**runs[0], "quality_score": 0}])
    assert "quality_run_now" not in _row(recent, "2026-12-16")


def test_what_cannot_be_known_stays_out() -> None:
    base = {"id": 1, "start_ts": 0.0, "end_ts": 7200.0, "duration_s": 7200, "mode": "heating", "dT_max": 4.0}
    score = lambda **kw: quality_now.scores_now([{**base, "quality_version": 2, **kw}], {})[1]  # noqa: E731
    assert score(quality_score=96) == 100
    assert score(quality_score=70) == 74       # other settings then: only the deduction goes back
    assert score(quality_score=0) is None      # the full deduction is unknown
    assert score(quality_score=None) is None
    assert score(quality_score=90, quality_version=1) is None


async def test_a_day_with_missing_runs_is_not_converted(tmp_path: Path) -> None:
    recent, _ = await _recent(tmp_path)
    rows = [{"day": "2026-12-17", "mode": "heating", "cycles": 5, "quality_version": 2}]
    db = CycleDB(str(tmp_path / "t.db"), report_tz=TZ)
    await db.async_open()
    try:
        await db.async_quality_now(rows, {})
    finally:
        await db.async_close()
    assert "quality_now" not in rows[0]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
async def test_card_shows_the_line_todays_heating_and_the_green_share(tmp_path: Path) -> None:
    recent, _ = await _recent(tmp_path)
    old = {**recent, "days": [{k: v for k, v in d.items() if k not in ("quality_now", "quality_run_now")}
                              for d in recent["days"]]}
    cases = {}
    for name, lang, rows, solar in (("nl", "nl", recent, SOLAR), ("en", "en", recent, {**SOLAR, "ts": SOLAR["ts"] - 86400}),
                                    ("old", "en", old, {}), ("null", "en", recent, {**SOLAR, "today": {"hp_kwh": 0, "green_kwh": 0}})):
        case = _fixture(lang)
        eid = next(e for e, s in case["states"].items() if "totals_by_mode" in s["attributes"])
        case["states"][eid]["attributes"]["days"] = rows["days"]
        today = next(s for s in case["states"].values() if "non_transient_cycles_today" in s["attributes"])
        today["state"], today["attributes"]["non_transient_cycles_today"] = "2", 1
        starts = next(s for e, s in case["states"].items() if "starts_today" in e or "starts_vandaag" in e)
        starts["state"], starts["attributes"]["source"] = "5", "native"
        ref = case["entities"][eid]
        case["states"]["sensor.sun_share"] = {"state": "16.2", "attributes": solar}
        case["entities"]["sensor.sun_share"] = {**ref, "entity_id": "sensor.sun_share", "translation_key": "solar"}
        cur = next(s for e, s in case["states"].items() if e.endswith("current_cycle") or e.endswith("huidige_cyclus"))
        cur["state"], cur["attributes"]["started_at"] = "heating", FIX["open_start"]
        cases[name] = {**case, "now": "2026-12-23T14:40:00+01:00", "ui": {"day": "2026-12-23"}}
    cases["en_day"] = {**cases["en"], "ui": {"day": "2026-12-22"}}
    if os.environ.get("DCML_CARD_CASES"):  # pragma: no cover - for a look at the real card
        Path(os.environ["DCML_CARD_CASES"]).write_text(json.dumps(cases))
    r = _run(cases)["cases"]
    quality = r["nl"]["html"]["quality"]
    assert quality.count('class="qline"') == 1 and len(re.search(r'points="([^"]+)" class="qline"', quality)[1].split()) == 7
    assert round(r["nl"]["stats"]["quality"], 1) == 97.6  # 17 runs
    assert "omgerekend naar de huidige scoreregel" in quality and "gemiddelde 98" in _text(quality)
    # without the conversion: a line per stretch of days under one rule, no shared average
    assert r["old"]["html"]["quality"].count('class="qline"') == 2 and r["old"]["stats"]["quality"] is None
    cycles = _text(r["nl"]["html"]["cycles"])
    assert "1+2" in cycles and "2+1" in cycles and "Verwarming (loopt door)" in cycles and "Licht = loopt door" in cycles
    assert "0+2 × · 12 h 39" in cycles                # day details: today's heating
    duration, text = r["nl"]["html"]["duration"], _text(r["nl"]["html"]["duration"])
    # Prod 1's card said 13h at 12.5 and a longest "segment" of 11 h 47: that run took 22 h 50
    assert "24h" in text and "12h" in text and "13h" not in text and "25h" not in text
    assert "Langste cyclus 22 h 50" in text and "Gem. cyclus 8 h 47" in text and "Loopt nog" in text and "Elk blok is één run" in text
    # one chart: every run part is a block, its duration inside, the day's total above
    assert duration.count('class="chart"') == 1 and duration.count('data-run="live"') == 1 and duration.count('data-run="dhw"') == 7
    inside = [v for v in re.findall(r'class="inbar[^"]*"[^>]*>([^<]+)<', duration)]
    assert inside[-3:] == ["11h02", "1h36", "1h54"] and "23h43" in text
    assert "Whole cycles started this day" in _text(r["en_day"]["html"]["duration"]) and "22 h 37" in _text(r["en_day"]["html"]["duration"])
    today = _text(r["nl"]["html"]["today"])
    assert "Cycli vandaag 1" in today and "Starts vandaag 5 teller van de warmtepomp" in today
    assert "Groen aandeel vandaag 12 % 1,3 van 10,3 kWh" in today
    assert "Green share" not in r["en"]["html"]["today"]  # yesterday's value is not today's
    assert "Green share today — 0.0 of 0.0 kWh" in _text(r["null"]["html"]["today"])


def test_a_pulse_is_no_perfect_run_today() -> None:
    cycles = [{"quality_score": 98, "quality_version": 3, "is_transient": 0},
              {"quality_score": 100, "quality_version": 3, "is_transient": "1"}]
    c = SimpleNamespace(store=SimpleNamespace(cycles_today=lambda _ts: cycles))
    assert sens._compute_quality_today(SimpleNamespace(quality_live=96), c) == 97


async def test_a_busy_database_keeps_the_plain_rows(caplog: pytest.LogCaptureFixture) -> None:
    import sqlite3
    from unittest.mock import AsyncMock, MagicMock

    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator as Coord
    db = MagicMock()
    db.async_daily_summary = AsyncMock(return_value=[{"day": "2026-12-17", "mode": "heating", "cycles": 1, "quality_sum": 90}])
    db.async_quality_now = AsyncMock(side_effect=sqlite3.OperationalError("busy"))
    db.async_runtime_events_by_day = AsyncMock(return_value={})
    fake = SimpleNamespace(db=db, options={}, _report_day=lambda _ts: "2026-12-23")
    await Coord._refresh_daily_summary_recent(fake)
    assert fake._daily_summary_recent["days"][0]["quality_avg"] == 90.0
    assert "current rule unavailable" in caplog.text


async def test_the_25_hour_day_gets_its_hour_back(tmp_path: Path) -> None:
    from custom_components.daikin_cycle_ml.storage import clock_days
    db = CycleDB(str(tmp_path / "t.db"), report_tz=TZ)
    await db.async_open()
    await db.async_initialize()
    try:
        conn = db._require()
        start = 1792879200.0  # 25 October 00:00 local; 25 hours to midnight
        await conn.execute("INSERT INTO cycles (start_ts, end_ts, duration_s, mode, quality_score) "
                           "VALUES (?, ?, 100800, 'heating', 90)", (start, start + 100800))
        await conn.execute("INSERT INTO daily_summary (day, mode, cycles, total_duration_s, updated_ts) "
                           "VALUES ('2026-10-25', 'heating', 1, 86400, 0), ('2026-10-26', 'heating', 0, 1, 0)")
        await conn.commit()
        await db.async_backfill_daily_summary_recent(days=7)
        rows = {r["day"]: r["total_duration_s"] for r in await db.async_daily_summary(days=36500)}
        assert rows == {"2026-10-25": 90000, "2026-10-26": 1}  # only the clock-change day
        assert await clock_days.repair(db) == 0                # once
    finally:
        await db.async_close()
