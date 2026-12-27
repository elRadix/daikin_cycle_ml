"""#508 period reports in the coordinator: the whole-day outdoor and data
coverage accumulators (tick, persist, restore, day reset), the nightly
build and the one-time backfill."""
from __future__ import annotations

import asyncio
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.daikin_cycle_ml import coordinator as coord_mod
from custom_components.daikin_cycle_ml.const import REPORTS_BACKFILL_MARKER
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.storage import reports as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB

OUT = "Outdoor air temp.(R1T)"


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.localtime(time.time()))


def _coord(db: Any = None) -> Any:
    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.db = db
    c.options = {}
    return c


async def _mk_db(tmp_path) -> CycleDB:
    db = CycleDB(str(tmp_path / "c508.db"))
    await db.async_open()
    await db.async_initialize()
    return db


def test_tick_accumulates_time_weighted_outdoor_and_coverage():
    c = _coord()
    now = 1_000_000.0
    c._last_runtime_tick_ts = now
    for i, t in enumerate((4.0, 6.0, 2.0, "unavailable", 99.0), start=1):
        c._tick_buh_and_defrost({OUT: t}, now + 30.0 * i)
    c._tick_buh_and_defrost({}, now + 180.0)              # source gone: no coverage
    assert c._source_fresh_s == 150.0
    assert c._outdoor_s == 90.0
    assert c._outdoor_sum / c._outdoor_s == pytest.approx(4.0)
    assert (c._outdoor_min, c._outdoor_max) == (2.0, 6.0)


def test_day_reset_clears_report_accumulators():
    c = _coord()
    c._outdoor_sum, c._outdoor_s, c._outdoor_min, c._outdoor_max = 10.0, 5.0, 1.0, 3.0
    c._source_fresh_s = 5.0
    c._runtime_day_key = "2000-01-01"
    c._maybe_reset_daily_accumulators(time.time())
    assert c._report_acc_payload() == {"outdoor_sum": 0.0, "outdoor_s": 0.0, "outdoor_min": None,
                                       "outdoor_max": None, "source_fresh_s": 0.0,
                                       "building": coord_mod._building_day.new_acc(),  # #495
                                       "battery": coord_mod._thermal_battery.new_state()}  # #495 PR 7


async def test_day_totals_survive_a_database_that_was_busy_at_the_start(tmp_path, monkeypatch):
    """No backup heat and no defrost that day: only the observed time shows which totals are older."""
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c._runtime_day_key = _today()
        c._outdoor_sum, c._outdoor_s, c._source_fresh_s = 80000.0, 20000.0, 20000.0
        await c._persist_runtime_acc()
        day = coord_mod._forecast_day(None, time.time())
        c._forecast_acc(day)["heating"] = 7.5
        await c._persist_forecast_acc()

        late, now = _coord(db), time.time()
        with monkeypatch.context() as m:
            m.setattr(db, "async_get_model_state", AsyncMock(side_effect=OSError("busy")))
            assert await late._restore_runtime_acc() is False
            await late._restore_forecast_acc(now)
            late._maybe_reset_daily_accumulators(now)
            late._source_fresh_s = 300.0
            late._forecast_acc(day)["heating"] = 0.1
            await late._persist_forecast_acc()                 # still busy: nothing is saved
        await late._persist_runtime_acc()
        await late._persist_forecast_acc()
        assert (late._outdoor_s, late._source_fresh_s) == (20000.0, 20000.0)
        assert late._forecast_acc(day)["heating"] == 7.5
        assert (await db.async_get_model_state(f"runtime_acc.{_today()}"))["outdoor_s"] == 20000.0
        assert (await db.async_get_model_state("forecast_acc"))["totals"]["heating"] == 7.5
    finally:
        await db.async_close()


