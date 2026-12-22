"""HA dates, including DST and fractional offsets, in the Reports pipeline."""
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from freezegun import freeze_time

from custom_components.daikin_cycle_ml import coordinator as coord_mod
from custom_components.daikin_cycle_ml.const import REPORTS_BACKFILL_MARKER
from custom_components.daikin_cycle_ml.coordinator import _forecast_day
from custom_components.daikin_cycle_ml.storage import report_builder, report_query as query, reports as store
from tests.test_508_period_reports_coordinator import _coord, _mk_db


@pytest.mark.parametrize(("zone", "when"), [
    ("Europe/Brussels", "2026-01-01T23:30:00+00:00"),
    ("Asia/Kolkata", "2026-01-01T18:45:00+00:00"),
    ("UTC", "2026-01-02T00:30:00+00:00"),
])
async def test_energy_report_forecast_and_restart_agree(tmp_path, monkeypatch, zone, when):
    with monkeypatch.context() as mp:
        mp.setenv("TZ", "UTC")
        time.tzset()
        db = await _mk_db(tmp_path)
        try:
            conn = db._require()
            archive = {"el_kwh": 22.0, "th_kwh": 55.0, "day_len_s": 86400}
            await store.upsert_days(conn, [("2026-01-01", "all", archive, [], True)])
            await store.upsert_period(conn, "day", "2026-01-01", "all", "2026-01-01", "2026-01-01", archive, True)
            await conn.commit()

            def coordinator():
                c = _coord(db)
                c.hass = SimpleNamespace(config=SimpleNamespace(time_zone=zone))
                c.detector = SimpleNamespace(state="running")
                c.async_refresh_report_summary = AsyncMock()
                return c

            c = coordinator()
            now = datetime.fromisoformat(when).timestamp()
            with freeze_time(when):
                c._maybe_reset_daily_accumulators(now)
                c._last_energy_tick_ts = now - 30
                c._tick_energy({}, now, "heating", 7200, 3)
                c._outdoor_s = 60.0
                c._outdoor_sum = 300.0
                await c._persist_runtime_acc()
                await c._persist_energy_acc()
                assert c._forecast_totals["el"] == pytest.approx(.06)
                assert _forecast_day(c.hass, now).local.date().isoformat() == "2026-01-02"
                restarted = coordinator()
                assert await restarted._restore_runtime_acc()
                assert await restarted._restore_energy_acc()
                assert restarted._energy_acc["heating"]["el"] == pytest.approx(.06)
                assert restarted._runtime_day_key == "2026-01-02"
                await restarted._persist_energy_acc()
                await restarted.async_build_reports()
            local = await query.get_report(conn, period_type="day", key="2026-01-02", tz=ZoneInfo(zone))
            previous = await query.get_report(conn, period_type="day", key="2026-01-01", tz=ZoneInfo(zone))
            assert local["data"]["el_kwh"] == .06
            assert previous["data"]["el_kwh"] == 22 and previous["data"]["th_kwh"] == 55
        finally:
            await db.async_close()
    time.tzset()


