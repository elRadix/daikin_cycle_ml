"""HA transport tests, with synthetic registered push services and Telegram updates."""
from __future__ import annotations

import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.native_notification_channels import (
    ChannelAction,
    ChannelNotice,
    MobileBinding,
    NotificationChannels,
    TelegramBinding,
    _local_path,
    _message_id,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, EventOrigin, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send


@pytest.fixture
def center(hass):
    decide = AsyncMock(return_value="Goedgekeurd; wacht op terugmelding")
    channels = NotificationChannels(hass, decide)
    yield channels, decide
    channels.close()


@pytest.fixture
def mobile(hass, hass_admin_user):
    conf = MockConfigEntry(
        domain="mobile_app", state=ConfigEntryState.LOADED,
        data={"webhook_id": "test-not-a-credential", "user_id": hass_admin_user.id},
    )
    conf.add_to_hass(hass)
    hass.data["mobile_app"] = {"notify": SimpleNamespace(
        registered_targets={"mobile_app_phone": conf.data["webhook_id"]},
    )}
    calls = []

    async def push(call):
        calls.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_phone", push)
    binding = MobileBinding(hass_admin_user.id, conf.entry_id, "notify.mobile_app_phone")
    yield binding, calls
    conf.mock_state(hass, ConfigEntryState.NOT_LOADED)


@pytest.fixture
def telegram(hass, hass_admin_user):
    conf = MockConfigEntry(
        domain="telegram_bot", state=ConfigEntryState.LOADED, data={"platform": "polling"},
        subentries_data=[{
            "subentry_id": "test-chat", "subentry_type": "allowed_chat_ids", "title": "Test",
            "unique_id": None, "data": {"chat_id": 60},
        }],
    )
    conf.add_to_hass(hass)
    conf.runtime_data = SimpleNamespace(bot=SimpleNamespace(id=70))
    entity = er.async_get(hass).async_get_or_create("event", "telegram_bot", "test-bot-event", config_entry=conf)
    calls = []

    async def send(call):
        calls.append((call.service, dict(call.data)))
        return {"chats": [{"chat_id": 60, "message_id": 80}]} if call.return_response else None

    for service in ("send_message", "edit_message", "answer_callback_query"):
        hass.services.async_register("telegram_bot", service, send, supports_response=SupportsResponse.OPTIONAL)

    binding = TelegramBinding(hass_admin_user.id, conf.entry_id, entity.entity_id, 60, 60)
    hass.config.external_url = "https://home.example.test"
    yield binding, conf, calls
    conf.mock_state(hass, ConfigEntryState.NOT_LOADED)


@pytest.fixture
def notice():
    return ChannelNotice("local-key", "Daikin Cycle ML — TEST", "Plain [body] & details.",
                         "/lovelace/heating", time.time() + 1800, True)


async def test_mobile_authenticated_response_and_duplicate(hass, center, mobile, notice, hass_admin_user):
    channels, decide = center
    binding, calls = mobile
    assert await channels.async_send(binding, notice)
    payload = calls[0]["data"]
    yes, no, details = payload["actions"]
    assert details == {"action": "URI", "title": "Details", "uri": "/lovelace/heating"}
    assert yes["authenticationRequired"] and no["authenticationRequired"]
    assert "local-key" not in yes["action"] and "webhook" not in str(calls)
    for origin, context in [
        (EventOrigin.local, Context(user_id=hass_admin_user.id)),
        (EventOrigin.remote, Context(user_id="someone-else")),
    ]:
        hass.bus.async_fire("mobile_app_notification_action", {"action": yes["action"]}, origin, context=context)
    await hass.async_block_till_done()
    decide.assert_not_awaited()
    for action in (yes, no):
        hass.bus.async_fire("mobile_app_notification_action", {"action": action["action"]}, EventOrigin.remote,
                            context=Context(user_id=hass_admin_user.id))
    await hass.async_block_till_done()
    decide.assert_awaited_once_with(ChannelAction("local-key", True, hass_admin_user.id, "mobile_app"))
    assert [c["message"] for c in calls[1:]] == ["Goedgekeurd; wacht op terugmelding", notice.handled]


async def test_mobile_invalid_registration_no_send(hass, center, mobile, notice):
    channels, _ = center
    binding, calls = mobile
    for bad in (
        replace(binding, user_id=""), replace(binding, user_id="unknown"),
        replace(binding, mobile_entry_id="unknown"), replace(binding, service="notify.notify"),
        replace(binding, service="notify.mobile_app_absent"),
    ):
        assert not await channels.async_send(bad, notice)
    hass.data["mobile_app"]["notify"].registered_targets["mobile_app_phone"] = "elsewhere"
    assert not await channels.async_send(binding, notice)
    assert not calls


async def test_mobile_no_buttons_when_status_only_and_replace_revokes(hass, center, mobile, notice):
    channels, decide = center
    binding, calls = mobile
    assert await channels.async_send(binding, notice)
    yes = calls[0]["data"]["actions"][0]
    assert await channels.async_replace(binding, replace(notice, eligible=False, message="Cancelled"))
    assert len(calls[1]["data"]["actions"]) == 1
    assert calls[0]["data"]["tag"] == calls[1]["data"]["tag"]
    hass.bus.async_fire("mobile_app_notification_action", {"action": yes["action"]}, EventOrigin.remote,
                        context=Context(user_id=binding.user_id))
    await hass.async_block_till_done()
    decide.assert_not_awaited()
    assert calls[-1]["message"] == notice.superseded
    channels.close()
    assert not await channels.async_send(binding, notice)


async def test_mobile_expiry_and_transport_failure(hass, center, mobile, notice, monkeypatch):
    channels, decide = center
    binding, calls = mobile
    assert await channels.async_send(binding, notice)
    yes = calls[0]["data"]["actions"][0]
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_notification_channels.time.time",
                        lambda: notice.expires + 1)
    hass.bus.async_fire("mobile_app_notification_action", {"action": yes["action"]}, EventOrigin.remote,
                        context=Context(user_id=binding.user_id))
    await hass.async_block_till_done()
    assert calls[-1]["message"] == notice.expired
    decide.assert_not_awaited()

    async def fail(call):
        raise HomeAssistantError("test failure")

    hass.services.async_register("notify", "mobile_app_phone", fail)
    assert not await channels.async_send(binding, notice)