async def test_persist_and_restore_report_accumulators(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c._runtime_day_key = _today()
        c._outdoor_sum, c._outdoor_s, c._outdoor_min, c._outdoor_max = 120.0, 30.0, 3.5, 4.5
        c._source_fresh_s = 60.0
        await c._persist_runtime_acc()
        saved = await db.async_get_model_state(f"runtime_acc.{_today()}")
        assert saved["outdoor_s"] == 30.0 and saved["source_fresh_s"] == 60.0

        fresh = _coord(db)
        assert await fresh._restore_runtime_acc() is True
        assert fresh._report_acc_payload() == c._report_acc_payload()

        # Self-healing restore (DB ahead of memory) brings them back too.
        await db.async_set_model_state(f"runtime_acc.{_today()}", {**saved, "buh_step1_s": 500.0})
        healed = _coord(db)
        healed._runtime_day_key = _today()
        await healed._persist_runtime_acc()
        assert healed._outdoor_s == 30.0 and healed._outdoor_min == 3.5
    finally:
        await db.async_close()
        await asyncio.sleep(0.05)


def test_restore_old_payload_without_report_keys():
    c = _coord()
    c._restore_report_acc({"buh_step1_s": 1.0, "outdoor_min": "bad"})
    assert c._report_acc_payload() == {"outdoor_sum": 0.0, "outdoor_s": 0.0, "outdoor_min": None,
                                       "outdoor_max": None, "source_fresh_s": 0.0,
                                       "building": coord_mod._building_day.new_acc(),  # #495
                                       "battery": coord_mod._thermal_battery.new_state()}  # #495 PR 7


@pytest.mark.parametrize(("opts", "month"), [
    ({}, 10), (None, 10), ({"season_start_month": 9}, 9),
    ({"season_start_month": 13}, 10), ({"season_start_month": "x"}, 10),
])
def test_season_start_month(opts, month):
    assert coord_mod._period_reports.season_start_month(opts) == month


async def test_build_reports_and_backfill_once(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.options = {"season_start_month": 9}
        day = time.strftime("%Y-%m-%d", time.localtime(time.time() - 5 * 86400))
        await db.async_set_model_state(f"energy_acc.{day}", {"day": day, "heating_el_kwh": 1.0,
                                                             "heating_th_kwh": 4.0})
        with patch.object(coord_mod._report_builder, "build_reports",
                          wraps=coord_mod._report_builder.build_reports) as spy:
            assert await c._maybe_backfill_reports() is True
            assert spy.call_args.kwargs["full"] is True
            assert spy.call_args.kwargs["season_start_month"] == 9
            assert spy.call_args.kwargs["sample_interval_s"] == 300.0
        marker = await db.async_get_model_state(REPORTS_BACKFILL_MARKER)
        assert marker["completed"] is True and marker["days"] == 1
        seasons = await store.fetch_periods(db._require(), "season")
        assert seasons and all(s["first_day"][5:7] == "09" for s in seasons)
        assert await c._maybe_backfill_reports() is False      # once only
    finally:
        await db.async_close()
        await asyncio.sleep(0.05)


async def test_startup_catches_up_day_reports_after_the_update(tmp_path):
    """Reported: after the update the Day period of the Reports card stayed
    empty ("Nog geen rapport") although the card says the first reports are
    built right after the update. The backfill marker of #508 was set, so a
    restart only refreshed the summary; the day reports of #542 and any
    missed night waited for 03:00. Now a restart catches up."""
    from custom_components.daikin_cycle_ml.storage import report_builder as rb
    from custom_components.daikin_cycle_ml.storage import report_query as rq
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.async_refresh_report_summary = AsyncMock()
        days = [time.strftime("%Y-%m-%d", time.localtime(time.time() - n * 86400)) for n in (6, 5, 4)]
        for day in days:
            await db.async_set_model_state(f"energy_acc.{day}", {"day": day, "heating_el_kwh": 1.0, "heating_th_kwh": 4.0})
        await c._maybe_backfill_reports()                       # the backfill of an earlier version
        # state as left by a version before the day reports (#542), built days ago
        conn = db._require()
        await conn.execute("DELETE FROM period_reports WHERE period_type = 'day'")
        await conn.commit()
        state = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        await db.async_set_model_state(rb.REPORTS_STATE_KEY, {k: v for k, v in state.items() if k != "day_periods"} | {"last_day": days[0]})
        assert await rq.available_keys(conn, "day") == []
        assert await c._maybe_backfill_reports() is False       # the marker stays: no full rebuild
        assert sorted(await rq.available_keys(conn, "day")) == days
        assert (await db.async_get_model_state(rb.REPORTS_STATE_KEY))["day_periods"] is True
        # up to date: a restart only refreshes the summary
        with patch.object(coord_mod._report_builder, "build_reports") as spy:
            await c._maybe_backfill_reports()
            spy.assert_not_called()
        c.async_refresh_report_summary.assert_awaited()
    finally:
        await db.async_close()
        await asyncio.sleep(0.05)


async def test_build_reports_never_raises():
    assert await _coord()._maybe_backfill_reports() is False
    assert await _coord().async_build_reports() is None
    db = MagicMock()
    db.async_get_model_state = AsyncMock(side_effect=RuntimeError("locked"))
    assert await _coord(db)._maybe_backfill_reports() is False
    db.async_get_model_state = AsyncMock(return_value=None)
    db.async_ensure_cop_samples_table = AsyncMock(side_effect=RuntimeError("locked"))
    c = _coord(db)
    assert await c._maybe_backfill_reports() is False     # failed build: marker stays unset
    db.async_set_model_state.assert_not_called()


async def test_maintenance_callback_builds_reports():
    c = _coord(MagicMock())
    c.db.async_daily_summary = AsyncMock(return_value=[])
    c.async_run_maintenance = AsyncMock(side_effect=RuntimeError("boom"))
    c.async_build_reports = AsyncMock(return_value={"days": 1})
    await c._async_maintenance_callback(None)
    c.async_build_reports.assert_awaited_once_with()


@pytest.mark.parametrize("old_s,new_s", [(600.0, 400.0), (120.0, 300.0)])
async def test_busy_start_does_not_replace_unread_runtime_day_when_backup_time_is_higher(tmp_path, monkeypatch, old_s, new_s):
    """Independent counter totals are not a measure of which day snapshot was loaded."""
    db = await _mk_db(tmp_path)
    try:
        first = _coord(db)
        first._runtime_day_key = _today()
        first._outdoor_sum, first._outdoor_s, first._source_fresh_s = old_s * 4, old_s, old_s
        await first._persist_runtime_acc()
        late, now = _coord(db), time.time()
        with monkeypatch.context() as m:
            m.setattr(db, "async_get_model_state", AsyncMock(side_effect=OSError("busy")))
            assert await late._restore_runtime_acc() is False
            late._maybe_reset_daily_accumulators(now)
            # Both heater stages can overlap with the observed source time.
            late._source_fresh_s = late._outdoor_s = late._buh_step1_s = late._buh_step2_s = new_s
            late._outdoor_sum = new_s * 8
            await late._persist_runtime_acc()    # still unread: do not overwrite
        await late._persist_runtime_acc()
        saved = await db.async_get_model_state(f"runtime_acc.{_today()}")
        assert saved["source_fresh_s"] == old_s
        assert (late._source_fresh_s, late._outdoor_s, late._outdoor_sum) == (old_s, old_s, old_s * 4)
        assert late._buh_step1_s == 0.0
        # A new local day remains independent; recovery must not resurrect
        # yesterday's measurements into today's counters.
        late._maybe_reset_daily_accumulators(now + 86400)
        late._source_fresh_s = 60.0
        await late._persist_runtime_acc()
        assert (await db.async_get_model_state(f"runtime_acc.{late._runtime_day_key}"))["source_fresh_s"] == 60.0
        assert (await db.async_get_model_state(f"runtime_acc.{_today()}"))["source_fresh_s"] == old_s
    finally:
        await db.async_close()


async def test_runtime_independent_defrost_count_protected_before_any_duration(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        first = _coord(db)
        first._runtime_day_key = _today()
        first._defrost_count_today = 1  # immediately after a genuine start, duration is still zero
        await first._persist_runtime_acc()
        late = _coord(db)
        late._runtime_day_key = _today()
        await late._persist_runtime_acc()
        assert late._defrost_count_today == 1
        assert (await db.async_get_model_state(f"runtime_acc.{_today()}"))["defrost_count"] == 1
    finally:
        await db.async_close()


async def test_busy_first_read_with_no_stored_runtime_day_does_not_discard_new_observations(tmp_path, monkeypatch):
    db = await _mk_db(tmp_path)
    try:
        late = _coord(db)
        with monkeypatch.context() as m:
            m.setattr(db, "async_get_model_state", AsyncMock(side_effect=OSError("busy")))
            assert await late._restore_runtime_acc() is False
            late._maybe_reset_daily_accumulators(time.time())
            late._source_fresh_s = 300.0
            await late._persist_runtime_acc()
        await late._persist_runtime_acc()
        assert (await db.async_get_model_state(f"runtime_acc.{_today()}"))["source_fresh_s"] == 300.0
    finally:
        await db.async_close()


@pytest.mark.parametrize("new_mode", ["dhw", "heating"])
async def test_busy_start_does_not_replace_unread_energy_day(tmp_path, monkeypatch, new_mode):
    db = await _mk_db(tmp_path)
    try:
        first = _coord(db)
        first._energy_day_key = _today()
        first._ensure_energy_acc()["heating"] = {"th": 5.0, "el": 1.0}
        await first._persist_energy_acc()
        late = _coord(db)
        with monkeypatch.context() as m:
            m.setattr(db, "async_get_model_state", AsyncMock(side_effect=OSError("busy")))
            assert await late._restore_energy_acc() is False
            late._maybe_reset_daily_accumulators(time.time())
            late._ensure_energy_acc()[new_mode] = {"th": 8.0, "el": 2.0}
            late._energy_hwm[new_mode] = {"th": 8.0, "el": 2.0}
            await late._persist_energy_acc()
        await late._persist_energy_acc()
        saved = await db.async_get_model_state(f"energy_acc.{_today()}")
        assert (saved["heating_th_kwh"], saved["heating_el_kwh"]) == (5.0, 1.0)
        assert late._energy_acc["heating"] == {"th": 5.0, "el": 1.0}
        assert late._energy_acc["dhw"] == {"th": 0.0, "el": 0.0}
        # Preserve a high-water level already emitted by this process.
        assert late._energy_hwm[new_mode]["th"] == 8.0
        assert late._energy_hwm[new_mode]["el"] == 2.0
    finally:
        await db.async_close()


async def test_energy_persist_independent_mode_totals_and_high_water_marks(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        first = _coord(db)
        first._energy_day_key = _today()
        first._ensure_energy_acc()["heating"] = {"th": 4.0, "el": 1.0}
        first._energy_hwm["heating"] = {"th": 5.0, "el": 2.0}
        await first._persist_energy_acc()
        late = _coord(db)
        late._energy_day_key = _today()
        late._ensure_energy_acc()["dhw"] = {"th": 10.0, "el": 3.0}
        await late._persist_energy_acc()
        assert late._energy_acc["heating"] == {"th": 4.0, "el": 1.0}
        # Same raw totals but an older/lower in-memory HWM must not replace the
        # higher stored one, even when the ordinary persistence path is used.
        late._energy_hwm["heating"] = {"th": 4.0, "el": 1.0}
        await late._persist_energy_acc()
        saved = await db.async_get_model_state(f"energy_acc.{_today()}")
        assert saved["heating_th_hwm_kwh"] == 5.0 and saved["heating_el_hwm_kwh"] == 2.0
    finally:
        await db.async_close()


async def test_busy_first_read_with_no_stored_energy_day_saves_new_observations(tmp_path, monkeypatch):
    db = await _mk_db(tmp_path)
    try:
        late = _coord(db)
        with monkeypatch.context() as m:
            m.setattr(db, "async_get_model_state", AsyncMock(side_effect=OSError("busy")))
            assert await late._restore_energy_acc() is False
            late._maybe_reset_daily_accumulators(time.time())
            late._ensure_energy_acc()["heating"] = {"th": 1.0, "el": .3}
            await late._persist_energy_acc()
        await late._persist_energy_acc()
        assert (await db.async_get_model_state(f"energy_acc.{_today()}"))["heating_th_kwh"] == 1.0
    finally:
        await db.async_close()


async def test_busy_read_then_explicit_same_day_energy_restore_keeps_stored_raw(
    tmp_path, monkeypatch
):
    db = await _mk_db(tmp_path)
    try:
        first = _coord(db)
        first._energy_day_key = _today()
        first._ensure_energy_acc()["heating"] = {"th": 5.0, "el": 1.0}
        await first._persist_energy_acc()
        late = _coord(db)
        with monkeypatch.context() as m:
            m.setattr(db, "async_get_model_state", AsyncMock(side_effect=OSError("busy")))
            assert await late._restore_energy_acc() is False
            late._maybe_reset_daily_accumulators(time.time())
            late._ensure_energy_acc()["heating"] = {"th": 8.0, "el": 2.0}
            late._energy_hwm["heating"] = {"th": 8.0, "el": 2.0}
        assert await late._restore_energy_acc() is True
        assert late._energy_acc["heating"] == {"th": 5.0, "el": 1.0}
        assert late._energy_hwm["heating"] == {"th": 8.0, "el": 2.0}
    finally:
        await db.async_close()
