"""#677: weather normalisation, season cache, and the Reports card's hours."""

from __future__ import annotations

import datetime as dt
import shutil
import time

import pytest

from custom_components.daikin_cycle_ml.engine import report_compare as rc
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import report_query as rq
from custom_components.daikin_cycle_ml.storage import reports as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB


@pytest.fixture
async def db(tmp_path):
    instance = CycleDB(str(tmp_path / "report677.db"))
    await instance.async_open()
    await instance.async_initialize()
    try:
        yield instance
    finally:
        await instance.async_close()


def test_shared_weather_mix_does_not_change_matched_cop():
    current = {"coverage_days": 1.0, "cop_bands": {"2": [90, 30, 2], "10": [350, 70, 5]}}
    reference = {"coverage_days": 1.0, "cop_bands": {"2": [210, 70, 5], "10": [150, 30, 2]}}
    result = rc.compare(current, reference, "nl18")
    assert result["metrics"]["cop_matched"] == {
        "cur": 4.0, "ref": 4.0, "delta": 0.0, "delta_pct": 0.0, "bands": ["2", "10"],
    }
    assert rc.compare(reference, current, "nl18")["verdicts"]["cop"] == "good"

    # A real change in one band still affects the comparison.
    degraded = {"2": [60, 30, 2], "10": [350, 70, 5]}
    assert rc.matched_cop(degraded, reference["cop_bands"])["cur"] == 3.5


@pytest.mark.parametrize("value", [0.0, -1.0, float("inf")])
def test_shared_weather_excludes_an_unusable_band(value):
    current = {"2": [90, value, 2], "10": [350, 70, 5]}
    reference = {"2": [210, 70, 5], "10": [150, 30, 2]}
    assert rc.matched_cop(current, reference) is None
    assert rc.matched_cop(reference, current) is None
    assert rc.matched_cop({"2": [float("nan"), 30, 2], "10": current["10"]}, reference) is None


async def test_season_option_rebuilds_historical_and_active_ranges_only(db):
    today = "2025-11-30"
    for day, energy in (("2024-08-03", 17), ("2024-09-10", 3), ("2025-08-03", 7), ("2025-11-29", 2)):
        await db.async_set_model_state("energy_acc." + day, {"heating_el_kwh": energy, "heating_th_kwh": energy * 4})
    await rb.build_reports(db, today=today, season_start_month=8)
    conn = db._require()
    frozen = (await store.fetch_periods(conn, "season", ["2024/25"], mode="all"))[0]
    assert frozen["finalised"] and frozen["data"]["el_kwh"] == 20
    # Retention has removed this source; the saved day still contributes.
    await conn.execute("DELETE FROM model_state WHERE key = ?", ("energy_acc.2024-09-10",))
    await conn.commit()
    nonseasons = {
        kind: (await store.fetch_periods(conn, kind, mode="all"))[0]
        for kind in ("day", "week", "month", "year")
    }

    await rb.build_reports(db, today=today, season_start_month=9)
    active = await rq.get_report(conn, period_type="season", key="2025/26", include_days=True, season_start_month=9)
    assert (active["first_day"], active["last_day"], active["data"]["el_kwh"]) == ("2025-09-01", "2026-08-31", 2)
    assert [d["day"] for d in active["days"]] == ["2025-11-29"]
    assert active["reference"]["key"] == "2024/25"
    assert active["compare"]["metrics"]["el_kwh"]["ref"] == 10.0
    history = await rq.get_report(conn, period_type="season", key="2024/25", include_days=True, season_start_month=9)
    assert history["finalised"] and history["data"]["el_kwh"] == 10.0
    assert (history["first_day"], history["last_day"]) == ("2024-09-01", "2025-08-31")
    assert [d["day"] for d in history["days"]] == ["2024-09-10", "2025-08-03"]
    for kind, original in nonseasons.items():
        assert (await store.fetch_periods(conn, kind, [original["period_key"]], mode="all"))[0] == original
    assert (await db.async_get_model_state(rb.REPORTS_STATE_KEY))["season_start_month"] == 9


@pytest.fixture
def local_zone(monkeypatch):
    with monkeypatch.context() as mp:
        def set_tz(zone):
            mp.setenv("TZ", zone)
            time.tzset()

        yield set_tz
    time.tzset()


def _epoch(iso: str) -> int:
    return int(dt.datetime.fromisoformat(iso).timestamp())