def _callback(binding, token, **overrides):
    data = {"data": token, "id": "123", "bot": {"id": 70, "config_entry_id": binding.bot_entry_id},
            "chat_id": binding.chat_id, "user_id": binding.sender_id,
            "message": {"chat": {"type": "private", "id": binding.chat_id}, "message_id": 80}}
    return {**data, **overrides}


async def test_telegram_dispatch_not_event_and_bound_recipient(hass, center, telegram, notice):
    channels, decide = center
    binding, _, calls = telegram
    assert await channels.async_send(binding, notice)
    send = calls[0][1]
    yes, no = send["inline_keyboard"][0]
    assert send["inline_keyboard"][1][0][1] == "https://home.example.test/lovelace/heating"
    assert send["parse_mode"] == "plain_text" and "[body] & details." in send["message"]
    data = _callback(binding, no[1])
    hass.bus.async_fire("telegram_callback", data)
    for altered in (
        {"chat_id": -60}, {"user_id": 61}, {"bot": {"id": 71}},
        {"message": {"chat": {"id": 60, "type": "group"}, "message_id": 80}},
        {"message": {"chat": {"id": 60, "type": "private"}, "message_id": 81}},
        {"id": ""},
    ):
        async_dispatcher_send(hass, "telegram_bot_update_event_70", "telegram_callback", {**data, **altered})
    await hass.async_block_till_done()
    decide.assert_not_awaited()
    async_dispatcher_send(hass, "telegram_bot_update_event_70", "telegram_callback", data)
    await hass.async_block_till_done()
    decide.assert_awaited_once_with(ChannelAction("local-key", False, binding.user_id, "telegram"))
    assert calls[-1] == ("answer_callback_query", {
        "config_entry_id": binding.bot_entry_id, "callback_query_id": "123",
        "message": "Goedgekeurd; wacht op terugmelding", "show_alert": True,
    })
    async_dispatcher_send(hass, "telegram_bot_update_event_70", "telegram_callback", _callback(binding, yes[1]))
    await hass.async_block_till_done()
    assert decide.await_count == 1
    assert calls[-1][1]["message"] == notice.handled


async def test_telegram_bad_binding_broadcast_or_no_registry_disables_action(hass, center, telegram, notice):
    channels, decide = center
    binding, conf, calls = telegram
    for bad in (replace(binding, chat_id=-60, sender_id=-60), replace(binding, chat_id=61, sender_id=61),
                replace(binding, sender_id=12), replace(binding, bot_entry_id="unknown")):
        assert not await channels.async_send(bad, notice)
    assert await channels.async_send(replace(binding, event_entity_id="event.nope"), notice)
    assert len(calls[-1][1]["inline_keyboard"]) == 1
    hass.config_entries.async_update_entry(conf, data={"platform": "broadcast"})
    assert await channels.async_send(binding, notice)
    assert len(calls[-1][1]["inline_keyboard"]) == 1
    decide.assert_not_awaited()