@pytest.mark.parametrize(("zone", "day", "hours"), [
    ("Europe/Brussels", "2026-03-29", 23),
    ("Europe/Brussels", "2026-10-25", 25),
    ("Asia/Kolkata", "2026-01-02", 24),
])
async def test_hour_rows_align_with_ha_midnights(tmp_path, zone, day, hours):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        tz = ZoneInfo(zone)
        start = datetime.fromisoformat(day).replace(tzinfo=tz)
        lo = int(start.timestamp() // 3600)
        await conn.executemany("INSERT INTO cop_hourly (ts_hour, mode, n_samples, cop_mean, updated_ts) VALUES (?, 'heating', 1, 3, 0)",
                               [(h,) for h in range(lo - 1, lo + hours + 2)])
        await conn.commit()
        got = await query.day_hours(conn, day, tz=tz)
        assert len(got) == hours and len({r["ts"] for r in got}) == hours
        assert store.day_length_s(day, tz) == hours * 3600
        assert all(datetime.fromtimestamp(r["ts"], tz).date().isoformat() == day for r in got)
        prev = (start - timedelta(days=1)).date().isoformat()
        next_day = (start + timedelta(days=1)).date().isoformat()
        adjacent = [*await query.day_hours(conn, prev, tz=tz), *await query.day_hours(conn, next_day, tz=tz)]
        assert not {r["ts"] for r in adjacent} & {r["ts"] for r in got}
        if hours == 25:
            assert {r["utc_offset"] for r in got if r["local_time"] == "02:00"} == {"+01:00", "+02:00"}
        if zone == "Asia/Kolkata":
            assert got[0]["local_time"] == "00:30" and got[-1]["local_time"] == "23:30"
    finally:
        await db.async_close()


async def test_cycle_runtime_splits_at_configured_midnight(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        db.report_tz = ZoneInfo("Europe/Brussels")
        start = datetime(2026, 1, 1, 22, 30, tzinfo=UTC).timestamp()
        c = _coord(db)
        c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="Europe/Brussels"))
        c.detector = SimpleNamespace(state="running", snapshot=lambda: {"start_ts": start, "mode": "heating"})
        c._refresh_daily_summary_recent = AsyncMock()
        with freeze_time("2026-01-01T23:30:00+00:00"):
            await c._maybe_rollup_today_live(time.time())
        c._refresh_daily_summary_recent.assert_awaited_once()
        conn = db._require()
        async with conn.execute("SELECT day,total_duration_s FROM daily_summary ORDER BY day") as cursor:
            assert [tuple(r) for r in await cursor.fetchall()] == [("2026-01-01", 1800), ("2026-01-02", 1800)]
    finally:
        await db.async_close()


def test_invalid_report_timezone_preserves_legacy_fallback():
    hass = SimpleNamespace(config=SimpleNamespace(time_zone="Invalid/Timezone"))
    assert store.report_zone(hass) is None


@pytest.mark.parametrize(("zone", "restart_at", "older_day", "completed_day"), [
    ("Europe/Brussels", "2026-01-02T23:20:00+00:00", "2026-01-01", "2026-01-02"),
    ("Europe/Brussels", "2026-03-29T22:20:00+00:00", "2026-03-28", "2026-03-29"),
    ("Asia/Kolkata", "2026-01-02T18:50:00+00:00", "2026-01-01", "2026-01-02"),
])
async def test_startup_catches_up_completed_ha_day_before_host_midnight(
    tmp_path, monkeypatch, zone, restart_at, older_day, completed_day,
):
    """The startup gate and builder must agree when the host still says yesterday."""
    try:
        with monkeypatch.context() as mp:
            mp.setenv("TZ", "UTC")
            time.tzset()
            db = await _mk_db(tmp_path)
            try:
                c = _coord(db)
                c.hass = SimpleNamespace(config=SimpleNamespace(time_zone=zone))
                c.async_refresh_report_summary = AsyncMock()
                conn = db._require()
                archived_day = (datetime.fromisoformat(older_day) - timedelta(days=3)).date().isoformat()
                for day, energy in ((archived_day, 7.0), (older_day, 1.0), (completed_day, 2.0)):
                    await db.async_set_model_state(
                        f"energy_acc.{day}",
                        {"day": day, "heating_el_kwh": energy, "heating_th_kwh": 4.0 * energy},
                    )
                with freeze_time(f"{older_day}T12:00:00+00:00"):
                    assert await c._maybe_backfill_reports() is True
                archive = await store.fetch_days(conn, archived_day, archived_day, "all")
                assert archive[0]["finalised"] and archive[0]["data"]["el_kwh"] == 7.0
                marker = await db.async_get_model_state(REPORTS_BACKFILL_MARKER)
                assert not (await query.get_report(conn, period_type="day", key=completed_day, tz=ZoneInfo(zone)))["found"]

                with freeze_time(restart_at), patch.object(
                    coord_mod._report_builder, "build_reports", wraps=coord_mod._report_builder.build_reports,
                ) as build:
                    assert await c._maybe_backfill_reports() is False
                    build.assert_awaited_once()
                    assert build.call_args.kwargs["full"] is False
                    report = await query.get_report(conn, period_type="day", key=completed_day, tz=ZoneInfo(zone))
                    assert report["data"]["el_kwh"] == 2.0
                    assert await c._maybe_backfill_reports() is False
                    build.assert_awaited_once()
                assert await db.async_get_model_state(REPORTS_BACKFILL_MARKER) == marker
                assert await store.fetch_days(conn, archived_day, archived_day, "all") == archive
            finally:
                await db.async_close()
    finally:
        time.tzset()


