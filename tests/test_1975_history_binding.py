"""#1975: exact history source binding and durable WAL retention."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.const import (
    ATTR_DHW_TANK_TEMP,
    DEFAULT_INDIVIDUAL_PREFIX,
    DOMAIN,
)
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.dhw_history_repair import MARKER as REPAIR_MARKER
from custom_components.daikin_cycle_ml.engine import p1p2
from custom_components.daikin_cycle_ml.engine.espaltherma_v2.slug import make_json_key
from custom_components.daikin_cycle_ml.storage import control_savings_store, dhw_samples
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_512_p1p2_e2e import _load
from tests.test_v2_ha_lifecycle_e2e import _set_v2_entities

V2 = DEFAULT_INDIVIDUAL_PREFIX + make_json_key(ATTR_DHW_TANK_TEMP)
P1 = "sensor.bridge0_dhw_temperature_r5t_dhw_tank"
DECOY = "sensor.another_heatpump_dhw_tank_temp_r5t"

def _coord(hass, data):
    entry = MockConfigEntry(domain=DOMAIN, data={"model": "epra12eav3", **data})
    entry.add_to_hass(hass)
    return DaikinCycleMLCoordinator(hass, entry)

@pytest.mark.parametrize("prefix", [DEFAULT_INDIVIDUAL_PREFIX, DEFAULT_INDIVIDUAL_PREFIX.removeprefix("sensor.")])
async def test_v2_history_is_the_canonical_probe(hass, prefix):
    _set_v2_entities(hass)
    hass.states.async_set(V2, "48", {"unit_of_measurement": "°C"})
    hass.states.async_set(DECOY, "65")
    hass.states.async_set("sensor.espaltherma_other_r5t", "65")
    c = _coord(hass, {"source_type": "individual", "individual_prefix": prefix})
    assert du.history_entity(hass, c) == (V2, False)
    hass.states.async_set(V2, "unavailable")
    assert du.history_entity(hass, c) is None

@pytest.mark.parametrize("saved", [False, True])
async def test_p1p2_history_is_the_selected_bridge(hass, saved):
    dump = _load(hass, "epra12eav3_bridge0")
    data = {"source_type": "p1p2"}
    if saved:
        data["p1p2_map"] = p1p2.detect(dump).mapping
        data["p1p2_prefix"] = "bridge0_"
    hass.states.async_set(DECOY, "65")
    c = _coord(hass, data)
    assert du.history_entity(hass, c) == (P1, False)
    hass.states.async_set(P1, "unavailable")
    assert du.history_entity(hass, c) is None

async def test_p1p2_saved_custom_entity_never_borrows_a_named_probe(hass):
    probe = "sensor.selected_water_temperature"
    hass.states.async_set(probe, "48", {"unit_of_measurement": "°C"})
    hass.states.async_set(DECOY, "65")
    c = _coord(hass, {"source_type": "p1p2", "p1p2_map": {"dhw_tank": probe}})
    assert du.history_entity(hass, c) == (probe, False)
    hass.states.async_remove(probe)
    assert du.history_entity(hass, c) is None

async def test_auto_uses_the_selected_source_not_an_unrelated_composite(hass):
    _set_v2_entities(hass)
    hass.states.async_set(V2, "48", {"unit_of_measurement": "°C"})
    hass.states.async_set("sensor.althermasensors", "Online", {ATTR_DHW_TANK_TEMP: 65})
    c = _coord(hass, {"source_type": "auto"})
    c._source_resolution = {"chosen": "individual"}
    assert du.history_entity(hass, c) == (V2, False)
    c._source_resolution = {"chosen": "monolithic"}
    assert du.history_entity(hass, c) == ("sensor.althermasensors", True)

async def test_v2_onboarding_default_matches_preview(hass):
    _set_v2_entities(hass)
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    default = next(k.default() for k in r["data_schema"].schema if str(k) == "source_type")
    assert default == r["description_placeholders"]["suggestion"] == "individual"

async def test_wal_prune_works_with_older_open_read(tmp_path: Path):
    db = CycleDB(str(tmp_path / "retention.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        await db.async_set_model_state("energy_acc.2000-01-01", 1)
        await db.async_set_model_state("runtime_acc.2000-01-01", 2)
        conn = db._require()
        cursor = await conn.execute("SELECT key FROM model_state ORDER BY key")
        try:
            assert await cursor.fetchone()
            with sqlite3.connect(db.path) as other:
                other.execute("INSERT INTO model_state VALUES ('native_receipt','1',1)")
            assert await db.async_prune_model_state(retention_days=400) == 2
        finally:
            await cursor.close()
        assert await db.async_get_model_state("energy_acc.2000-01-01") is None
        assert await db.async_get_model_state("runtime_acc.2000-01-01") is None
        assert await db.async_get_model_state("native_receipt") == 1
        assert await db.async_prune_model_state(retention_days=400) == 0
    finally:
        await db.async_close()
    with sqlite3.connect(db.path) as other:
        assert other.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

async def test_prune_does_not_commit_an_existing_transaction(tmp_path: Path):
    db = CycleDB(str(tmp_path / "transaction.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        await conn.execute("INSERT INTO model_state VALUES ('energy_acc.2000-01-01','1',1)")
        assert conn.in_transaction
        assert await db.async_prune_model_state() == 1
        assert conn.in_transaction
        await conn.rollback()
        assert await db.async_get_model_state("energy_acc.2000-01-01") is None
    finally:
        await db.async_close()

async def test_existing_savings_schema_never_upgrades_a_stale_wal_reader(tmp_path: Path):
    db = CycleDB(str(tmp_path / "savings.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        await control_savings_store.migrate_v37(conn)
        await db.async_set_model_state("first", 1)
        await db.async_set_model_state("second", 2)
        cursor = await conn.execute("SELECT key FROM model_state ORDER BY key")
        try:
            assert await cursor.fetchone()
            with sqlite3.connect(db.path) as other:
                other.execute("INSERT INTO model_state VALUES ('third','1',1)")
            assert not await control_savings_store.migrate_v37(conn)
        finally:
            await cursor.close()
        assert await control_savings_store.exists(conn)
        assert not conn.in_transaction
    finally:
        await db.async_close()

async def test_repair_and_prefill_do_not_mix_a_new_source(hass, tmp_path, monkeypatch):
    _set_v2_entities(hass)
    hass.states.async_set(V2, "48")
    c = _coord(hass, {"source_type": "individual", "individual_prefix": DEFAULT_INDIVIDUAL_PREFIX})
    db = CycleDB(str(tmp_path / "history.db"), journal_mode="wal")
    await db.async_initialize()
    c.db = db
    try:
        await dhw_samples.migrate_v36(db._require())
        await dhw_samples.insert(db._require(), [(1_800_000_000, 65, 0)])
        await db.async_set_model_state(dhw_samples.BACKFILL_MARKER,
                                       {"completed": True, "entity": DECOY, "attribute": False})
        u = du.DhwUsage(hass, c)
        observed = AsyncMock(return_value=[])
        monkeypatch.setattr(du, "_recorder_points", observed)
        assert not await u.repair.async_run(1_800_000_060)
        await db.async_set_model_state(REPAIR_MARKER, {"completed": True})
        assert not await u.prefill.async_run(1_800_000_060)
        observed.assert_not_awaited()
        assert await dhw_samples.fetch(db._require(), 0) == [(1_800_000_000, 65, 0)]
    finally:
        await db.async_close()


async def test_auto_before_first_resolution_uses_coordinator_or_waits(hass):
    from types import SimpleNamespace
    from unittest.mock import Mock

    _set_v2_entities(hass)
    hass.states.async_set(V2, "48", {"unit_of_measurement": "°C"})
    hass.states.async_set(DECOY, "65")
    c = _coord(hass, {"source_type": "auto"})
    c._source_resolution = {}
    assert du.history_entity(hass, c) == (V2, False)
    # Legacy/test callers without an available resolver must wait rather than
    # substitute another tank based on its name.
    pending = SimpleNamespace(source_type="auto", source_entity=None, _source_resolution={})
    assert du.history_entity(hass, pending) is None
    pending._resolve_auto_source = Mock(return_value=SimpleNamespace(chosen="auto"))
    assert du.history_entity(hass, pending) is None
    pending._resolve_auto_source.assert_called_once_with()


@pytest.mark.parametrize("state,restored", [("unavailable", False), ("unknown", False), ("Online", True)])
async def test_monolithic_history_rejects_stale_probe_even_with_temperature(hass, state, restored):
    c = _coord(hass, {"source_type": "monolithic", "source_sensor": "sensor.althermasensors"})
    hass.states.async_set(DECOY, "65")
    hass.states.async_set("sensor.althermasensors", state, {ATTR_DHW_TANK_TEMP: 65, "restored": restored})
    assert du.history_entity(hass, c) is None
    hass.states.async_set("sensor.althermasensors", "Online", {ATTR_DHW_TANK_TEMP: 48})
    assert du.history_entity(hass, c) == ("sensor.althermasensors", True)