async def test_telegram_edit_and_link_unavailable(hass, center, telegram, notice):
    channels, decide = center
    binding, _, calls = telegram
    assert await channels.async_send(binding, notice)
    token = calls[-1][1]["inline_keyboard"][0][0][1]
    assert await channels.async_send(binding, notice)
    assert [name for name, _ in calls] == ["send_message", "send_message"]      # #1613: an edited message alerts nobody
    async_dispatcher_send(hass, "telegram_bot_update_event_70", "telegram_callback", _callback(binding, token))
    await hass.async_block_till_done()
    assert calls[-1][1]["message"] == notice.superseded                          # and the older buttons stop working
    token = calls[1][1]["inline_keyboard"][0][0][1]
    hass.config.external_url = None
    assert await channels.async_replace(binding, replace(notice, message="Expired", eligible=False))
    assert calls[-1][0] == "edit_message"
    assert calls[-1][1]["message_id"] == 80
    assert calls[-1][1]["inline_keyboard"] == []
    async_dispatcher_send(hass, "telegram_bot_update_event_70", "telegram_callback", _callback(binding, token))
    await hass.async_block_till_done()
    decide.assert_not_awaited()
    assert calls[-1][1]["message"] == notice.superseded


async def test_telegram_callback_fallback(hass, center, telegram, notice):
    channels, decide = center
    binding, _, calls = telegram
    assert await channels.async_send(binding, notice)
    token = calls[-1][1]["inline_keyboard"][0][0][1]

    async def fail_ack(call):
        raise HomeAssistantError("expired callback query")

    hass.services.async_register("telegram_bot", "answer_callback_query", fail_ack)
    decide.side_effect = HomeAssistantError("unable to process")
    async_dispatcher_send(hass, "telegram_bot_update_event_70", "telegram_callback", _callback(binding, token))
    await hass.async_block_till_done()
    assert calls[-1][0] == "send_message"
    assert calls[-1][1]["message"].endswith(notice.failed)
    assert calls[-1][1]["chat_id"] == 60


@pytest.mark.parametrize("s", ["https://elsewhere.test", "//elsewhere.test", "/\\bad", "/%2fother", "/\ninvalid"])
def test_open_link_rejects_non_local_or_ambiguous_path(s):
    assert _local_path(s) == "/lovelace"


@pytest.mark.parametrize("bad", [None, {"chats": []}, {"chats": [{"chat_id": 12, "message_id": 80}]},
                                 {"chats": [{"chat_id": 60, "message_id": True}]}])
def test_no_telegram_callback_without_confirmed_message_receipt(bad):
    assert _message_id(bad, 60) is None


async def test_retention_and_capacity(hass, center, mobile, notice, monkeypatch):
    from custom_components.daikin_cycle_ml import native_notification_channels as transport

    channels, _ = center
    binding, calls = mobile
    monkeypatch.setattr(transport, "_MAX_RECEIPTS", 1)
    for i in range(3):
        assert await channels.async_send(binding, replace(notice, key=str(i)))
    assert len(channels._latest) == 1
    assert len(channels._by_token) == 4
    old_token = calls[0]["data"]["actions"][0]["action"]
    hass.bus.async_fire("mobile_app_notification_action", {"action": old_token}, EventOrigin.remote,
                        context=Context(user_id=binding.user_id))
    await hass.async_block_till_done()
    monkeypatch.setattr(transport, "_RETAIN_AFTER_EXPIRY", -4000)
    assert await channels.async_send(binding, replace(notice, key="new", eligible=False))
    assert not channels._latest and not channels._by_token


