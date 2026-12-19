"""Preserve EVLQ registry settings and Recorder history when the source starts late."""
from __future__ import annotations

from pathlib import Path

import pytest
from homeassistant.components.recorder.db_schema import States, StatesMeta
from homeassistant.const import STATE_ON, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import async_initialize_recorder, get_instance
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from sqlalchemy import select

from custom_components.daikin_cycle_ml import const as k
from custom_components.daikin_cycle_ml.binary_sensor import BINARY_SENSOR_DEFS
from custom_components.daikin_cycle_ml.engine import p1p2
from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS
from tests.test_512_p1p2_e2e import _load
from tests.test_v2_flap_recovery_e2e import _full_attrs
from tests.test_v2_ha_lifecycle_e2e import _set_mono_state

COMPOSITE = "sensor.althermasensors"
CUSTOM = "binary_sensor.audit_boiler_custom"


@pytest.mark.parametrize(
    ("source", "model", "partial"),
    [
        ("monolithic", "evlq08cv3", False),
        ("monolithic", "evlq08cv3", True),
        ("p1p2", "evlq08cv3", False),
        ("p1p2", "evlq08cv3", True),
        ("monolithic", "epra12eav3", False),
    ],
)
async def test_hybrid_entities_survive_delayed_telemetry(
    hass: HomeAssistant, tmp_path: Path, source: str, model: str, partial: bool,
) -> None:
    hass.config.config_dir = str(tmp_path)
    (tmp_path / ".storage").mkdir()
    async_initialize_recorder(hass)
    assert await async_setup_component(hass, "recorder", {
        "recorder": {"commit_interval": 0, "db_url": f"sqlite:///{tmp_path / 'collector.db'}"},
    })
    await hass.async_start()
    recorder = get_instance(hass)
    data = {"model": model, "source_type": source}
    bridge_ids = tuple(_load(hass, "evlq08cv3_hybrid_hc")) if source == "p1p2" else (COMPOSITE,)
    if source == "p1p2":
        data[k.CONF_P1P2_MAP] = p1p2.detect(bridge_ids).mapping
    else:
        data["source_sensor"] = COMPOSITE

    def feed(active: bool) -> None:
        if source == "p1p2":
            _load(hass, "evlq08cv3_hybrid_hc")
            hass.states.async_set("binary_sensor.hc_mode_gasboiler_active", "on" if active else "off")
        else:
            _set_mono_state(hass, {
                **_full_attrs(), k.ATTR_INV_FREQUENCY_RPS: 25, k.ATTR_BOILER_OPERATION_DEMAND: active,
            })

    entry = MockConfigEntry(domain=k.DOMAIN, entry_id="hybrid_audit", data=data)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    hybrid = model == "evlq08cv3"
    prefix = f"{k.DOMAIN}_{entry.entry_id}_"
    keys = {
        prefix + spec["key"]
        for spec in (*SENSOR_DEFS, *BINARY_SENSOR_DEFS) if spec.get("requires_hybrid")
    }
    assert len(keys) == 7

    def rows() -> dict:
        return {
            row.unique_id: row for row in er.async_entries_for_config_entry(registry, entry.entry_id)
            if row.unique_id in keys
        }

    def identity() -> dict:
        return {key: (row.entity_id, row.name, row.disabled_by) for key, row in rows().items()}

    def history() -> list:
        with recorder.get_session() as session:
            return [
                tuple(record) for record in session.execute(
                    select(States.state_id, States.state)
                    .join(StatesMeta, States.metadata_id == StatesMeta.metadata_id)
                    .where(StatesMeta.entity_id == CUSTOM)
                    .order_by(States.state_id)
                )
            ]

    if hybrid:
        signal = registry.async_get_or_create(
            "binary_sensor", k.DOMAIN, prefix + "boiler_operation_demand",
            suggested_object_id="audit_boiler_custom", config_entry=entry,
        )
        registry.async_update_entity(signal.entity_id, name="My boiler")
    feed(True)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert set(rows()) == (keys if hybrid else set())
    before = []
    if hybrid:
        assert hass.states.is_state(CUSTOM, STATE_ON)
        await recorder.async_block_till_done()
        before = await recorder.async_add_executor_job(history)
        assert before[-1][1] == STATE_ON
    original = identity()

    assert await hass.config_entries.async_unload(entry.entry_id)
    for entity_id in bridge_ids:
        hass.states.async_remove(entity_id)
    if partial:
        if source == "p1p2":
            # A non-critical boiler status alone must not qualify a snapshot.
            hass.states.async_set("binary_sensor.hc_mode_gasboiler_active", "on")
        else:
            _set_mono_state(hass, {k.ATTR_BOILER_OPERATION_DEMAND: True})
    assert await hass.config_entries.async_setup(entry.entry_id)
    try:
        await hass.async_block_till_done()
        assert identity() == original
        if hybrid:
            assert hass.states.is_state(CUSTOM, STATE_UNKNOWN)
            assert hass.states.get(rows()[prefix + "boiler_dhw_demand"].entity_id) is None
        feed(True)
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert identity() == original
        if hybrid:
            assert hass.states.is_state(CUSTOM, STATE_ON)
            await recorder.async_block_till_done()
            after = await recorder.async_add_executor_job(history)
            assert after[:len(before)] == before
            # Unload may record unavailable, but the missing feed must not record a false off.
            assert [value for _, value in after[len(before):] if value != "unavailable"] == [
                STATE_UNKNOWN, STATE_ON,
            ]
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)
