"""Ordinary notice policy is checked even inside asynchronous transport handoffs."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml import native_notification_center as notices
from custom_components.daikin_cycle_ml import native_notification_channels as channels
from homeassistant.exceptions import HomeAssistantError
from tests.test_1433_native_notification_center import NOW
from tests.test_1433_native_notification_channels import center as channel_center  # noqa:F401
from tests.test_1433_native_notification_channels import mobile, notice, telegram  # noqa:F401
from tests.test_1725_notification_policy import HOT, PRICE, _center, _plan


def set_mobile(hass, notification, binding):
    hass.config_entries.async_update_entry(
        notification.entry,
        options={
            **notification.entry.options,
            "native_notify_admin": binding.user_id,
            "native_notify_mobile": binding.service,
            "native_notify_mobile_entry": binding.mobile_entry_id,
        },
    )
    notification.settings = notices.Settings.read(notification.entry.options)


def set_telegram(hass, notification, binding):
    hass.config_entries.async_update_entry(
        notification.entry,
        options={
            **notification.entry.options,
            "native_notify_admin": binding.user_id,
            "native_notify_telegram_event": binding.event_entity_id,
            "native_notify_telegram_entry": binding.bot_entry_id,
            "native_notify_telegram_chat": binding.chat_id,
        },
    )
    notification.settings = notices.Settings.read(notification.entry.options)


@pytest.mark.parametrize("kind", ["plan", "advise"])
@pytest.mark.parametrize("transition", ["off", "fixed", "unchanged", "ask"])
async def test_registered_mobile_admin_await_revalidates_current_policy(
    hass, monkeypatch, mobile, kind, transition  # noqa: F811
):
    notification, generic = _center(hass, monkeypatch)
    binding, calls = mobile
    set_mobile(hass, notification, binding)
    status = {"requested_modes": {PRICE: "advise"}, "function_modes": {PRICE: "advise"}}
    day = (
        _plan("preheat") if kind == "plan" else {"ts": NOW, "price_kind": "dynamic", "actions": []}
    )
    if kind == "advise":
        status["native_advice"] = {"decisions": {PRICE: "review_price_window"}}
    entered, release = asyncio.Event(), asyncio.Event()
    actual = channels._admin

    async def delayed(*args, **kwargs):
        allowed = await actual(*args, **kwargs)
        entered.set()
        await release.wait()
        return allowed

    monkeypatch.setattr(channels, "_admin", delayed)
    try:
        notification.runtime.status = status
        notification.observe(status, day, NOW)
        await asyncio.wait_for(entered.wait(), 2)
        assert not calls and not generic
        # runtime.refresh assigns the new status before its async notification
        # review; likewise tariff refresh can happen before the next plan.
        if transition == "off":
            notification.runtime.status = {
                "requested_modes": {PRICE: "off"},
                "function_modes": {PRICE: "off"},
            }
        elif transition == "fixed":
            notification.runtime.tracker.coordinator.energy_setup = {
                "lines": {"import_price": {"number": 0.25}}
            }
        elif transition == "ask":
            notification.runtime.status = {
                "requested_modes": {PRICE: "ask"},
                "function_modes": {PRICE: "ask"},
            }
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)
        allowed = transition == "unchanged" or (transition == "ask" and kind == "plan")
        assert len(calls) == len(generic) == int(allowed)
        history = notification.view()
        assert (
            len(history) == 1 and history[0]["mode"] == kind and history[0]["command"] == "not_sent"
        )
        if not allowed:
            assert history[0]["channels"] == {"policy": "suppressed"}
        else:
            assert history[0]["channels"] == {"mobile": "sent", "notify": "sent"}
    finally:
        release.set()
        notification.close()


@pytest.mark.parametrize("fail", [False, True])
async def test_policy_changes_after_real_mobile_handoff_block_all_later_fallbacks(
    hass, monkeypatch, mobile, telegram, fail  # noqa: F811
):
    notification, generic = _center(hass, monkeypatch)
    mobile_binding, calls = mobile
    telegram_binding, _, telegram_calls = telegram
    set_mobile(hass, notification, mobile_binding)
    set_telegram(hass, notification, telegram_binding)
    entered, release = asyncio.Event(), asyncio.Event()

    async def push(call):
        calls.append(dict(call.data))
        entered.set()
        await release.wait()
        if fail:
            raise HomeAssistantError("synthetic transport refusal")

    hass.services.async_register("notify", "mobile_app_phone", push)
    try:
        notification.runtime.status = {"requested_modes": {PRICE: "advise"}}
        notification.observe(notification.runtime.status, _plan("preheat"), NOW)
        await asyncio.wait_for(entered.wait(), 2)
        assert len(calls) == 1  # already legitimately handed over before Off
        notification.runtime.status = {"requested_modes": {PRICE: "off"}}
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(calls) == 1 and not generic and not telegram_calls
        assert notification.view()[0]["channels"] == {
            "mobile": "failed" if fail else "sent",
            "policy": "suppressed",
        }
        assert notification.view()[0]["command"] == "not_sent"
    finally:
        release.set()
        notification.close()


async def test_telegram_waiting_in_channel_lock_cannot_handoff_old_plan(
    hass, monkeypatch, telegram  # noqa: F811
):
    notification, generic = _center(hass, monkeypatch)
    binding, _, sent = telegram
    set_telegram(hass, notification, binding)
    entered = asyncio.Event()
    actual_send = notification.channels.async_send

    async def sending(*args, **kwargs):
        entered.set()
        return await actual_send(*args, **kwargs)

    monkeypatch.setattr(notification.channels, "async_send", sending)
    try:
        async with notification.channels._send_lock:
            notification.runtime.status = {"requested_modes": {PRICE: "advise"}}
            notification.observe(notification.runtime.status, _plan("preheat"), NOW)
            # Yield until the send task reaches this channel's lock.
            await asyncio.wait_for(entered.wait(), 2)
            notification.runtime.status = {"requested_modes": {PRICE: "off"}}
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not generic and not sent
        assert notification.view()[0]["channels"] == {"policy": "suppressed"}
    finally:
        notification.close()


@pytest.mark.parametrize("withdrawn", [False, True])
async def test_telegram_edit_refusal_cannot_fallback_after_policy_withdrawn(
    hass, channel_center, telegram, notice, withdrawn  # noqa: F811
):
    transport, _ = channel_center
    binding, _, calls = telegram
    allowed = [True]
    ordinary = replace(notice, eligible=False, allowed=lambda: allowed[0])
    assert await transport.async_send(binding, ordinary)

    async def refused(call):
        calls.append((call.service, dict(call.data)))
        allowed[0] = not withdrawn
        raise HomeAssistantError("synthetic edit refusal after policy changes")

    hass.services.async_register("telegram_bot", "edit_message", refused)
    assert await transport.async_replace(binding, ordinary) is not withdrawn
    assert [name for name, _ in calls] == ["send_message", "edit_message"] + (
        [] if withdrawn else ["send_message"]
    )


async def test_deferred_plan_notice_does_not_transfer_to_unrelated_active_function(
    hass, monkeypatch
):
    notification, sent = _center(hass, monkeypatch)
    try:
        status = {"requested_modes": {PRICE: "advise", HOT: "off"}}
        notification.runtime.status = status
        notification.observe(status, _plan("preheat"), NOW)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(sent) == 1
        entered, release = asyncio.Event(), asyncio.Event()
        original = notices.native_notification_link.link

        async def hold(*args, **kwargs):
            entered.set()
            await release.wait()
            return await original(*args, **kwargs)

        monkeypatch.setattr(notices.native_notification_link, "link", hold)
        notification.observe(status, {}, NOW + 1)
        await asyncio.wait_for(entered.wait(), 2)
        notification.runtime.status = {"requested_modes": {PRICE: "off", HOT: "advise"}}
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(sent) == 1 and len(notification.view()) == 2
        assert notification.view()[0]["status"] == "deferred"
        assert notification.view()[0]["channels"] == {"policy": "suppressed"}
    finally:
        notification.close()


@pytest.mark.parametrize(
    "state,expected", [("confirmed", "confirmed"), ("readback_timeout", "uncertain")]
)
async def test_queued_operational_notice_is_not_suppressed_when_function_turns_off(
    hass, monkeypatch, state, expected
):
    notification, sent = _center(hass, monkeypatch)
    entered, release = asyncio.Event(), asyncio.Event()
    original = notices.native_notification_link.link

    async def hold(*args, **kwargs):
        entered.set()
        await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(notices.native_notification_link, "link", hold)
    try:
        status = {"requested_modes": {PRICE: "act"}, "functions": {PRICE: state}}
        notification.runtime.status = status
        notification.observe(status, {"ts": NOW, "price_kind": "dynamic"}, NOW)
        await asyncio.wait_for(entered.wait(), 2)
        notification.runtime.status = {"requested_modes": {PRICE: "off"}}
        notification.runtime.tracker.coordinator.energy_setup = {
            "lines": {"import_price": {"number": 0.25}}
        }
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(sent) == 1 and notification.view()[0]["status"] == expected
        assert notification.view()[0]["channels"] == {"notify": "sent"}
    finally:
        release.set()
        notification.close()