async def test_mobile_registration_revoked_and_feedback_failure(hass, center, mobile, notice):
    channels, decide = center
    binding, calls = mobile
    assert await channels.async_send(binding, notice)
    token = calls[0]["data"]["actions"][0]["action"]
    targets = hass.data["mobile_app"]["notify"].registered_targets
    original = targets["mobile_app_phone"]
    targets["mobile_app_phone"] = "elsewhere"
    hass.bus.async_fire("mobile_app_notification_action", {"action": token}, EventOrigin.remote,
                        context=Context(user_id=binding.user_id))
    await hass.async_block_till_done()
    decide.assert_not_awaited()
    targets["mobile_app_phone"] = original

    async def fail(call):
        raise HomeAssistantError("test feedback failure")

    hass.services.async_register("notify", "mobile_app_phone", fail)
    hass.bus.async_fire("mobile_app_notification_action", {"action": token}, EventOrigin.remote,
                        context=Context(user_id=binding.user_id))
    await hass.async_block_till_done()
    assert decide.await_count == 1


async def test_telegram_wrong_action_transport_and_edit_failure(hass, center, mobile, telegram, notice, monkeypatch):
    from custom_components.daikin_cycle_ml import native_notification_channels as transport

    channels, decide = center
    binding, conf, calls = telegram
    mobile_binding, mobile_calls = mobile
    assert await channels.async_send(mobile_binding, notice)
    mobile_token = mobile_calls[-1]["data"]["actions"][0]["action"]

    monkeypatch.setattr(transport, "get_url", lambda *args, **kwargs: "https://name:password@home.test")
    assert await channels.async_send(binding, notice)
    assert len(calls[-1][1]["inline_keyboard"]) == 1
    token = calls[-1][1]["inline_keyboard"][0][0][1]
    async_dispatcher_send(hass, "telegram_bot_update_event_70", "telegram_text", {})
    for bogus in ("junk", mobile_token):
        async_dispatcher_send(hass, "telegram_bot_update_event_70", "telegram_callback", _callback(binding, bogus))
    await hass.async_block_till_done()
    decide.assert_not_awaited()

    hass.config_entries.async_update_entry(conf, data={"platform": "broadcast"})
    async_dispatcher_send(hass, "telegram_bot_update_event_70", "telegram_callback", _callback(binding, token))
    await hass.async_block_till_done()
    decide.assert_not_awaited()
    hass.config_entries.async_update_entry(conf, data={"platform": "polling"})

    async def fail(call):
        raise HomeAssistantError("missing")

    hass.services.async_register("telegram_bot", "edit_message", fail)
    assert await channels.async_replace(binding, notice)
    assert calls[-1][0] == "send_message"
    token = calls[-1][1]["inline_keyboard"][0][0][1]
    hass.services.async_register("telegram_bot", "answer_callback_query", fail)
    hass.services.async_register("telegram_bot", "send_message", fail)
    async_dispatcher_send(hass, "telegram_bot_update_event_70", "telegram_callback", _callback(binding, token))
    await hass.async_block_till_done()
    assert decide.await_count == 1


async def test_a_message_can_have_one_action_button(hass, center, mobile, telegram, notice):      # #1613
    channels, _ = center
    one = replace(notice, labels=("Keep my own time", "Open"))
    binding, pushed = mobile
    assert await channels.async_send(binding, one)
    assert [row["title"] for row in pushed[0]["data"]["actions"]] == ["Keep my own time", "Open"]
    chat, _, calls = telegram
    assert await channels.async_send(chat, one)
    assert [[button[0] for button in row] for row in calls[0][1]["inline_keyboard"]] == [["Keep my own time"], ["Open"]]


async def test_change_audit_passed_from_both_channels_without_disclosing_it(hass, center, mobile, telegram, notice):
    channels, decide = center
    mobile_binding, mobile_calls = mobile
    telegram_binding, _, telegram_calls = telegram
    change = replace(notice, key="change:room", audit="private-change-audit", labels=("Undo", "Details"))
    assert await channels.async_send(mobile_binding, change)
    assert await channels.async_send(telegram_binding, change)
    assert change.audit not in str(mobile_calls) and change.audit not in str(telegram_calls)
    token = mobile_calls[0]["data"]["actions"][0]["action"]
    hass.bus.async_fire("mobile_app_notification_action", {"action": token}, EventOrigin.remote,
                        context=Context(user_id=mobile_binding.user_id))
    telegram_token = telegram_calls[0][1]["inline_keyboard"][0][0][1]
    async_dispatcher_send(hass, "telegram_bot_update_event_70", "telegram_callback", _callback(telegram_binding, telegram_token))
    await hass.async_block_till_done()
    assert {call.args[0] for call in decide.await_args_list} == {
        ChannelAction(change.key, True, mobile_binding.user_id, "mobile_app", change.audit),
        ChannelAction(change.key, True, telegram_binding.user_id, "telegram", change.audit),
    }
