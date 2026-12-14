"""Fresh setup must not promote a legacy-only datasheet to a catalogue model."""
from __future__ import annotations

import pytest
import voluptuous as vol
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN, MODEL_BASISPROFIEL, MODEL_CUSTOM, SOURCE_SENSOR_ENTITY
from custom_components.daikin_cycle_ml.engine.model_catalog import FLAGGED_NON_CATALOGUE, resolve_model_text, setup_model_key
from custom_components.daikin_cycle_ml.engine.model_datasheets import get_datasheet
from tests.test_435_model_catalog import DS, _source

LEGACY = "epra04eav3"


def _field(result, name):
    key, selector = next((k, v) for k, v in result["data_schema"].schema.items() if k.schema == name)
    return key, {option["value"] for option in selector.config["options"]}


@pytest.mark.parametrize("family", ["epra", "EPGA", "erla"])
async def test_new_family_dropdown_and_default_exclude_legacy(hass, family):
    _source(hass)
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(info["flow_id"], {"family": family})
    key, options = _field(result, "model")
    assert not options & FLAGGED_NON_CATALOGUE
    assert key.default() in options
    if family == "epra":
        assert "epra12eav3" in options
    flow.async_abort(info["flow_id"])


@pytest.mark.parametrize("query", ["EPRA04EAV3", "EPRA04EAV37", "EPRA04EAV"])
async def test_typed_exact_and_alias_show_legacy_ineligibility(hass, query):
    _source(hass)
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(info["flow_id"], {"family": query})
    assert result["step_id"] == "user"
    assert result["errors"]["family"] == "model_unavailable"
    flow.async_abort(info["flow_id"])


async def test_detected_legacy_model_is_not_prefilled(hass):
    _source(hass)
    state = hass.states.get(SOURCE_SENSOR_ENTITY)
    hass.states.async_set(SOURCE_SENSOR_ENTITY, "Online", {**state.attributes, "Unit model": LEGACY.upper()})
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "user"})
    key, _ = _field(info, "family")
    assert key.default is vol.UNDEFINED
    flow.async_abort(info["flow_id"])


@pytest.mark.parametrize("payload", [
    {"model": LEGACY}, {"model": "EPRA04EAV37"}, {"model": "not_a_model"},
])
async def test_legacy_initial_payload_cannot_bypass_selection(hass, payload):
    _source(hass)
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(info["flow_id"], {**payload, "source_sensor": SOURCE_SENSOR_ENTITY})
    assert result["step_id"] == "user"
    assert result["errors"]["family"] == "model_unavailable"
    flow.async_abort(info["flow_id"])


@pytest.mark.parametrize(("family", "selected", "next_step"), [
    ("EPRA12EAV37", "epra12eav3", "attributes"),
    (MODEL_CUSTOM, None, "model_custom_info"),
])
async def test_supported_alias_and_explicit_custom_still_work(hass, family, selected, next_step):
    _source(hass)
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(info["flow_id"], {"family": family})
    payload = {"source_sensor": SOURCE_SENSOR_ENTITY}
    if selected:
        key, options = _field(result, "model")
        assert options == {selected} and key.default() == selected
        payload["model"] = selected
    result = await flow.async_configure(info["flow_id"], payload)
    assert result["step_id"] == next_step
    flow.async_abort(info["flow_id"])


@pytest.mark.parametrize("step", ["reconfigure_basic", "reconfigure_full"])
async def test_only_the_existing_legacy_model_stays_available_in_reconfigure(hass, step):
    _source(hass)
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": SOURCE_SENSOR_ENTITY, "model": LEGACY})
    entry.add_to_hass(hass)
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id})
    result = await flow.async_configure(info["flow_id"], {"next_step_id": step})
    if step == "reconfigure_full":
        result = await flow.async_configure(info["flow_id"], {"family": "epra"})
    key, options = _field(result, "model")
    assert options & FLAGGED_NON_CATALOGUE == {LEGACY}
    assert key.default() == LEGACY
    model = resolve_model_text(LEGACY)
    assert model.key == LEGACY and get_datasheet(DS, LEGACY)["verified"] is False
    assert entry.data["model"] == LEGACY
    flow.async_abort(info["flow_id"])


async def test_submit_guard_rejects_nonselectable_model_even_without_selector_validation(hass):
    _source(hass)
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(info["flow_id"], {"family": "epra"})
    wizard = flow._progress[result["flow_id"]]
    result = await wizard.async_step_model({"model": LEGACY, "source_sensor": SOURCE_SENSOR_ENTITY})
    assert result["step_id"] == "model" and result["errors"]["model"] == "model_unavailable"
    assert wizard._data.get("model") != LEGACY
    flow.async_abort(info["flow_id"])


async def test_legacy_reconfigure_submit_preserves_exact_model(hass, monkeypatch):
    from unittest.mock import AsyncMock

    _source(hass)
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": SOURCE_SENSOR_ENTITY, "model": LEGACY})
    entry.add_to_hass(hass)
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id})
    result = await flow.async_configure(info["flow_id"], {"next_step_id": "reconfigure_basic"})
    wizard = flow._progress[result["flow_id"]]
    rejected = await wizard.async_step_reconfigure_basic({"model": "epra06eav3", "source_sensor": SOURCE_SENSOR_ENTITY})
    assert rejected["errors"]["model"] == "model_unavailable"
    monkeypatch.setattr(hass.config_entries, "async_reload", AsyncMock())
    result = await flow.async_configure(info["flow_id"], {"model": LEGACY, "source_sensor": SOURCE_SENSOR_ENTITY})
    assert result["type"] == "abort" and result["reason"] == "reconfigure_successful"
    assert hass.config_entries.async_get_entry(entry.entry_id).data["model"] == LEGACY


async def test_explicit_alias_cannot_promote_legacy_record(hass, monkeypatch):
    from custom_components.daikin_cycle_ml.engine import model_catalog

    _source(hass)
    monkeypatch.setitem(model_catalog.MODEL_ALIASES, "epra04example", LEGACY)
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(info["flow_id"], {"family": "EPRA04EXAMPLE"})
    assert result["errors"]["family"] == "model_unavailable"
    flow.async_abort(info["flow_id"])

@pytest.mark.parametrize("model", sorted(FLAGGED_NON_CATALOGUE))
async def test_every_legacy_record_is_rejected_by_new_setup(hass, model):
    _source(hass)
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(info["flow_id"], {"family": model.upper()})
    assert result["step_id"] == "user" and result["errors"]["family"] == "model_unavailable"
    flow.async_abort(info["flow_id"])


@pytest.mark.parametrize("family", [MODEL_BASISPROFIEL, MODEL_CUSTOM])
async def test_legacy_direct_model_rejected_in_basic_and_custom_steps(hass, family):
    _source(hass)
    flow = hass.config_entries.flow
    info = await flow.async_init(DOMAIN, context={"source": "user"})
    info = await flow.async_configure(info["flow_id"], {"family": family})
    result = await flow.async_configure(info["flow_id"], {"model": LEGACY, "source_sensor": SOURCE_SENSOR_ENTITY})
    assert result["step_id"] == "user" and result["errors"]["family"] == "model_unavailable"
    flow.async_abort(info["flow_id"])


def test_model_setup_rejects_malformed_non_string():
    assert setup_model_key({"model": "epra12eav3"}) is None
