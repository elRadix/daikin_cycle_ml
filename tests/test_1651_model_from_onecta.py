"""#1651: Onecta names the outdoor unit, ESPAltherma the indoor unit: the model is detected and offered as a fix."""
from __future__ import annotations

import pytest
from homeassistant.components.repairs import ConfirmRepairFlow
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import repairs
from custom_components.daikin_cycle_ml.engine.model_catalog import (
    detected_unit_model,
    model_check,
    onecta_unit_models,
)

GATEWAY = "60555ce9-f7e3-417e-90d0-c7626f7a8aee"


def onecta(hass, outdoor="EPRA12EAV3", indoor="ETVX12S23EJ6V", gateway=GATEWAY):
    """The device tree of Daikin Onecta 6.2 on a live EPRA12EAV3."""
    config = MockConfigEntry(domain="daikin_onecta")
    config.add_to_hass(hass)
    devices = dr.async_get(hass)
    gateway_device = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("daikin_onecta", gateway)}, model="BRP069A78")
    for part, model in (("outdoorUnit", outdoor), ("indoorUnitHydro", indoor)):
        if model:
            child = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("daikin_onecta", f"{gateway}_{part}")}, model=model)
            devices.async_update_device(child.id, via_device_id=gateway_device.id)


async def test_onecta_names_the_outdoor_unit(hass):
    assert onecta_unit_models(hass) == ("", "")
    onecta(hass)
    assert onecta_unit_models(hass) == ("EPRA12EAV3", "ETVX12S23EJ6V")
    assert detected_unit_model(hass) == "EPRA12EAV3"
    # ESPAltherma reads the same indoor unit: they agree.
    hass.states.async_set("sensor.espaltherma_unit_model", "ETVX12S23EJ6V")
    assert detected_unit_model(hass) == "EPRA12EAV3"
    check = model_check(hass, "epra08eav3")
    assert (check["unit_model"], check["candidates"], check["matches"]) == ("EPRA12EAV3", ["epra12eav3"], False)


async def test_two_heat_pumps_disagree_and_nothing_is_detected(hass):
    onecta(hass)
    hass.states.async_set("sensor.espaltherma_unit_model", "EHBX08EF6V")
    assert detected_unit_model(hass) == ""


async def test_two_onecta_units_name_no_model(hass):
    onecta(hass)
    onecta(hass, "EPRA08EAV3", "ETVX08S23EJ6V", gateway="second")
    assert onecta_unit_models(hass) == ("", "")


async def test_without_an_indoor_unit_the_outdoor_unit_counts(hass):
    onecta(hass, indoor="")
    assert onecta_unit_models(hass) == ("EPRA12EAV3", "")
    assert detected_unit_model(hass) == "EPRA12EAV3"


async def test_an_unknown_outdoor_code_leaves_espaltherma(hass):
    onecta(hass, outdoor="XYZ123")
    hass.states.async_set("sensor.espaltherma_unit_model", "ETVX12S23EJ6V")
    assert detected_unit_model(hass) == "ETVX12S23EJ6V"


def test_without_a_device_registry_onecta_names_nothing():
    assert onecta_unit_models(object()) == ("", "")


@pytest.mark.parametrize(("configured", "candidates", "fix"), [
    ("epra08eav3", ["epra12eav3"], "epra12eav3"),
    ("epra08eav3", ["epra08eav3", "epra10eav3"], ""),         # the user chooses
    ("epra12eav3", ["evlq08cv3"], ""),                        # all-electric to hybrid: a reconfigure
])
def test_one_fitting_model_can_be_taken_over(configured, candidates, fix):
    assert repairs.fixable_model(configured, candidates) == fix


async def test_the_fix_takes_over_the_model(hass, monkeypatch):
    entry = MockConfigEntry(domain="daikin_cycle_ml", data={"model": "epra08eav3"}, title="Daikin EPRA08EAV3")
    entry.add_to_hass(hass)
    reloads = []
    monkeypatch.setattr(hass.config_entries, "async_schedule_reload", reloads.append)
    flow = await repairs.async_create_fix_flow(hass, f"model_mismatch_{entry.entry_id}",
                                               {"entry_id": entry.entry_id, "model": "epra12eav3"})
    flow.hass = hass
    shown = await flow.async_step_init()
    assert shown["step_id"] == "confirm" and shown["description_placeholders"]["model"]
    done = await flow.async_step_confirm({})
    assert done["type"] == "create_entry"
    assert entry.data["model"] == "epra12eav3" and reloads == [entry.entry_id]


async def test_a_removed_entry_ends_the_fix(hass):
    flow = await repairs.async_create_fix_flow(hass, "model_mismatch_gone", {"entry_id": "gone", "model": "epra12eav3"})
    flow.hass = hass
    assert (await flow.async_step_confirm())["reason"] == "entry_gone"


async def test_other_issues_get_a_plain_confirmation(hass):
    assert isinstance(await repairs.async_create_fix_flow(hass, "something_else", None), ConfirmRepairFlow)


async def test_an_automatic_title_follows_the_model(hass, monkeypatch):
    from custom_components.daikin_cycle_ml.config_flow import entry_title

    data = {"model": "epra08eav3"}
    entry = MockConfigEntry(domain="daikin_cycle_ml", data=data, title=entry_title(data))
    entry.add_to_hass(hass)
    monkeypatch.setattr(hass.config_entries, "async_schedule_reload", lambda entry_id: None)
    flow = repairs.ModelFixFlow(entry.entry_id, "epra12eav3")
    flow.hass = hass
    await flow.async_step_confirm({})
    assert entry.title == entry_title({"model": "epra12eav3"}) != entry_title(data)


async def test_the_repair_offers_the_reported_model(hass):
    from types import SimpleNamespace as NS

    from homeassistant.helpers import issue_registry as ir

    onecta(hass)
    entry = MockConfigEntry(domain="daikin_cycle_ml", entry_id="one", data={"model": "epra08eav3"})
    entry.add_to_hass(hass)
    repairs._check_model_mismatch(hass, entry.entry_id, NS(entry=entry, source_type=None))
    issue = ir.async_get(hass).async_get_issue("daikin_cycle_ml", "model_mismatch_one")
    assert issue.is_fixable and issue.data == {"entry_id": "one", "model": "epra12eav3"}
    assert issue.translation_key == "model_mismatch_fixable"
