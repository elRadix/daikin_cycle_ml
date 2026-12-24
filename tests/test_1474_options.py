"""Read-only Options review using HA registries and each supported adapter."""
from __future__ import annotations

import re

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
from custom_components.daikin_cycle_ml.native_pairing import _preview_reason, review_candidates
from tests.test_1334_adapter_isolation import _role
from tests.test_1338_native_pairing import _esp, _onecta, _setup
from tests.test_1461_p1p2_review import site


def options(hass, entry):
    flow = DaikinCycleMLOptionsFlow()
    flow.hass, flow.handler, flow.flow_id = hass, entry.entry_id, "options"
    return flow


@pytest.mark.parametrize("language", ["en", "nl", "fr", "it", "de", "pl"])
async def test_offset_review(hass, freezer, language):
    entry, _, _ = _setup(hass)
    flow = options(hass, entry)
    hass.config.language = language
    route = "onecta-heating_offset"
    initial = await flow.async_step_native_pairing()
    assert "target" not in initial["data_schema"].schema
    none = await flow.async_step_native_pairing({"route": route})
    assert none["description_placeholders"]["preview"] and not none["data_schema"].schema
    cloud, mode, pick = _onecta(hass)
    target, sensor = pick["target"], pick["feedback"]
    _role(hass, cloud, "number", "unrelated", "unrelated")
    show = flow.async_step_native_pairing_target
    ready = await show({})
    assert ready["data_schema"].schema["target"].config["include_entities"] == [target]
    assert "ESPAltherma" in ready["description_placeholders"]["operation"]
    confirm = await show({"target": target})
    # A P1/P2 bridge may confirm the offset (#1561). Its write budget says nothing about Onecta.
    assert not re.search(r"budget|quota", confirm["description_placeholders"]["note"], re.I)
    assert "Onecta" in confirm["description_placeholders"]["note"]
    assert (await show({"target": "number.unrelated"}))["errors"]["base"] == "pair_changed"

    async def blocked(code):
        failed = await show({"target": target})
        assert failed["errors"]["base"] == "pair_" + code
        assert not failed["data_schema"].schema and flow._pairing_request is None
        return failed["description_placeholders"]["preview"]

    hass.states.async_set(mode, "fixed")
    await blocked("zone")
    freezer.tick(121)
    hass.states.async_set(mode, "weather_dependent", force_update=True)
    aged = await show({})                      # #1527: an old report does not block connecting
    assert "121.0 s" in aged["description_placeholders"]["preview"]
    assert (await show({"target": target}))["step_id"] == "native_pairing_confirm"
    hass.states.async_set(sensor, "2", {"unit_of_measurement": "K"})
    await blocked("mismatch")
    hass.states.async_set(sensor, "1", {"unit_of_measurement": "°C"})
    await blocked("mismatch")
    hass.states.async_set(sensor, "1", {"unit_of_measurement": "K", "assumed_state": True})
    await blocked("untrusted")
    hass.states.async_remove(sensor)
    await blocked("unavailable")
    er.async_get(hass).async_remove(sensor)
    await blocked("missing")
    for name in ("left", "right"):
        _role(hass, cloud, "sensor", name, "leaving_water_offset_feedback")
    await blocked("ambiguous")


async def test_other_adapters(hass, freezer):
    entry, _, _ = _setup(hass)
    flow = options(hass, entry)
    _, esp = _esp(hass)
    confirm = await flow.async_step_native_pairing({"route": "espaltherma_v2-hot_water_target", "target": esp["target"]})
    assert "RAM" in confirm["description_placeholders"]["note"]
    assert not review_candidates(hass, entry, "espaltherma_v2-heating_target")
    assert not review_candidates(hass, entry, "onecta-hot_water_boost")
    bridge = site(hass)
    flow = options(hass, bridge.entry)
    freezer.tick(121)
    result = await flow.async_step_native_pairing({"route": "p1p2-heating_offset", "target": bridge.target})
    assert "121.0" in result["description_placeholders"]["note"]
    assert "P1/P2" in result["description_placeholders"]["note"]
    assert _preview_reason("competing_owner", None, None) == "owner"
    assert _preview_reason("invalid_write_budget", None, None) == "budget"


async def test_offset_without_a_registered_device_cannot_claim_a_sensor(hass):
    """A matching name on an unbound number must not borrow a pump's feedback."""
    entry, _, _ = _setup(hass)
    _, _, pick = _onecta(hass)
    er.async_get(hass).async_update_entity(pick["target"], device_id=None)
    route = "onecta-heating_offset"
    candidate, = review_candidates(hass, entry, route)
    assert not candidate["feedback"] and not candidate["selectable"]
    flow = options(hass, entry)
    result = await flow.async_step_native_pairing({"route": route, "target": pick["target"]})
    assert result["errors"]["base"] == "pair_missing"
    assert not result["data_schema"].schema and flow._pairing_request is None


