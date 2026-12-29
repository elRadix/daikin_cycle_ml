"""Hybrid reports exclude heat whose contributor cannot be determined."""
import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from freezegun import freeze_time

from custom_components.daikin_cycle_ml.const import (
    ATTR_BOILER_DHW_DEMAND, ATTR_BOILER_OPERATION_DEMAND, ATTR_FLOW_SENSOR, ATTR_INLET_WATER_R4T,
    ATTR_LEAVING_WATER_AFTER_BUH,
)
from custom_components.daikin_cycle_ml.engine.period_reports import aggregate
from custom_components.daikin_cycle_ml.engine.thermal import boiler_active_from_attrs, boiler_signals_trusted
from custom_components.daikin_cycle_ml.storage import report_builder, report_query
from tests.test_508_period_reports_coordinator import _coord, _mk_db

FIRST = "2026-10-25"
NEXT = "2026-10-26"


def _sample(c, *, boiler, watts=1000, supply=36, mode="heating"):
    start = c._last_energy_tick_ts
    attrs = {ATTR_BOILER_OPERATION_DEMAND: boiler and mode == "heating",
             ATTR_BOILER_DHW_DEMAND: boiler and mode == "dhw", ATTR_FLOW_SENSOR: 15,
             ATTR_LEAVING_WATER_AFTER_BUH: supply, ATTR_INLET_WATER_R4T: 28}
    status = SimpleNamespace(is_hybrid=c._is_hybrid_install(), is_bivalent=False)
    confirmed = boiler_active_from_attrs(attrs) and boiler_signals_trusted(status)
    for i in range(1, 121):
        c._tick_energy(attrs, start + i * 30, mode, watts, None, boiler_on=confirmed)


@pytest.mark.parametrize("case", ["pure", "mixed", "cofire", "missing_meter", "boiler_only", "nonhybrid"])
async def test_hybrid_cofire_report_attribution(tmp_path, case):
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.entry = SimpleNamespace(data={"model": "erga08evh7" if case == "nonhybrid" else "evlq08cv3"})
        assert c._is_hybrid_install() is (case != "nonhybrid")
        c.detector = SimpleNamespace(state="idle" if case == "boiler_only" else "running")
        c._energy_day_key = FIRST
        c._last_energy_tick_ts = datetime(2026, 10, 25, 12, tzinfo=UTC).timestamp()
        if case in {"pure", "mixed"}:
            _sample(c, boiler=False, supply=32)
        if case != "pure":
            _sample(c, boiler=True, watts=None if case == "missing_meter" else 1000)
        if case == "mixed":
            _sample(c, boiler=False, supply=32, mode="dhw")
        await c._persist_energy_acc()
        await report_builder.build_reports(db, today=NEXT)
        r = await report_query.get_report(db._require(), period_type="day", key=FIRST, include_days=True)
        if case == "boiler_only":
            assert not r["found"]
            saved = await db.async_get_model_state("energy_acc." + FIRST)
            assert saved["heating_th_kwh"] == saved["heating_el_kwh"] == 0
            assert "heating_boiler_heat_unattributed" not in saved
            return
        row = r["data"]
        if case in {"pure", "nonhybrid"}:
            expected = 4.19 if case == "pure" else 8.37
            assert (row["el_kwh"], row["th_kwh"], row["cop"]) == (1, expected, expected)
        else:
            assert (row["el_kwh"], row["th_kwh"], row["cop"]) == (
                {"mixed": 3, "missing_meter": 0, "cofire": 1}[case], None, None
            )
            assert "boiler_heat_unattributed" in r["days"][0]["checks"]
            if case == "mixed":
                assert r["by_mode"]["dhw"]["th_kwh"] == 4.19
    finally:
        await db.async_close()
        # The aiosqlite worker can briefly outlive close() (see test_db.py).
        await asyncio.sleep(0.05)


async def test_energy_attribution_marker_persists_merges_and_resets(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.entry = SimpleNamespace(data={"model": "evlq08cv3"})
        c._energy_day_key = FIRST
        c._last_energy_tick_ts = datetime(2026, 10, 25, 12, tzinfo=UTC).timestamp()
        c.detector = SimpleNamespace(state="running")
        await db.async_set_model_state("energy_acc." + FIRST, {"day": FIRST, "heating_el_kwh": 20})
        _sample(c, boiler=True)
        await c._persist_energy_acc()
        saved = await db.async_get_model_state("energy_acc." + FIRST)
        assert saved == {"day": FIRST, "heating_el_kwh": 20, "heating_boiler_heat_unattributed": True}
        restored = _coord(db)
        with freeze_time(FIRST):
            assert await restored._restore_energy_acc()
            assert restored._unattributed_heat_modes() == {"heating"}
            assert await restored._restore_energy_acc()
        restored._maybe_reset_daily_accumulators(datetime(2026, 10, 26, 12, tzinfo=UTC).timestamp())
        assert restored._unattributed_heat_modes() == set()
        await restored._persist_energy_acc()
        following = await db.async_get_model_state("energy_acc." + NEXT)
        assert "heating_boiler_heat_unattributed" not in following
    finally:
        await db.async_close()
        # The aiosqlite worker can briefly outlive close() (see test_db.py).
        await asyncio.sleep(0.05)


def test_period_uses_only_attributable_days_for_cop():
    days = [
        {"data": {"el_kwh": 1, "th_kwh": 4.19, "cop_el_kwh": 1, "cop_th_kwh": 4.19}},
        {"data": {"el_kwh": 2, "th_kwh": None}, "checks": ["boiler_heat_unattributed"]},
    ]
    report = aggregate(days, n_days_in_period=7)
    assert (report["el_kwh"], report["th_kwh"], report["cop"]) == (3, None, 4.19)
