"""Verify separately registered adapter reviews without equipment effects."""
import json
import re
from pathlib import Path
from unittest.mock import Mock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.native_pairing import CHOICES, COMMAND, KEY, administer, review_candidates
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.planner_automation import async_register_planner_automation
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_1334_adapter_isolation import _device, _role


def _setup(hass):
    primary = _device(hass, "mqtt", "primary")
    source = _role(hass, primary, "sensor", "primary_lwt", state="35")
    entry = MockConfigEntry(domain=DOMAIN, data={
        "source_type": "p1p2", "p1p2_prefix": "primary_", "p1p2_map": {"lw_setpoint": source},
        "model": "epra12eav3",
    })
    entry.add_to_hass(hass)
    return entry, primary, source


def _onecta(hass):
    cloud = _device(hass, "daikin_onecta", "cloud")
    target = _role(hass, cloud, "number", "water_offset", "leaving_water_offset")
    feedback = _role(hass, cloud, "sensor", "water_offset_feedback", "leaving_water_offset_feedback",
                     unit_of_measurement="K")
    mode = _role(hass, cloud, "sensor", "weather_mode", "setpointmode", state="weather_dependent")
    return cloud, mode, {"backend": "onecta", "operation": "heating_offset", "target": target, "feedback": feedback}


def _esp(hass):
    esp = _device(hass, "mqtt", "esp")
    target = _role(hass, esp, "number", "espaltherma_hot_water_target", state="47")
    feedback = _role(hass, esp, "sensor", "espaltherma_hot_water_target_feedback", state="47",
                     unit_of_measurement="°C")
    return esp, {"backend": "espaltherma_v2", "operation": "hot_water_target",
                 "target": target, "feedback": feedback}


async def _choose(hass, entry, pick, who="owner"):
    offered = await administer(hass, entry, who, {"action": "review", **pick})
    assert not offered["can_write"] and offered["status"] == "needs_physical_confirmation"
    return {"action": "confirm", **pick, "review_token": offered["review_token"], "same_physical_pump": True}


async def test_two_distinct_hardware_routes_registered_read_only(hass):
    entry, _, _ = _setup(hass)
    _, _, cloud = _onecta(hass)
    _, esp = _esp(hass)
    for pick in (cloud, esp):
        confirmed = await _choose(hass, entry, pick)
        result = await administer(hass, entry, "owner", confirmed)
        assert all(not r["can_write"] and r["status"] == "needs_commissioning" for r in result["routes"])
    hass.data.pop(KEY)
    result = await administer(hass, entry, "owner", {"action": "list"})
    assert len(result["routes"]) == 2
    assert {route["operation"] for route in result["routes"]} == {"hot_water_target", "heating_offset"}
    assert len({route["binding"] for route in result["routes"]}) == 2
    result = await administer(hass, entry, "owner", {"action": "remove", **cloud})
    assert len(result["routes"]) == 1 and result["routes"][0]["backend"] == "espaltherma_v2"


async def test_review_token_is_user_binding_and_confirmation_scoped(hass):
    entry, owner, source = _setup(hass)
    _, _, pick = _onecta(hass)
    reply = await _choose(hass, entry, pick)
    with pytest.raises(Blocked, match="review_required"):
        await administer(hass, entry, "wrong_user", reply)
    with pytest.raises(Blocked, match="review_required"):
        await administer(hass, entry, "owner", {**reply, "same_physical_pump": False})
    with pytest.raises(Blocked, match="review_required"):
        await administer(hass, entry, "owner", reply)
    reply = await _choose(hass, entry, pick)
    other_bridge = dr_move(hass, owner, source)
    assert other_bridge.id != owner[1].id
    with pytest.raises(Blocked, match="review_required"):
        await administer(hass, entry, "owner", reply)
    reply = await _choose(hass, entry, pick)
    await administer(hass, entry, "owner", reply)
    dr_move(hass, owner, source, "third_bridge")
    result = await administer(hass, entry, "owner", {"action": "list"})
    assert result["routes"][0]["status"] == "review_required"


