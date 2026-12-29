"""HA public options-flow manager across real registered synthetic adapters."""

from unittest.mock import patch

import pytest

from custom_components.daikin_cycle_ml.native_pairing import administer
from homeassistant.helpers import entity_registry as er
from tests.test_1338_native_pairing import _esp, _onecta, _setup
from tests.test_1461_p1p2_review import site


def fixture(hass, backend):
    if backend == "p1p2":
        bridge = site(hass)
        return bridge.entry, "p1p2-heating_offset", bridge.target, bridge.readback
    entry, _, _ = _setup(hass)
    if backend == "onecta":
        _, _, pick = _onecta(hass)
    else:
        _, pick = _esp(hass)
    return entry, pick["backend"] + "-" + pick["operation"], pick["target"], pick["feedback"]


async def open_review(hass, entry, route, target):
    flows = hass.config_entries.options
    result = await flows.async_init(entry.entry_id)
    fid = result["flow_id"]
    result = await flows.async_configure(fid, user_input={"next_step_id": "controllers"})
    assert "native_pairing" in result["menu_options"]
    result = await flows.async_configure(fid, user_input={"next_step_id": "native_pairing"})
    assert result["step_id"] == "native_pairing"
    result = await flows.async_configure(fid, user_input={"route": route})
    assert result["step_id"] == "native_pairing_target"
    expected = result["data_schema"].schema
    assert target in next(
        v.config["include_entities"] for k, v in expected.items() if str(k) == "target"
    )
    result = await flows.async_configure(fid, user_input={"target": target})
    assert result["step_id"] == "native_pairing_confirm"
    return flows, fid, result


@pytest.mark.parametrize("language", ["en", "nl", "fr", "it", "de", "pl"])
@pytest.mark.parametrize("backend", ["p1p2", "onecta", "espaltherma_v2"])
async def test_native_options_confirm_all_adapters_in_each_language(hass, language, backend):
    hass.config.language = language
    entry, route, target, feedback = fixture(hass, backend)
    before = dict(entry.options)
    with patch.object(
        type(hass.services), "async_call", wraps=hass.services.async_call
    ) as services:
        flows, fid, result = await open_review(hass, entry, route, target)
        assert result["description_placeholders"]["feedback"] == feedback
        assert (
            result["description_placeholders"]["note"]
            and "component.daikin_cycle_ml" not in result["description_placeholders"]["note"]
        )
        result = await flows.async_configure(fid, user_input={"same_physical_pump": False})
        assert result["errors"]["same_physical_pump"] == "native_pairing_confirm_required"
        result = await flows.async_configure(fid, user_input={"same_physical_pump": True})
        assert result["type"] == "create_entry" and result["data"] == before
        await hass.async_block_till_done()
        services.assert_not_called()
    route_result = await administer(hass, entry, "read-only", {"action": "list"})
    assert route_result["routes"][0]["can_write"] is False
    assert route_result["routes"][0]["status"] == "needs_commissioning"


@pytest.mark.parametrize("backend", ["p1p2", "onecta", "espaltherma_v2"])
@pytest.mark.parametrize("cut", ["abort", "feedback_removed", "target_renamed"])
async def test_native_options_confirmation_is_rechecked_after_cancel_or_registry_change(
    hass, backend, cut
):
    entry, route, target, feedback = fixture(hass, backend)
    with patch.object(
        type(hass.services), "async_call", wraps=hass.services.async_call
    ) as services:
        flows, fid, result = await open_review(hass, entry, route, target)
        if cut == "abort":
            flows.async_abort(fid)
        else:
            if cut == "feedback_removed":
                er.async_get(hass).async_remove(feedback)
                hass.states.async_remove(feedback)
            else:
                renamed = target.split(".")[0] + ".qa_renamed_target"
                er.async_get(hass).async_update_entity(target, new_entity_id=renamed)
            result = await flows.async_configure(fid, user_input={"same_physical_pump": True})
            assert result["type"] == "abort" and result["reason"] == "native_pairing_expired"
        await hass.async_block_till_done()
        services.assert_not_called()
    assert (await administer(hass, entry, "read-only", {"action": "list"}))["routes"] == []


async def test_p1p2_registered_but_offline_feedback_can_only_be_physically_reviewed(hass):
    entry, route, target, feedback = fixture(hass, "p1p2")
    flows, fid, _ = await open_review(hass, entry, route, target)
    hass.states.async_remove(feedback)
    result = await flows.async_configure(fid, user_input={"same_physical_pump": True})
    assert result["type"] == "create_entry"  # identity review can be done without fresh data
    saved = (await administer(hass, entry, "read-only", {"action": "list"}))["routes"][0]
    assert saved["can_write"] is False
    assert saved["status"] == "needs_commissioning"
    assert "feedback_stale_or_untrusted" in saved["diagnostic"]["blockers"]
