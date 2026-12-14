"""Repair retained cooling verdicts without rebuilding archived measurements."""
from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.engine import day_expect as de
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import report_repairs as repairs
from custom_components.daikin_cycle_ml.storage import reports as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_508_period_reports_coordinator import _mk_db
from tests.test_547_day_expect import _house
from tests.test_605_prod1_db import FIXTURE
from tools import ingest_db

OLD = "2026-03-11"
TODAY = "2026-05-10"
BAD_SCORE = {"v": 3, "reason": "no_fit", "forecast_source": "weather", "forecast_error_pct": 83.3,
             "forecast_el_kwh": 12.0, "forecast_judged_kwh": 12.0, "el_kwh": 22.0,
             "el_judged_kwh": None, "forecast_t_out": 4.0}
ARCHIVE_PERIOD = {"el_kwh": 345.0, "expect": {"forecast_days": 1, "forecast_wape_pct": 83.3,
                    "forecast_bias_pct": 83.3, "forecast_el_kwh": 12.0, "el_days": 9}}


async def _seed(db: CycleDB, day: str = OLD) -> None:
    conn = db._require()
    prior = await store.fetch_days(conn, day, day, pr.ALL)
    data = prior[0]["data"] if prior else {"el_kwh": 22.0, "temperature_tag": "keep"}
    await store.upsert_days(conn, [(day, pr.ALL, data, [], True),
                                  (day, "cooling", {"el_kwh": 10.0, "th_kwh": 30.0}, [], True)])
    await store.set_day_data(conn, [(day, pr.ALL, {**data, "expect": dict(BAD_SCORE)})])
    await db.async_set_model_state(f"forecast_log.{day}", {"el_kwh": 12.0})
    await store.upsert_period(conn, "month", day[:7], pr.ALL, day[:7] + "-01", day[:7] + "-31",
                              ARCHIVE_PERIOD, True, force=True)
    await conn.commit()


async def _expect(db: CycleDB, day: str = OLD) -> dict:
    row, = await store.fetch_days(db._require(), day, day, pr.ALL)
    return row["data"]["expect"]


def test_archived_cooling_needs_explicit_scored_log() -> None:
    for old in (None, {}, {**BAD_SCORE, "reason": []}, {**BAD_SCORE, "reason": "cooling"},
                {**BAD_SCORE, "forecast_source": "persistence"}, {**BAD_SCORE, "forecast_error_pct": None},
                {**BAD_SCORE, "forecast_judged_kwh": 13.0}):
        assert not de.exclude_archived_cooling_forecast(old, {"el_kwh": 10}, {"el_kwh": 12})
    for cooling in ({}, {"el_kwh": 0.09}):
        assert not de.exclude_archived_cooling_forecast(dict(BAD_SCORE), cooling, {"el_kwh": 12})
    assert not de.exclude_archived_cooling_forecast(dict(BAD_SCORE), {"el_kwh": 10}, {})


@pytest.mark.parametrize("with_sources", [True, False])
async def test_upgrade_fixes_old_score_once_without_changing_archived_totals(tmp_path, monkeypatch, with_sources) -> None:
    db = await _mk_db(tmp_path)
    try:
        if with_sources:
            await _house(db, TODAY, days=4)
            await rb.build_reports(db, today=TODAY, full=True)
        await _seed(db)
        conn = db._require()
        await store.upsert_period(conn, "day", OLD, pr.ALL, OLD, OLD,
                                  {"el_kwh": 22.0, "expect": {"forecast_days": 2}}, True, force=True)
        await store.upsert_period(conn, "week", "2026-W11", pr.ALL, "2026-03-09", "2026-03-15",
                                  {"el_kwh": 100.0}, True, force=True)
        await conn.commit()
        state = await db.async_get_model_state(rb.REPORTS_STATE_KEY) or {}
        state.pop(repairs.COOLING_FORECAST_REPAIR_KEY, None)
        await db.async_set_model_state(rb.REPORTS_STATE_KEY, {
            **state, "expect_v": 3, "day_periods": True, "checks_v": pr.CHECKS_VERSION, "season_start_month": 10,
        })
        await rb.build_reports(db, today=TODAY)
        repaired = await _expect(db)
        assert repaired == {**BAD_SCORE, "reason": "cooling", "forecast_error_pct": None,
                            "forecast_el_kwh": None, "forecast_judged_kwh": None}
        assert await db.async_get_model_state(f"forecast_log.{OLD}") == {"el_kwh": 12.0}
        month, = await store.fetch_periods(conn, "month", [OLD[:7]], pr.ALL)
        assert month["data"]["el_kwh"] == 345.0 and month["data"]["expect"]["el_days"] == 9
        assert month["data"]["expect"]["forecast_days"] == 0
        assert month["data"]["expect"]["forecast_wape_pct"] is None
        assert month["finalised"] and month["first_day"] == "2026-03-01"
        daily, = await store.fetch_periods(conn, "day", [OLD], pr.ALL)
        assert daily["data"]["expect"]["forecast_days"] == 2  # evidence of missing scored rows
        week, = await store.fetch_periods(conn, "week", ["2026-W11"], pr.ALL)
        assert week["data"] == {"el_kwh": 100.0}
        assert (await db.async_get_model_state(rb.REPORTS_STATE_KEY))[repairs.COOLING_FORECAST_REPAIR_KEY] is True
        never_again = AsyncMock(side_effect=AssertionError("already repaired"))
        monkeypatch.setattr(repairs, "repair_cooling_forecast_scores", never_again)
        await rb.build_reports(db, today=TODAY)
        assert await _expect(db) == repaired
        never_again.assert_not_awaited()
    finally:
        await db.async_close()