def dr_move(hass, owner, source, name="next_bridge"):
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner[0].entry_id, identifiers={("mqtt", name)},
    )
    er.async_get(hass).async_update_entity(source, device_id=device.id)
    return device


async def test_mixed_or_reused_adapter_feedback_is_rejected(hass):
    entry, _, _ = _setup(hass)
    cloud, mode, pick = _onecta(hass)
    foreign = _device(hass, "daikin_onecta", "foreign-cloud")
    feedback = _role(hass, foreign, "sensor", "foreign_feedback", "leaving_water_offset_feedback",
                     unit_of_measurement="K")
    for choice, reason in (({**pick, "feedback": feedback}, "inconsistent_registry"),
                           ({**pick, "feedback": pick["target"]}, "unsupported_operation"),
                           ({**pick, "operation": "heating_target"}, "unsupported_operation"),
                           ({**pick, "target": mode}, "unsupported_operation")):
        with pytest.raises(Blocked, match=reason):
            await administer(hass, entry, "owner", {"action": "review", **choice})
    hass.states.async_set(pick["feedback"], "1", {"unit_of_measurement": "K", "assumed_state": True})
    with pytest.raises(Blocked, match="untrusted_feedback"):
        await _choose(hass, entry, pick)
    hass.states.async_set(pick["feedback"], "1", {"unit_of_measurement": "K"})
    review = await _choose(hass, entry, pick)
    await administer(hass, entry, "owner", review)
    second_source = _role(hass, foreign, "sensor", "other_altherma")
    second = MockConfigEntry(domain=DOMAIN, data={"source_type": "monolithic", "source_sensor": second_source})
    second.add_to_hass(hass)
    preview, = review_candidates(hass, second, "onecta-heating_offset")
    assert preview["reason"] == "owner" and not preview["selectable"]
    own, = review_candidates(hass, entry, "onecta-heating_offset")
    assert own["selectable"]
    with pytest.raises(Blocked, match="another_installation_uses_route"):
        await _choose(hass, second, pick)
    _role(hass, cloud, "number", "second_offset", "leaving_water_offset")
    with pytest.raises(Blocked, match="unverified_main_zone"):
        await _choose(hass, entry, pick)


async def test_confirm_without_admin_or_on_wrong_entry_has_no_access(hass):
    entry, _, _ = _setup(hass)
    async_register_planner_automation(hass)
    handler, schema = hass.data["websocket_api"][COMMAND]
    conn = Mock(user=Mock(is_admin=False, is_active=True, id="owner"))
    msg = {"id": 1, "type": COMMAND, "entry_id": entry.entry_id, "action": "list"}
    with pytest.raises(Unauthorized):
        handler(hass, conn, schema(msg))
    conn.send_result.assert_not_called()
    conn.reset_mock()
    conn.user.is_admin = True
    conn.user.is_active = False
    handler(hass, conn, schema(msg))
    await hass.async_block_till_done(wait_background_tasks=True)
    conn.send_error.assert_called_with(1, "pairing_blocked", "unknown_installation")
    conn.user.is_active = True
    handler(hass, conn, schema(msg))
    await hass.async_block_till_done(wait_background_tasks=True)
    conn.send_result.assert_called_once_with(1, {"routes": []})
    conn.reset_mock()
    handler(hass, conn, schema({**msg, "action": "review"}))
    await hass.async_block_till_done(wait_background_tasks=True)
    conn.send_error.assert_called_once_with(1, "pairing_blocked", "incomplete_evidence")



