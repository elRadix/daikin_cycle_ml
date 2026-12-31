"""#1975: selection changes, guarded history transactions and onboarding."""
import asyncio
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP, DOMAIN
from custom_components.daikin_cycle_ml.dhw_history_prefill import MARKER as PREFILL_MARKER
from custom_components.daikin_cycle_ml.dhw_history_repair import MARKER as REPAIR_MARKER
from custom_components.daikin_cycle_ml import config_flow_p1p2 as p1p2
from custom_components.daikin_cycle_ml.storage import dhw_samples
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_1975_history_binding import V2, _coord
from tests.test_512_p1p2_e2e import _load
from tests.test_v2_ha_lifecycle_e2e import _set_v2_entities

NOW = 1_800_000_000.0

@pytest.mark.parametrize("complete", [False, True])
async def test_partial_v2_discovery_does_not_displace_complete_p1p2(hass, complete):
    _load(hass, "epra12eav3_bridge0")
    assert set(p1p2.CRITICAL_ROLES) <= set(p1p2.detect(hass).mapping)
    if complete:
        _set_v2_entities(hass)
    hass.states.async_set(V2, "48")
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    default = next(k.default() for k in r["data_schema"].schema if str(k) == "source_type")
    assert default == r["description_placeholders"]["suggestion"] == ("individual" if complete else "p1p2")


async def test_backfill_abandons_source_change_during_db_run_lookup(hass, tmp_path, monkeypatch):
    _set_v2_entities(hass)
    hass.states.async_set(V2, "48", {"unit_of_measurement": "°C"})
    hass.states.async_set("sensor.althermasensors", "Online", {ATTR_DHW_TANK_TEMP: 65})
    c = _coord(hass, {"source_type": "auto"})
    c._source_resolution = {"chosen": "monolithic"}
    assert du.history_entity(hass, c) == ("sensor.althermasensors", True)
    db = CycleDB(str(tmp_path / "history.db"), journal_mode="wal")
    await db.async_initialize()
    c.db = db
    try:
        await dhw_samples.migrate_v36(db._require())
        u = du.DhwUsage(hass, c)
        monkeypatch.setattr(du, "_recorder_points", AsyncMock(return_value=[(NOW - 120, 65), (NOW - 60, 65)]))
        async def change(*_):
            c._source_resolution = {"chosen": "individual"}
            assert du.history_entity(hass, c) == (V2, False)
            return []
        monkeypatch.setattr(dhw_samples, "dhw_runs", change)
        result = await u.async_backfill(NOW)
        stored = await dhw_samples.fetch(db._require(), 0)
        assert not stored and result.get("reason") == "source_changed", (result, stored)
    finally:
        await db.async_close()


async def test_prefill_abandons_source_change_during_recorder_read(hass, tmp_path, monkeypatch):
    _set_v2_entities(hass)
    hass.states.async_set(V2, "48", {"unit_of_measurement": "°C"})
    hass.states.async_set("sensor.althermasensors", "Online", {ATTR_DHW_TANK_TEMP: 65})
    c = _coord(hass, {"source_type": "auto"})
    c._source_resolution = {"chosen": "monolithic"}
    db = CycleDB(str(tmp_path / "history.db"), journal_mode="wal")
    await db.async_initialize()
    c.db = db
    try:
        await dhw_samples.migrate_v36(db._require())
        await db.async_set_model_state(dhw_samples.BACKFILL_MARKER, {"completed": True, "entity": c.source_entity, "attribute": True})
        await db.async_set_model_state(REPAIR_MARKER, {"completed": True})
        u = du.DhwUsage(hass, c)
        async def change(*_):
            c._source_resolution = {"chosen": "individual"}
            assert du.history_entity(hass, c) == (V2, False)
            return [(NOW - 120, 65), (NOW - 60, 65)]
        monkeypatch.setattr(du, "_recorder_points", change)
        monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_history_prefill._matching_statistics", AsyncMock(return_value=[]))
        result = await u.prefill.async_run(NOW)
        stored = await dhw_samples.fetch(db._require(), 0)
        assert not stored and not result, (result, stored, await db.async_get_model_state(PREFILL_MARKER))
    finally:
        await db.async_close()



