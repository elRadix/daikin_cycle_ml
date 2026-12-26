from datetime import UTC, datetime
from unittest.mock import MagicMock
import aiosqlite
import pytest
from homeassistant.core import State
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator as C
from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from custom_components.daikin_cycle_ml import ml_shadow

@pytest.mark.parametrize("case", [
    "failed", "queued_marker_lost", "queued_endpoint", "no_gap", "committed",
    "queued_no_split", "queued_heating", "restart_lost_gap", "restart_no_gap",
    "rewound_gap", "backup_changed", "shadow_unverified", "mode_failed", "binding_failed", "rewound_no_gap",
])
async def test_live_dhw_shadow_gap_survives_writer_failure(case: str) -> None:
    from tests.test_218_evlq_hybrid import _cop_coord

    uri = f"file:qa_1493_gap_{case}?mode=memory&cache=shared"
    c = _cop_coord("running", False)
    c.entry.entry_id = "entry"
    c.hass = MagicMock()
    c.power_sensor, c.buh_power_sensor = "sensor.main", "sensor.backup"
    c._power_from_buh_meter = lambda: C._power_from_buh_meter(c)
    mode = "heating" if case == "queued_heating" else "dhw"
    c._resolve_cop_sample_mode.return_value = mode
    if case == "queued_no_split":
        c.buh_power_sensor = None
    c._last_mode_change_ts = 0.0
    c._cop_power_prev = None
    s = c.data
    s.mode, s.cycle_start_ts = mode, 1700000000.0
    s.source_entity_ids = ("sensor.source",)
    s.power_w, s.electrical_power_source = 900., "power_meter"
    c.db = CycleDB(uri)
    c.db._conn = await aiosqlite.connect(uri, uri=True)
    c.db._conn.row_factory = aiosqlite.Row
    await c.db.async_initialize()
    writer = await aiosqlite.connect(uri, uri=True)
    async def tick(offset, watts):
        t = s.cycle_start_ts + offset
        s.last_success_ts = t
        s.cop, s.cop_source = (None, "heat_unknown") if watts else (2.75, "computed_power_meter")
        s.electrical_power_w = 900. + watts
        s.attrs[ATTR_BUH_STEP1] = "ON" if watts else "OFF"
        c.hass.states.get.side_effect = lambda eid: State(
            eid, str(watts if eid == c.buh_power_sensor else 900),
            {"unit_of_measurement": "W"},
            last_reported=datetime.fromtimestamp(
                t - 120 if case == "shadow_unverified" and offset == 300 and eid == "sensor.source" else t, UTC))
        await C._maybe_collect_cop_sample(c,t,s)
    try:
        await tick(0,0)
        if case in {"failed", "restart_lost_gap", "rewound_gap"}:
            await writer.execute("CREATE TRIGGER reject_gap BEFORE INSERT ON dhw_cop_meter_gaps BEGIN SELECT RAISE(FAIL, 'test gap unavailable'); END")
        if case == "queued_marker_lost":
            await writer.execute("BEGIN IMMEDIATE")
        await tick(150, 0 if case in {"no_gap", "queued_no_split", "queued_heating", "restart_no_gap", "backup_changed", "shadow_unverified", "mode_failed", "binding_failed", "rewound_no_gap"} else 1000)
        if case == "rewound_gap":
            await tick(-10, 1000)
        if case == "backup_changed":
            c.buh_power_sensor = "sensor.replacement_backup"
        if case in {"mode_failed", "binding_failed", "rewound_no_gap"}:
            await writer.execute("CREATE TRIGGER reject_shadow BEFORE INSERT ON model_state BEGIN SELECT RAISE(FAIL, 'test model unavailable'); END")
            if case == "mode_failed":
                s.mode = "heating"
                c._resolve_cop_sample_mode.return_value = s.mode
            if case == "binding_failed":
                s.source_entity_ids = (c.source_entity,) = ("sensor.replacement_source",)
            # Backward wall-clock reseeding accepts a real COP endpoint here.
            # The persistent Shadow write alone fails, leaving the old DHW point.
            statements = []
            await c.db._require().set_trace_callback(statements.append)
            await tick(-10, 0)
            await c.db._require().set_trace_callback(None)
            if case != "rewound_no_gap":
                assert any("INSERT OR REPLACE INTO model_state" in sql for sql in statements)
            await c.db._require().rollback()
            async with c.db._require().execute("SELECT mode FROM cop_samples WHERE ts=?", (s.cycle_start_ts - 10,)) as cur:
                endpoint = await cur.fetchone()
            assert endpoint is not None and endpoint[0] == s.mode
            retained = await c.db.async_get_model_state(ml_shadow.KEY)
            assert retained[mode]["pending"]["at"] == s.cycle_start_ts
            s.mode = mode
            c._resolve_cop_sample_mode.return_value = mode
            s.source_entity_ids = ("sensor.source",)
            await writer.execute("DROP TRIGGER reject_shadow")
        if case.startswith("restart_"):
            # Reopen SQLite through a new DB and coordinator. The writer connection
            # keeps the named database alive while the primary connection closes.
            await c.db.async_close()
            c = _cop_coord("running", False)
            c.entry.entry_id = "entry"
            c.hass = MagicMock()
            c.power_sensor, c.buh_power_sensor = "sensor.main", "sensor.backup"
            c._power_from_buh_meter = lambda: C._power_from_buh_meter(c)
            c._resolve_cop_sample_mode.return_value = mode
            c._last_mode_change_ts = 0.0
            c._cop_power_prev = None
            c._cop_sample_seed_done = False
            s = c.data
            s.mode, s.cycle_start_ts = mode, 1700000000.0
            s.source_entity_ids = ("sensor.source",)
            s.power_w, s.electrical_power_source = 900., "power_meter"
            c.db = CycleDB(uri)
            c.db._conn = await aiosqlite.connect(uri, uri=True)
            c.db._conn.row_factory = aiosqlite.Row
            await c.db.async_initialize()
        if case == "queued_marker_lost":
            assert c.db.pending_cop_samples == 1
            await writer.rollback()
            # Simulate the documented retry queue eviction: the uncommitted marker is lost.
            c.db._pending_cop_samples.clear()
        if case in {"queued_endpoint", "queued_no_split", "queued_heating"}:
            await writer.execute("BEGIN IMMEDIATE")
            store_original = c.db.async_store_cop_sample
            async def store_and_release(sample):
                result = await store_original(sample)
                assert result == "queued"
                await writer.rollback()
                return result
            c.db.async_store_cop_sample = store_and_release
        await tick(300,0)
        if case in {"queued_endpoint", "queued_no_split", "queued_heating"}:
            assert c.db.pending_cop_samples == 1
            await writer.rollback()
        async with c.db._require().execute("SELECT ts FROM dhw_cop_meter_gaps") as cur:
            gaps=[r[0] for r in await cur.fetchall()]
        assert bool(gaps) is (case in {"committed", "queued_endpoint"})
        saved=await c.db.async_get_model_state(ml_shadow.KEY)
        if case == "shadow_unverified":
            assert saved[mode]["train"] == []
            assert saved[mode]["pending"] is None
            assert c._ml_shadow_dhw_endpoint is None
            await tick(600, 0)
            await tick(900, 0)
            resumed = await c.db.async_get_model_state(ml_shadow.KEY)
            assert len(resumed[mode]["train"]) == 1
            return
        result=len(saved[mode]["train"]), int(saved[mode]["pending"]["at"]-s.cycle_start_ts)
        expected=(1,300) if case in {"no_gap", "queued_no_split", "queued_heating"} else (0,0) if case=="queued_endpoint" else (0,300)
        assert result == expected
        if case.startswith("restart_"):
            await tick(600, 0)
            resumed = await c.db.async_get_model_state(ml_shadow.KEY)
            assert len(resumed[mode]["train"]) == 1
            assert resumed[mode]["pending"]["at"] == s.cycle_start_ts + 600
    finally:
        await writer.close()
        await c.db.async_close()
