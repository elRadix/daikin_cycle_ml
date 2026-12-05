"""#583: two gaps seen in a reported install (ERGA08EVH7 + EHBH08EF6V, 3 Dec
diagnostics in the corpus, v1.36.1).

- The expected-against-actual blocks of 19-29 Nov kept "no_fit" /
  "no_temperature" (t_in None) although those days had a room temperature
  from the statistics and the heat-loss fit used them: at the first start the
  reports are built before the building values are rebuilt and the room is
  filled, and nothing built the expectations again.
- 30 Nov, the day before the update, had no room and no space heat: it was
  rebuilt from history while still open, then its nightly build took the
  empty accumulator of that day and the one-time rebuild never came back.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.daikin_cycle_ml import coordinator as co
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.storage import building_history as bh
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import reports as store
from tests.test_495_room_statistics import _hours
from tests.test_508_period_reports_coordinator import _coord, _mk_db
from tests.test_547_day_expect import _day, _house

FIX = Path(__file__).parent / "fixtures/diagnostics/erga08evh7_1_36_1_29cb1dc3fb_202612032220.json"
DOC = json.loads(FIX.read_text())


def test_report_shows_both_gaps():
    days = {d["day"]: d for d in DOC["period_reports"]["building_day_last7"]}
    expect = {e["day"]: e for e in DOC["period_reports"]["expect_last14"]}
    # rooms from the statistics, but the expectations never saw them
    assert days["2026-11-27"]["indoor_source"] == "statistics"
    assert expect["2026-11-27"]["t_in"] is None and expect["2026-11-27"]["ua_day_reason"] == "no_temperature"
    assert DOC["entities"]["sensor:warmteverlies_woning"]["attributes"]["published"] is True
    # the day before the update: nothing left
    assert days["2026-11-30"]["indoor_mean"] is None and days["2026-11-30"]["heat_sh_s"] == 0


async def _strip(db, today: str, days: int, keep_heat: bool) -> None:
    """The days before the building accumulator: no room (and no heat)."""
    for n in range(days, 0, -1):
        key = f"runtime_acc.{_day(n, today)}"
        acc = await db.async_get_model_state(key)
        b = acc.pop("building")
        if keep_heat:
            acc["building"] = {k: v for k, v in b.items() if not k.startswith("indoor")}
        await db.async_set_model_state(key, acc)


async def test_open_day_keeps_its_rebuilt_values(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        first_start = "2026-12-01"
        await _house(db, first_start, days=30)
        await _strip(db, first_start, 30, keep_heat=False)
        await rb.build_reports(db, today=first_start, full=True)
        conn = db._require()
        open_day = "2026-11-30"                       # not final at the first start
        t0 = store.day_start_ts(open_day)
        for i in range(24):
            await conn.execute(
                "INSERT INTO cop_samples (ts, cop, mode, boiler_active, flow_lmin, r1t, r4t) VALUES (?,?,?,?,?,?,?)",
                (t0 + 3600 * i + 60, 4.0, "heating", 0, 18.0, 30.0, 27.0))
        await conn.commit()
        assert (await bh.rebuild(conn))["days"] >= 1
        assert await bh.fill_room(conn, bh.room_from_statistics(_hours(open_day, 20.6))) == 1
        # the next night builds the open day again from its (empty) accumulator
        await rb.build_reports(db, today="2026-12-02")
        row = (await store.fetch_days(conn, open_day, open_day, pr.ALL))[0]["data"]
        assert row["building_reconstructed"] is True
        assert row["heat_sh_s"] > 0 and row["heat_sh_signed_kwh"] > 0
        assert row["indoor_mean"] == 20.6 and row["indoor_source"] == "statistics"
    finally:
        await db.async_close()


def test_keep_rebuilt_leaves_live_values():
    live = {"indoor_s": 100, "indoor_mean": 21.0, "indoor_source": "sensor", "heat_sh_s": 50, "heat_sh_signed_kwh": 1.0}
    old = {"indoor_s": 80000, "indoor_mean": 19.0, "indoor_source": "statistics", "heat_sh_s": 80000,
           "heat_sh_signed_kwh": 30.0, "building_reconstructed": True}
    new = dict(live)
    bh.keep_rebuilt(new, old)
    assert new == live
    bh.keep_rebuilt(new, None)
    assert new == live
    room_only = {"indoor_s": 0}
    bh.keep_rebuilt(room_only, {"indoor_s": 80000, "indoor_mean": 19.0, "indoor_source": "statistics"})
    assert room_only["indoor_mean"] == 19.0 and "building_reconstructed" not in room_only
    live_room = {"indoor_s": 0}
    bh.keep_rebuilt(live_room, {"indoor_s": 900, "indoor_mean": 23.0, "indoor_source": "sensor"})
    assert live_room == {"indoor_s": 0}                 # a live room of the old row is not history


async def test_room_fill_judges_the_days_again(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        today = time.strftime("%Y-%m-%d", time.localtime(time.time()))
        await _house(db, today, days=40)
        await _strip(db, today, 40, keep_heat=True)
        await rb.build_reports(db, today=today, full=True)
        conn = db._require()
        day = _day(3, today)

        async def expect(d: str) -> dict:
            return (await store.fetch_days(conn, d, d, pr.ALL))[0]["data"]["expect"]
        before = await expect(day)
        assert before["t_in"] is None and before["reason"] == "no_fit"
        c = _coord(db)
        c.indoor_temp_entity = "sensor.room"
        c.async_refresh_report_summary = AsyncMock()
        stats = [r for n in range(41, 0, -1) for r in _hours(_day(n, today), 20.5)]
        with patch.object(co, "_room_statistics", AsyncMock(return_value=stats)):
            assert await c._maybe_fill_room_statistics() is True
        after = await expect(day)
        assert after["t_in"] == 20.5 and after["reason"] is None
        assert after["ua_day_w_k"] is not None and after["el_expected_kwh"] is not None
        state = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        assert state["expect_v"] is not None
    finally:
        await db.async_close()


async def test_rejudge_without_reports_only_refreshes(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.async_refresh_report_summary = AsyncMock()
        c.async_build_reports = AsyncMock()
        await c._rejudge_days()
        c.async_refresh_report_summary.assert_awaited_once()
        c.async_build_reports.assert_not_awaited()
        await _coord(None)._rejudge_days()
    finally:
        await db.async_close()


@pytest.mark.parametrize("days, room_days, rejudged", [(1, 0, True), (0, 2, True), (0, 0, False)])
async def test_service_judges_again_when_days_changed(tmp_path, days, room_days, rejudged):
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c._rejudge_days = AsyncMock()
        c.async_refresh_report_summary = AsyncMock()
        c._heat_loss = {}
        with patch.object(bh, "rebuild", AsyncMock(return_value={"days": days})), \
             patch.object(c, "_fill_room_statistics", AsyncMock(return_value=room_days)):
            out = await c.async_recompute_building()
        assert out["rebuilt_days"] == days
        assert c._rejudge_days.await_count == int(rejudged)
        assert c.async_refresh_report_summary.await_count == int(not rejudged)
    finally:
        await db.async_close()