async def test_prefill_stages_both_groups_and_rejects_changed_learning_epoch(hass, tmp_path, monkeypatch):
    _set_v2_entities(hass)
    hass.states.async_set(V2, "48", {"unit_of_measurement": "°C"})
    c = _coord(hass, {"source_type": "individual"})
    db = CycleDB(str(tmp_path / "epoch.db"), journal_mode="wal")
    await db.async_initialize()
    c.db = db
    try:
        await dhw_samples.migrate_v36(db._require())
        await db.async_set_model_state(dhw_samples.BACKFILL_MARKER, {"completed": True, "entity": V2, "attribute": False})
        await db.async_set_model_state(REPAIR_MARKER, {"completed": True})
        u = du.DhwUsage(hass, c)
        u.forecast_evidence.state = {"generation": 1}
        monkeypatch.setattr(du, "_recorder_points", AsyncMock(return_value=[(NOW - 120, 48), (NOW - 60, 48)]))
        async def change(*_):
            # A→B→A can leave the same current entity but not the same journal epoch.
            u.forecast_evidence.state = {"generation": 3}
            from custom_components.daikin_cycle_ml.engine.dhw_hourly import Row
            return [Row(NOW - 7200, 40, 39, 41)]
        monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_history_prefill._statistics", change)
        assert not await u.prefill.async_run(NOW)
        assert await dhw_samples.fetch(db._require(), 0) == []
        assert await db.async_get_model_state(PREFILL_MARKER) is None
    finally:
        await db.async_close()


async def test_repair_keeps_pending_marker_when_the_selected_probe_changes(hass, tmp_path, monkeypatch):
    _set_v2_entities(hass)
    hass.states.async_set(V2, "48", {"unit_of_measurement": "°C"})
    hass.states.async_set("sensor.althermasensors", "Online", {ATTR_DHW_TANK_TEMP: 65})
    c = _coord(hass, {"source_type": "auto"})
    c._source_resolution = {"chosen": "monolithic"}
    db = CycleDB(str(tmp_path / "repair.db"), journal_mode="wal")
    await db.async_initialize()
    c.db = db
    try:
        await dhw_samples.migrate_v36(db._require())
        original = [(NOW - 120, 40, 0), (NOW - 60, 40, 0)]
        await dhw_samples.insert(db._require(), original)
        await db.async_set_model_state(dhw_samples.BACKFILL_MARKER, {"completed": True, "entity": c.source_entity, "attribute": True})
        pending = {"completed": False, "from_ts": NOW - 120, "to_ts": NOW - 60, "removed": 0}
        await db.async_set_model_state(REPAIR_MARKER, pending)
        u = du.DhwUsage(hass, c)
        async def change(*_):
            c._source_resolution = {"chosen": "individual"}
            return [(NOW - 120, 65), (NOW - 60, 65)]
        monkeypatch.setattr(du, "_recorder_points", change)
        assert not await u.repair.async_run(NOW)
        assert await dhw_samples.fetch(db._require(), 0) == original
        assert await db.async_get_model_state(REPAIR_MARKER) == pending
    finally:
        await db.async_close()


@pytest.mark.parametrize("cancel", [False, True])
async def test_guarded_history_transaction_rolls_back_both_groups(tmp_path, cancel):
    db = CycleDB(str(tmp_path / "guarded.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        await dhw_samples.migrate_v36(conn)
        original = [(NOW - 60, 48, 4)]
        await dhw_samples.insert(conn, original)
        calls = 0
        def current():
            nonlocal calls
            calls += 1
            if calls == 1:
                return True
            if cancel:
                raise asyncio.CancelledError
            return False
        raw = [(NOW - 120, 55, 0)]
        derived = [(NOW - 180, 56, 16)]
        if cancel:
            with pytest.raises(asyncio.CancelledError):
                await dhw_samples.insert_history(db.path, raw, derived, current)
        else:
            assert await dhw_samples.insert_history(db.path, raw, derived, current) is None
        assert await dhw_samples.fetch(conn, 0) == original
        assert calls == 2 and not conn.in_transaction
        # Both stages, counts and preservation of existing observed values.
        assert await dhw_samples.insert_history(db.path, [*raw, (NOW - 60, 65, 0)], derived, lambda: True) == (1, 1)
        assert await dhw_samples.fetch(conn, 0) == [*derived, *raw, *original]
        assert await dhw_samples.insert_history(db.path, raw, derived, lambda: False) is None
    finally:
        await db.async_close()
