"""Beta reports preserve archived metrics and measured solar attribution."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util import dt

from custom_components.daikin_cycle_ml import energy_statistics as es, savings_tracker as sav, solar_tracker as sol
from custom_components.daikin_cycle_ml.engine.solar_share import SOLAR_VERSION
from custom_components.daikin_cycle_ml.storage import reports as rp
from tests.test_508_period_reports_coordinator import _mk_db


@pytest.mark.parametrize("recorded", [1, 30, None])
async def test_savings_refresh_preserves_finalized_base(tmp_path, recorded):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        original = {"el_kwh": 100, "th_kwh": 300, "runtime_h": 50, "n_days_recorded": recorded}
        await rp.upsert_period(conn, "month", "2026-01", "all", "2026-01-01", "2026-01-31",
                               original, True)
        await rp.upsert_days(conn, [("2026-01-31", "all", {
            "el_kwh": 2, "th_kwh": 6, "runtime_s": 3600,
            "solar": _solar(1, 2),
        }, [], True)])
        await conn.commit()
        for _ in range(2):
            await sav._periods(conn, {"2026-01-31"}, "2026-04-15", 8)
            row = (await rp.fetch_periods(conn, "month", ["2026-01"], "all"))[0]
            assert {k: row["data"][k] for k in original} == original
            assert row["first_day"] == "2026-01-01" and row["last_day"] == "2026-01-31"
            if recorded == 1:
                assert row["data"]["solar"]["green_kwh"] == 1
            else:
                assert "solar" not in row["data"]
    finally:
        await db.async_close()


def _solar(green, hp):
    return {"v": SOLAR_VERSION, "green_kwh": green, "hp_kwh": hp}


@pytest.mark.parametrize(("today", "archived", "expected"), [
    ("2026-01-20", False, (7, 10, 2, 70)),
    ("2026-01-20", True, (5, 10, 2, 50)),
    ("2026-02-01", False, (1, 2, 1, 50)),
])
async def test_live_solar_period_pending_yesterday_or_finalized_once(tmp_path, hass, today, archived, expected):
    db = await _mk_db(tmp_path)
    try:
        c = SimpleNamespace(db=db, options={})
        now = datetime.fromisoformat(today + "T12:00:00").replace(tzinfo=dt.get_default_time_zone())
        yesterday = (now.date() - timedelta(days=1)).isoformat()

        async def live(*args, **kwargs):
            return {yesterday: _solar(6, 8), today: _solar(1, 2)}

        meters = {"hp": ["sensor.hp"], "solar": ["sensor.pv"], "import": [], "export": [],
                  "b_in": [], "b_out": []}
        if archived:
            # A finalized block with verified mode and meter identity wins
            # over the live recomputation of the same day.
            block = {**_solar(4, 8), "mode": "proportional", "sources": meters}
            await rp.upsert_days(db._require(), [(yesterday, "all", {"solar": block}, [], True)])
            await db._require().commit()
        with patch.object(sol, "meters", return_value=meters), patch.object(sol, "blocks_for", live):
            out = await sol.async_refresh(hass, c, now=now.timestamp())
        assert tuple(out["month"][k] for k in ("green_kwh", "hp_kwh", "days", "green_pct")) == expected
        assert [d["day"] for d in out["days"]] == [yesterday, today]
    finally:
        await db.async_close()


async def test_export_outage_retries_without_recounting_other_totals(tmp_path, hass):
    db = await _mk_db(tmp_path)
    try:
        day = "2026-01-02"
        start = datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp()
        meter = {"heat_pump": "hp", "solar": ["pv"], "export": ["export"]}
        c = SimpleNamespace(db=db, energy_setup={"lines":{"import_price":{"number":.2}}})
        stats = {"hp": {start - 3600: 0., start: 3.}, "pv": {start: 5.}, "export": {}}
        by_day = {day: {"all": {"data": {"el_kwh": 3}}}}

        async def hourly(*args):
            return stats

        with patch.object(es, "meters", return_value=meter), patch.object(es, "_hourly", hourly):
            assert await es.green_by_day(hass, {**meter, "export": []}, [day], UTC) == {day: 3.}
            first = await es.async_update(hass,c,final=[day],by_day=by_day,blocks={},tz=UTC)
            assert first["green_kwh"] == 0 and first["days_green_kwh"] == 0
            assert first["green_retry"] == [day] and first["days_heat_cost"] == 1
            stats["export"][start] = 4.
            second = await es.async_update(hass,c,final=[day],by_day=by_day,blocks={},tz=UTC)
            assert second["green_kwh"] == 1 and second["days_green_kwh"] == 1
            assert "green_retry" not in second and second["days_heat_cost"] == 1
            assert await es.async_update(hass,c,final=[day],by_day=by_day,blocks={},tz=UTC) == second
    finally:
        await db.async_close()


async def test_partial_pv_retries_after_restart_without_recounting_other_totals(tmp_path, hass):
    db = await _mk_db(tmp_path)
    try:
        day = "2026-01-02"
        start = datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp()
        meter = {"heat_pump": "hp", "solar": ["pv_a", "pv_b"], "export": []}
        c = SimpleNamespace(db=db, energy_setup={"lines":{"import_price":{"number":.2}}})
        stats = {"hp": {start - 3600: 0., start: 4., start + 3600: 0.}, "pv_a": {start: 1.}}
        by_day = {day: {"all": {"data": {"el_kwh": 4}}}}

        async def hourly(*args):
            return stats

        with patch.object(es, "meters", return_value=meter), patch.object(es, "_hourly", hourly):
            first = await es.async_update(hass,c,final=[day],by_day=by_day,blocks={},tz=UTC)
            assert first["green_kwh"] == 0 and first["days_green_kwh"] == 0
            assert first["green_retry"] == [day] and first["days_heat_cost"] == 1
            stats["pv_b"] = {start: 0.}
            assert await es.green_by_day(hass, meter, [day], UTC) == {day: 1.}
            stats["pv_b"][start] = 2.
            await db.async_close()
            db = await _mk_db(tmp_path)
            c = SimpleNamespace(db=db, energy_setup={"lines":{"import_price":{"number":.2}}})
            second = await es.async_update(hass,c,final=[day],by_day=by_day,blocks={},tz=UTC)
            assert second["green_kwh"] == 3 and second["days_green_kwh"] == 1
            assert "green_retry" not in second and second["days_heat_cost"] == 1
            assert await es.async_update(hass,c,final=[day],by_day=by_day,blocks={},tz=UTC) == second
    finally:
        await db.async_close()


async def test_coarse_fractional_midnight_is_not_measured(hass):
    day = "2026-01-02"
    tz = ZoneInfo("Asia/Kolkata")
    midnight = datetime.fromisoformat(day).replace(tzinfo=tz).timestamp()
    bucket = midnight - 1800

    async def hourly(*args):
        return {"hp": {bucket: 2., midnight + 1800: 0.}, "pv": {bucket: 2., midnight + 1800: 0.}}

    with patch.object(es, "_hourly", hourly):
        green = await es.green_by_day(hass, {"heat_pump": "hp", "solar": ["pv"], "export": []},
                                      ["2026-01-01", day], tz)
    assert green == {"2026-01-01": None, day: None}


async def test_savings_attachment_leaves_different_archived_date_bounds(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        original = {"el_kwh": 100, "n_days_recorded": 1}
        await rp.upsert_period(conn, "month", "2026-01", "all", "2026-01-02", "2026-01-31",
                               original, True)
        await rp.upsert_days(conn, [("2026-01-31", "all", {"el_kwh": 2, "solar": _solar(1, 2)}, [], True)])
        await conn.commit()
        await sav._periods(conn, {"2026-01-31"}, "2026-04-15", 8)
        row = (await rp.fetch_periods(conn, "month", ["2026-01"], "all"))[0]
        assert row["first_day"] == "2026-01-02" and row["data"] == original
    finally:
        await db.async_close()