async def _hour(db, start, *, mode="heating", samples=8, outdoor=0, low=-2, high=2, cop=4):
    conn = db._require()
    await conn.execute(
        "INSERT INTO cop_hourly (ts_hour, mode, n_samples, cop_mean, outdoor_mean, outdoor_min, outdoor_max, updated_ts) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 0)", (start // 3600, mode, samples, cop, outdoor, low, high),
    )
    await conn.commit()


@pytest.mark.parametrize(
    ("zone", "day", "stamps", "times", "offsets", "labels"),
    [
        ("Europe/Brussels", "2026-03-29", ["2026-03-29T01:00+01:00", "2026-03-29T03:00+02:00"],
         ["01:00", "03:00"], ["+01:00", "+02:00"], ["01h", "03h"]),
        ("Europe/Brussels", "2026-10-25", ["2026-10-25T02:00+02:00", "2026-10-25T02:00+01:00"],
         ["02:00", "02:00"], ["+02:00", "+01:00"], ["02h (+02:00)", "02h (+01:00)"]),
        ("Asia/Kolkata", "2026-04-04", ["2026-04-04T22:30+05:30", "2026-04-04T23:30+05:30"],
         ["22:30", "23:30"], ["+05:30", "+05:30"], ["22:30", "23:30"]),
    ],
)
async def test_day_hours_and_card_use_local_bucket_starts(db, local_zone, zone, day, stamps, times, offsets, labels):
    local_zone(zone)
    epochs = [_epoch(s) for s in stamps]
    # The boundary can fall in the middle of a UTC bucket. Adjacent dates
    # must neither claim the same bucket nor lose one altogether.
    for ts in epochs:
        await _hour(db, ts)
    for when in (dt.date.fromisoformat(day) - dt.timedelta(days=1), dt.date.fromisoformat(day) + dt.timedelta(days=1)):
        assert await rq.day_hours(db._require(), when.isoformat()) == []

    await rb.build_reports(db, today=day)
    report = await rq.get_report(db._require(), period_type="day", key=day, include_days=True)
    hours = report["hours"]
    assert len(hours) == len(stamps)
    assert [h["ts"] for h in hours] == epochs
    assert [h["local_time"] for h in hours] == times
    assert [h["utc_offset"] for h in hours] == offsets

    if shutil.which("node"):
        from tests.test_508_reports_card import _card_case, _run

        cases = {
            lang: {**_card_case(lang, {"cop": 4.0, "period": day[:7]}), "resp": report, "ui": {"type": "day"}}
            for lang in ("en", "nl", "fr")
        }
        rendered = _run(cases)["cases"]
        for html in rendered.values():
            for panel in ("energy", "temps", "cycling"):
                text = html[panel]
                assert all(label in text for label in labels)
                if day == "2026-03-29":
                    assert "02h" not in text


async def test_all_mode_hour_preserves_extrema(db):
    ts = _epoch("2026-02-02T12:00+00:00")
    await _hour(db, ts)
    await _hour(db, ts, mode="dhw", samples=4, outdoor=7, low=6, high=8, cop=2)
    await _hour(db, ts, mode="cooling", samples=4, outdoor=None, low=None, high=None, cop=None)
    await _hour(db, ts, mode="unknown", samples=0, outdoor=90, low=-99, high=99, cop=10)
    day = time.strftime("%Y-%m-%d", time.localtime(ts))
    (mixed,) = await rq.day_hours(db._require(), day)
    assert (mixed["outdoor_min"], mixed["outdoor_max"]) == (-2.0, 8.0)
    assert (mixed["outdoor_mean"], mixed["cop_mean"]) == (2.33, 3.33)
    (heat,) = await rq.day_hours(db._require(), day, "heating")
    assert (heat["outdoor_min"], heat["outdoor_max"]) == (-2.0, 2.0)
    (cool,) = await rq.day_hours(db._require(), day, "cooling")
    assert (cool["outdoor_min"], cool["outdoor_max"]) == (None, None)


async def test_season_option_rebuilds_saved_days_when_no_raw_sources_remain(db):
    today = "2025-09-10"
    await db.async_set_model_state("energy_acc.2025-08-03", {"heating_el_kwh": 7, "heating_th_kwh": 28})
    await rb.build_reports(db, today=today, season_start_month=9)
    conn = db._require()
    assert await rq.available_keys(conn, "season") == ["2024/25"]
    # Simulate both retention and a pre-#677 build with no season metadata.
    await conn.execute("DELETE FROM model_state WHERE key = 'energy_acc.2025-08-03'")
    state = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
    state.pop("season_start_month")
    await db.async_set_model_state(rb.REPORTS_STATE_KEY, state)
    assert await store.first_source_day(conn) is None

    assert await rb.build_reports(db, today=today, season_start_month=7) == {"days": 0, "periods": 1}
    assert await rq.available_keys(conn, "season") == ["2025/26"]
    (season,) = await store.fetch_periods(conn, "season", mode="all")
    assert (season["first_day"], season["last_day"], season["data"]["el_kwh"]) == ("2025-07-01", "2026-06-30", 7)
    assert await rb.build_reports(db, today=today, season_start_month=7) == {"days": 0, "periods": 0}


@pytest.mark.usefixtures("at_noon")
async def test_current_reports_refresh_the_season_on_entry_reload(db):
    from unittest.mock import AsyncMock

    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator

    day = (dt.date.today() - dt.timedelta(days=4)).isoformat()
    await db.async_set_model_state("energy_acc." + day, {"heating_el_kwh": 7, "heating_th_kwh": 28})
    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.db = db
    c.options = {"season_start_month": 8}
    c.async_refresh_report_summary = AsyncMock()
    assert await c._maybe_backfill_reports() is True
    assert (await store.fetch_periods(db._require(), "season", mode="all"))[0]["first_day"][5:7] == "08"

    # Options reload: no missed nightly build or other migration to trigger a rebuild.
    c.options = {"season_start_month": 9}
    assert await c._maybe_backfill_reports() is False
    (season,) = await store.fetch_periods(db._require(), "season", mode="all")
    assert season["first_day"][5:7] == "09"
    assert season["data"]["el_kwh"] == 7