async def test_boost_is_a_distinct_operation_and_expired_review_cannot_save(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import native_pairing
    from homeassistant.components.water_heater import WaterHeaterEntityFeature

    entry, _, _ = _setup(hass)
    cloud, _, _ = _onecta(hass)
    target = _role(hass, cloud, "water_heater", "dhw", state="heat_pump",
                   operation_list=["heat_pump", "performance"], supported_features=WaterHeaterEntityFeature.OPERATION_MODE)
    sensor = _role(hass, cloud, "sensor", "dhw_feedback", state="heat_pump")
    pick = {"backend": "onecta", "operation": "hot_water_boost", "target": target, "feedback": sensor}
    reply = await _choose(hass, entry, pick)
    with monkeypatch.context() as patch:
        # Keep HA's scheduler time unchanged by replacing only this module's clock.
        clock = Mock(wraps=native_pairing.time)
        clock.monotonic.return_value = native_pairing.time.monotonic() + 301
        patch.setattr(native_pairing, "time", clock)
        with pytest.raises(Blocked, match="review_required"):
            await administer(hass, entry, "owner", reply)
    reply = await _choose(hass, entry, pick)
    await administer(hass, entry, "owner", reply)
    hass.states.async_remove(sensor)
    routes = (await administer(hass, entry, "owner", {"action": "list"}))["routes"]
    assert routes[0]["status"] == "review_required" and routes[0]["can_write"] is False


async def test_options_flow_checks_physical_connection_without_reload(hass):
    from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow

    entry, _, _ = _setup(hass)
    hass.config_entries.async_update_entry(entry, options={"retention_days": 14})
    _, _, pick = _onecta(hass)
    flow = DaikinCycleMLOptionsFlow()
    flow.hass, flow.handler, flow.flow_id = hass, entry.entry_id, "pairing-flow"
    assert "controllers" in (await flow.async_step_init())["menu_options"]            # #1527
    assert "native_pairing" in (await flow.async_step_controllers())["menu_options"]
    assert (await flow.async_step_native_pairing_confirm())["reason"] == "native_pairing_expired"
    assert (await flow.async_step_native_pairing())["step_id"] == "native_pairing"
    data = {"route": "onecta-heating_offset", "target": pick["target"], "feedback": pick["feedback"]}
    result = await flow.async_step_native_pairing({**data, "feedback": data["target"]})
    assert result["errors"]["base"] == "native_pairing_unverified"
    assert (await flow.async_step_native_pairing(data))["step_id"] == "native_pairing_confirm"
    denied = await flow.async_step_native_pairing_confirm({"same_physical_pump": False})
    assert denied["errors"]["same_physical_pump"] == "native_pairing_confirm_required"
    result = await flow.async_step_native_pairing_confirm({"same_physical_pump": True})
    assert result["type"] == "create_entry" and result["data"] == entry.options == {"retention_days": 14}
    assert (await administer(hass, entry, "owner", {"action": "list"}))["routes"][0]["can_write"] is False
    await flow.async_step_native_pairing(data)
    hass.states.async_remove(data["feedback"])
    result = await flow.async_step_native_pairing_confirm({"same_physical_pump": True})
    assert result["reason"] == "native_pairing_expired"


async def test_removed_installation_does_not_permanently_reserve_a_reviewed_adapter(hass):
    original, _, _ = _setup(hass)
    _, _, pick = _onecta(hass)
    await administer(hass, original, "owner", await _choose(hass, original, pick))

    replacement = MockConfigEntry(domain=DOMAIN, data=dict(original.data))
    replacement.add_to_hass(hass)
    with pytest.raises(Blocked, match="another_installation_uses_route"):
        await _choose(hass, replacement, pick)

    from homeassistant.config_entries import ConfigEntryDisabler

    await hass.config_entries.async_set_disabled_by(original.entry_id, ConfigEntryDisabler.USER)
    with pytest.raises(Blocked, match="another_installation_uses_route"):
        await _choose(hass, replacement, pick)

    await hass.config_entries.async_remove(original.entry_id)
    assert hass.config_entries.async_get_entry(original.entry_id) is None
    hass.data.pop(KEY)
    fresh_review = await _choose(hass, replacement, pick)
    confirmed = await administer(hass, replacement, "owner", fresh_review)
    assert confirmed["routes"][0]["can_write"] is False
    assert confirmed["routes"][0]["status"] == "needs_commissioning"


def test_route_selector_has_valid_localized_values():
    """The locale option keys must match the selector and be Hassfest-safe."""
    root = Path(__file__).parents[1] / "custom_components" / "daikin_cycle_ml"
    for path in (root / "strings.json", *(root / "translations" / f"{language}.json"
                                         for language in ("en", "nl", "fr", "it"))):
        options = json.loads(path.read_text(encoding="utf-8"))["selector"]["native_pairing_route"]["options"]
        assert set(options) == set(CHOICES), path
        assert all(re.fullmatch(r"[a-z0-9][a-z0-9_-]*[a-z0-9]", key) for key in options), path


async def test_removal_invalidates_other_open_confirmations(hass):
    entry, _, _ = _setup(hass)
    _, _, pick = _onecta(hass)
    await administer(hass, entry, "owner", await _choose(hass, entry, pick))
    pending = await _choose(hass, entry, pick)
    await administer(hass, entry, "second", {"action": "remove", **pick})
    with pytest.raises(Blocked, match="review_required"):
        await administer(hass, entry, "owner", pending)
    assert (await administer(hass, entry, "owner", {"action": "list"}))["routes"] == []


@pytest.mark.parametrize("collision", ["source", "alternative"])
async def test_serial_alias_blocks_pending_pairing_and_invalidates_saved_review(hass, collision):
    entry, primary, _ = _setup(hass)
    cloud, _, pick = _onecta(hass)
    devices = dr.async_get(hass)
    endpoint = primary if collision == "source" else cloud
    devices.async_update_device(endpoint[1].id, serial_number="Pump-87")
    await administer(hass, entry, "owner", await _choose(hass, entry, pick))
    pending = await _choose(hass, entry, pick)
    other = _device(hass, "mqtt", "second")
    sensor = _role(hass, other, "sensor", "second_lwt")
    devices.async_update_device(other[1].id, serial_number="pump-87")
    MockConfigEntry(domain=DOMAIN, data=dict(source_type="monolithic", source_sensor=sensor)).add_to_hass(hass)
    with pytest.raises(Blocked, match="another_installation_uses_route"):
        await administer(hass, entry, "owner", pending)
    saved = await administer(hass, entry, "owner", {"action": "list"})
    assert saved["routes"][0]["status"] == "review_required"
    assert not saved["routes"][0]["can_write"]


async def test_advice_connections_are_disclosed_without_authority(hass):
    from custom_components.daikin_cycle_ml.native_pairing import display_connections
    from custom_components.daikin_cycle_ml.native_profiles import GUARD, HOT, ROOM, TRIM

    entry, _, _ = _setup(hass)
    _, _, cloud = _onecta(hass)
    _, esp = _esp(hass)
    for pick in (cloud, esp):
        await administer(hass, entry, "owner", await _choose(hass, entry, pick))
    rows = {name: {"values": {}, "effective": "advise"} for name in (TRIM, ROOM, HOT, GUARD)}
    assert display_connections(hass, entry, rows) == {TRIM: ["onecta"], HOT: ["espaltherma_v2"], GUARD: ["ha"]}
    rows[HOT]["values"]["strategy"] = "move"
    assert HOT not in display_connections(hass, entry, rows)


async def test_space_connection_is_reported_without_claiming_control(hass):
    from tests.test_1535_room_stop import home
    from tests.test_1463_route_fallback import review
    from custom_components.daikin_cycle_ml.native_pairing import display_connections
    from custom_components.daikin_cycle_ml.native_profiles import ROOM

    s = home(hass)
    await review(hass, s, s.onecta)
    await review(hass, s, s.p1p2)
    rows = {ROOM: {"values": {}, "effective": "advise"}}
    assert display_connections(hass, s.entry, rows) == {ROOM: ["p1p2", "onecta"]}
    s.registry.async_remove(s.bit)
    assert display_connections(hass, s.entry, rows) == {}