async def test_no_applicable_archive_rows_still_marks_repair_done(tmp_path, monkeypatch) -> None:
    db = await _mk_db(tmp_path)
    try:
        run = AsyncMock(wraps=repairs.repair_cooling_forecast_scores)
        monkeypatch.setattr(repairs, "repair_cooling_forecast_scores", run)
        await rb.build_reports(db, today=TODAY)
        await rb.build_reports(db, today=TODAY)
        run.assert_awaited_once()
        state = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        assert state[repairs.COOLING_FORECAST_REPAIR_KEY] is True
    finally:
        await db.async_close()


async def test_incomplete_archived_evidence_and_failed_period_write(tmp_path, monkeypatch) -> None:
    db = await _mk_db(tmp_path)
    try:
        await _seed(db)
        conn = db._require()
        await conn.execute("UPDATE model_state SET value_json = '[]' WHERE key = ?", (f"forecast_log.{OLD}",))
        await repairs.repair_cooling_forecast_scores(conn, TODAY)
        assert await _expect(db) == BAD_SCORE
        await db.async_set_model_state(f"forecast_log.{OLD}", {"el_kwh": 13.0})
        await repairs.repair_cooling_forecast_scores(conn, TODAY)
        assert await _expect(db) == BAD_SCORE
        await db.async_set_model_state(f"forecast_log.{OLD}", {"el_kwh": 12.0})
        with monkeypatch.context() as mp:
            mp.setattr(store, "upsert_period", AsyncMock(side_effect=OSError("simulated write error")))
            with pytest.raises(OSError, match="simulated write error"):
                await repairs.repair_cooling_forecast_scores(conn, TODAY)
        assert await _expect(db) == BAD_SCORE
        # The repairable day is clear, but another scored day has a missing
        # prediction. Preserve that period aggregate rather than guessing it.
        await store.upsert_days(conn, [("2026-03-12", pr.ALL, {"expect": {"forecast_error_pct": 3.0}}, [], True)])
        await store.upsert_period(conn, "month", "2026-03", pr.ALL, "2026-03-01", "2026-03-31",
                                  {"expect": {"forecast_days": 2}}, True, force=True)
        await repairs.repair_cooling_forecast_scores(conn, TODAY)
        assert (await _expect(db))["forecast_error_pct"] is None
        period, = await store.fetch_periods(conn, "month", ["2026-03"], pr.ALL)
        assert period["data"]["expect"]["forecast_days"] == 2
    finally:
        await db.async_close()


async def test_archived_score_repair_on_copied_repository_database(tmp_path: Path) -> None:
    source_digest = hashlib.sha256(FIXTURE.read_bytes()).digest()
    copied = tmp_path / "copy.db"
    ingest_db.load(FIXTURE, copied).close()
    db = CycleDB(str(copied))
    await db.async_open()
    try:
        conn = db._require()
        original = await store.fetch_days(conn, "2026-09-26", "2026-12-06", pr.ALL)
        day = next(row["day"] for row in original if row["finalised"])
        before = len(await conn.execute_fetchall("SELECT id FROM cycles"))
        # The public heating fixture supplies the archive, not evidence that
        # it cooled. Add a controlled cooling score to one finalized row.
        await _seed(db, day)
        await repairs.repair_cooling_forecast_scores(conn, "2026-12-07")
        assert (await _expect(db, day))["reason"] == "cooling"
        updated = await store.fetch_days(conn, "2026-09-26", "2026-12-06", pr.ALL)
        for old, new in zip(original, updated, strict=True):
            if old["day"] == day:
                assert {k: v for k, v in old["data"].items() if k != "expect"} == {
                    k: v for k, v in new["data"].items() if k != "expect"
                }
            else:
                assert old == new
        assert len(await conn.execute_fetchall("SELECT id FROM cycles")) == before
    finally:
        await db.async_close()
    assert hashlib.sha256(FIXTURE.read_bytes()).digest() == source_digest