async def test_startup_does_not_catch_up_ha_day_still_in_progress(tmp_path, monkeypatch):
    try:
        with monkeypatch.context() as mp:
            mp.setenv("TZ", "UTC")
            time.tzset()
            db = await _mk_db(tmp_path)
            try:
                c = _coord(db)
                c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="America/New_York"))
                c.async_refresh_report_summary = AsyncMock()
                for day in ("2026-01-01", "2026-01-02"):
                    await db.async_set_model_state(
                        f"energy_acc.{day}", {"day": day, "heating_el_kwh": 1.0, "heating_th_kwh": 4.0},
                    )
                with freeze_time("2026-01-01T22:00:00+00:00"):
                    assert await c._maybe_backfill_reports() is True
                # Still Jan 2 in New York, although already Jan 3 on the host.
                with freeze_time("2026-01-03T00:20:00+00:00"), patch.object(
                    coord_mod._report_builder, "build_reports", wraps=coord_mod._report_builder.build_reports,
                ) as build:
                    assert await c._maybe_backfill_reports() is False
                    build.assert_not_awaited()
                    report = await query.get_report(
                        db._require(), period_type="day", key="2026-01-02", tz=ZoneInfo("America/New_York"),
                    )
                    assert not report["found"]
            finally:
                await db.async_close()
    finally:
        time.tzset()


@pytest.mark.parametrize(("day", "today", "seconds"), [
    ("2026-04-05", "2026-04-08", 88_200),
    ("2026-10-04", "2026-10-07", 84_600),
])
async def test_lord_howe_day_reports_are_not_clock_faults(tmp_path, day, today, seconds):
    """Fractional DST days remain fully covered without a spurious clock flag."""
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        tz = ZoneInfo("Australia/Lord_Howe")
        await db.async_set_model_state("runtime_acc." + day, {
            "outdoor_s": seconds, "outdoor_sum": 8 * seconds, "source_fresh_s": seconds,
        })
        await db.async_set_model_state("energy_acc." + day, {"heating_el_kwh": 2, "heating_th_kwh": 8})
        assert store.day_length_s(day, tz) == seconds
        await report_builder.build_reports(db, today=today, tz=tz)
        result = await query.get_report(conn, period_type="day", key=day, include_days=True, tz=tz)
        assert result["data"]["cop"] == 4
        detail, = result["days"]
        assert detail["coverage"] == 1
        assert detail["checks"] == []
        assert detail["day_len_s"] == seconds

        # Older finalised results retain their saved flags, even on a routine refresh.
        await store.set_day_rows(conn, [(day, "all", {
            k: v for k, v in detail.items() if k not in {"day", "checks", "finalised"}
        }, ["clock"])])
        await conn.commit()
        await report_builder.build_reports(db, today=today, tz=tz)
        result = await query.get_report(conn, period_type="day", key=day, include_days=True, tz=tz)
        assert result["days"][0]["finalised"] is True
        assert result["days"][0]["checks"] == ["clock"]
    finally:
        await db.async_close()