async def test_options_manager_rechecks_then_confirms_without_services(hass, freezer):
    """Use HA's public menu and form API with a synthetic Onecta device."""
    from unittest.mock import patch
    entry, _, _ = _setup(hass)
    cloud, mode, pick = _onecta(hass)
    target, sensor = pick["target"], pick["feedback"]
    original = dict(entry.options)
    flows = hass.config_entries.options
    with patch.object(type(hass.services), "async_call", wraps=hass.services.async_call) as services:
        start = await flows.async_init(entry.entry_id)
        fid = start["flow_id"]
        assert "controllers" in start["menu_options"]

        async def submit(**fields):
            return await flows.async_configure(fid, user_input=fields)

        overview = await submit(next_step_id="controllers")
        assert overview["menu_options"] == ["controllers_heating", "controllers_room", "controllers_water", "native_pairing"]
        op = await submit(next_step_id="native_pairing")
        assert op["step_id"] == "native_pairing"
        hass.states.async_set(sensor, "unavailable")
        hold = await submit(route="onecta-heating_offset")
        assert "unavailable" in hold["description_placeholders"]["preview"]
        assert not hold["data_schema"].schema
        hass.states.async_set(sensor, "1", {"unit_of_measurement": "K"})
        freezer.tick(121)
        hass.states.async_set(mode, "weather_dependent", force_update=True)
        stale = await submit()
        assert "121.0 s" in stale["description_placeholders"]["preview"] and stale["data_schema"].schema   # #1527
        hass.states.async_set(sensor, "2", {"unit_of_measurement": "K"})
        hass.states.async_set(target, "1", force_update=True)
        mismatch = await submit()
        assert "disagree" in mismatch["description_placeholders"]["preview"]
        hass.states.async_set(sensor, "1", {"unit_of_measurement": "K"})
        reg = er.async_get(hass)
        backup = reg.async_get(sensor)
        reg.async_update_entity(sensor, device_id=None)
        missing = await submit()
        assert "No independent sensor" in missing["description_placeholders"]["preview"]
        reg.async_update_entity(sensor, device_id=backup.device_id)
        other = reg.async_get_or_create("sensor", "daikin_onecta", "another_offset_feedback",
            config_entry=cloud[0], device_id=backup.device_id, translation_key="leaving_water_offset_feedback")
        ambiguous = await submit()
        assert "Several sensors" in ambiguous["description_placeholders"]["preview"]
        reg.async_remove(other.entity_id)
        ready = await submit()
        assert ready["data_schema"].schema["target"].config["include_entities"] == [target]
        review = await submit(target=target)
        assert review["step_id"] == "native_pairing_confirm" and "budget" not in review["description_placeholders"]["note"]
        refusal = await submit(same_physical_pump=False)
        assert "same_physical_pump" in refusal["errors"]
        saved = await submit(same_physical_pump=True)
        assert saved["type"] == "create_entry" and dict(entry.options) == original
        services.assert_not_called()


async def test_planner_reports_absence_and_duplicates_without_identifiers(hass):
    from types import SimpleNamespace
    from custom_components.daikin_cycle_ml.native_background import Blocked, blocked_check, feedback

    cloud, _, pick = _onecta(hass)
    er.async_get(hass).async_remove(pick["feedback"])
    runtime = SimpleNamespace(hass=hass)

    def check():
        with pytest.raises(Blocked, match="missing_or_ambiguous_feedback") as failure:
            feedback(runtime, "onecta", pick["target"])
        return blocked_check(failure.value)

    expected = {"state": "blocked", "reason": "missing_or_ambiguous_feedback",
                "feedback_status": "missing", "backend": "onecta"}
    assert check() == expected
    for name in ("left", "right"):
        _role(hass, cloud, "sensor", name, "leaving_water_offset_feedback")
    assert check() == dict(expected, feedback_status="ambiguous")
    other = _role(hass, cloud, "number", "other", "other")
    with pytest.raises(Blocked) as failure:
        feedback(runtime, "espaltherma_v2", other)
    assert "backend" not in blocked_check(failure.value)
    assert blocked_check(Blocked("unverified_source")) == {"state": "blocked", "reason": "unverified_source"}
    assert blocked_check(KeyError("private")) == {"state": "blocked", "reason": "incomplete_evidence"}


@pytest.mark.parametrize("language", ["en", "nl", "fr", "it", "de", "pl"])
async def test_all_operation_descriptions(hass, language):
    """The selector, preview and confirmation must agree even without a match."""
    from custom_components.daikin_cycle_ml.native_pairing import CHOICES

    entry, _, _ = _setup(hass)
    flow = options(hass, entry)
    hass.config.language = language
    initial = await flow.async_step_native_pairing()
    choices = initial["data_schema"].schema["route"].config["options"]
    assert tuple(choices) == CHOICES
    assert len(choices) == 10          # #1535: heating on/off through Onecta and P1/P2
    for route in choices:
        preview = await flow.async_step_native_pairing({"route": route})
        assert preview["step_id"] == "native_pairing_target"
        info = preview["description_placeholders"]
        assert info["operation"] and info["preview"]
        assert flow._pairing_request is None
        # Exercise only the confirmation form's text. Never submit the form.
        flow._pairing_request = {"target": "number.example", "feedback": "sensor.example"}
        confirmation = await flow.async_step_native_pairing_confirm()
        assert confirmation["description_placeholders"]["note"] == info["operation"]
