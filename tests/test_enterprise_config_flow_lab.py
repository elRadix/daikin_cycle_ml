"""Actual HA flow-manager witnesses for multi-source and model provenance."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import config_flow_p1p2
from custom_components.daikin_cycle_ml.const import (
    CONF_P1P2_MAP,
    CONF_P1P2_PREFIX,
    DOMAIN,
    SOURCE_SENSOR_ENTITY,
)
from custom_components.daikin_cycle_ml.dhw_usage import known_tank_litres
from tests.test_392_config_flow_all_models_e2e import STEP_INPUT, _set_source
from tests.test_512_p1p2_config_flow import _load, _run
from tests.test_config_flow_reconfigure import _init_reconfigure


@pytest.mark.parametrize("new_prefix", ["bridge9_", ""])
async def test_manual_second_bridge_selection_owns_hidden_meters_and_prefix(hass, new_prefix):
    original = _load(hass, "epra12eav3_bridge0")
    first = MockConfigEntry(
        domain=DOMAIN,
        data={
            "model": "epra12eav3",
            "source_type": "p1p2",
            CONF_P1P2_PREFIX: "bridge0_",
            CONF_P1P2_MAP: config_flow_p1p2.detect(hass).mapping,
        },
    )
    first.add_to_hass(hass)
    original_data = dict(first.data)
    for eid, value in original.items():
        if eid.endswith("meters_hours_compressor_heating"):
            continue  # ensure bridge0 is the first autodetected choice even for an empty prefix
        second = eid.replace("bridge0_", new_prefix)
        hass.states.async_set(
            second,
            value["state"],
            {"unit_of_measurement": value["unit"]} if value.get("unit") else {},
        )

    # Keep the first installation alive so autodetection sees two complete bridges.
    def select_second(mapping):
        return {key: eid.replace("bridge0_", new_prefix) for key, eid in mapping.items()}

    _, _, done = await _run(hass, "epra", "epra12eav3", edit=select_second)
    saved = done["data"]
    assert saved[CONF_P1P2_PREFIX] == new_prefix
    assert (
        saved[CONF_P1P2_MAP]["energy_produced_total"]
        == f"sensor.{new_prefix}meters_energy_produced_compressor_total"
    )
    assert saved[CONF_P1P2_MAP]["compressor_hz"] == f"sensor.{new_prefix}mode_compressor_rpm"
    assert hass.config_entries.async_get_entry(first.entry_id).data == original_data


async def test_manual_custom_role_map_does_not_import_an_unrelated_bridge(hass):
    _load(hass, "epra12eav3_bridge0")

    def select_custom(mapping):
        custom = {}
        for role, entity in mapping.items():
            state = hass.states.get(entity)
            eid = entity.split(".")[0] + ".custom_manual_" + role + "_chosen"
            hass.states.async_set(eid, state.state, state.attributes)
            custom[role] = eid
        return custom

    _, _, done = await _run(hass, "epra", "epra12eav3", edit=select_custom)
    saved = done["data"]
    assert saved[CONF_P1P2_PREFIX] is None
    assert "energy_produced_total" not in saved[CONF_P1P2_MAP]
    assert all(".custom_manual_" in entity for entity in saved[CONF_P1P2_MAP].values())


@pytest.mark.parametrize("kind", ["basic", "full"])
@pytest.mark.parametrize(
    "model,expected_litres", [("erga06eav3", None), ("epra12eav3", 230.0), ("epra08eav3", 230.0)]
)
async def test_reconfigure_changes_only_incompatible_old_indoor_model_evidence(
    hass, kind, model, expected_litres
):
    _set_source(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "source_sensor": SOURCE_SENSOR_ENTITY,
            "source_type": "monolithic",
            "model": "epra12eav3",
            "model_code": "ETVX12S23EJ6V",
        },
        options={},
    )
    entry.add_to_hass(hass)
    before = SimpleNamespace(entry=entry, options={})
    assert known_tank_litres(before) == 230.0
    with patch("custom_components.daikin_cycle_ml.async_setup_entry", return_value=True):
        result = await _init_reconfigure(hass, entry)
        flow = hass.config_entries.flow
        result = await flow.async_configure(
            result["flow_id"], {"next_step_id": "reconfigure_" + kind}
        )
        if kind == "full":
            result = await flow.async_configure(
                result["flow_id"],
                {
                    "family": "erga" if model.startswith("erga") else "epra",
                    "source_type": "monolithic",
                },
            )
        result = await flow.async_configure(
            result["flow_id"],
            {"source_sensor": SOURCE_SENSOR_ENTITY, "model": model, "attribute_mode": "auto"}
            if kind == "full"
            else {"source_sensor": SOURCE_SENSOR_ENTITY, "model": model},
        )
        if kind == "full":
            while result["type"] == "form":
                result = await flow.async_configure(
                    result["flow_id"], STEP_INPUT[result["step_id"]]
                )
        assert result["type"] == "abort"
        await hass.async_block_till_done()
    current = hass.config_entries.async_get_entry(entry.entry_id)
    assert current.data["model"] == model
    assert known_tank_litres(SimpleNamespace(entry=current, options={})) == expected_litres


async def test_reconfigure_new_typed_indoor_model_overrides_old_tank_evidence(hass):
    _set_source(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "source_sensor": SOURCE_SENSOR_ENTITY,
            "source_type": "monolithic",
            "model": "epra12eav3",
            "model_code": "ETVX12S23EJ6V",
        },
        options={},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.daikin_cycle_ml.async_setup_entry", return_value=True):
        flow = hass.config_entries.flow
        r = await _init_reconfigure(hass, entry)
        r = await flow.async_configure(r["flow_id"], {"next_step_id": "reconfigure_full"})
        r = await flow.async_configure(
            r["flow_id"], {"family": "ETVX12S18EJ6V", "source_type": "monolithic"}
        )
        r = await flow.async_configure(
            r["flow_id"],
            {
                "source_sensor": SOURCE_SENSOR_ENTITY,
                "model": "epra12eav3",
                "attribute_mode": "auto",
            },
        )
        while r["type"] == "form":
            r = await flow.async_configure(r["flow_id"], STEP_INPUT[r["step_id"]])
        assert r["type"] == "abort"
        await hass.async_block_till_done()
    current = hass.config_entries.async_get_entry(entry.entry_id)
    assert current.data["model_code"] == "ETVX12S18EJ6V"
    assert known_tank_litres(SimpleNamespace(entry=current, options={})) == 180.0


async def test_reconfigure_generated_title_still_tracks_compatible_model_change(hass):
    from custom_components.daikin_cycle_ml.config_flow import entry_title

    _set_source(hass)
    data = {
        "source_sensor": SOURCE_SENSOR_ENTITY,
        "source_type": "monolithic",
        "model": "epra12eav3",
        "model_code": "ETVX12S23EJ6V",
    }
    entry = MockConfigEntry(domain=DOMAIN, data=data, title=entry_title(data), options={})
    entry.add_to_hass(hass)
    with patch("custom_components.daikin_cycle_ml.async_setup_entry", return_value=True):
        flow = hass.config_entries.flow
        r = await _init_reconfigure(hass, entry)
        r = await flow.async_configure(r["flow_id"], {"next_step_id": "reconfigure_basic"})
        r = await flow.async_configure(
            r["flow_id"], {"source_sensor": SOURCE_SENSOR_ENTITY, "model": "epra08eav3"}
        )
        assert r["type"] == "abort"
        await hass.async_block_till_done()
    current = hass.config_entries.async_get_entry(entry.entry_id)
    assert current.title == entry_title(current.data)
    assert current.title != entry_title(data)
    assert current.data["model_code"] == data["model_code"]
