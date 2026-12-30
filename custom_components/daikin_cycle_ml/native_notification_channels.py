"""Opt-in native notification delivery; this module never issues equipment commands."""
from __future__ import annotations

import asyncio
import math
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from secrets import token_urlsafe
from typing import Any
from urllib.parse import urlsplit

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import Event, EventOrigin, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.network import NoURLAvailableError, get_url

_MOBILE_EVENT = "mobile_app_notification_action"
_MOBILE_DATA = "mobile_app"
_TELEGRAM = "telegram_bot"
_TOKEN = re.compile(r"dcm_[A-Za-z0-9_-]{24}")
_MAX_RECEIPTS = 128
_RETAIN_AFTER_EXPIRY = 3600


@dataclass(frozen=True, slots=True)
class MobileBinding:
    user_id: str
    mobile_entry_id: str
    service: str


@dataclass(frozen=True, slots=True)
class TelegramBinding:
    user_id: str
    bot_entry_id: str
    event_entity_id: str
    chat_id: int
    sender_id: int


Binding = MobileBinding | TelegramBinding


@dataclass(frozen=True, slots=True)
class ChannelNotice:
    key: str
    title: str
    message: str
    path: str
    expires: float | None = None
    eligible: bool = False
    labels: tuple[str, ...] = ("Approve", "Decline", "Details")     # one button: its label and Details
    expired: str = "Request expired. No command was sent."
    handled: str = "Already handled. No new command was sent."
    superseded: str = "Request superseded. No command was sent."
    failed: str = "The answer was not confirmed. Check Home Assistant before trying again."
    audit: str | None = None  # server-side identity of the offered change, not the transport key
    allowed: Callable[[], bool] | None = None  # ordinary notice policy, never command authority


@dataclass(frozen=True, slots=True)
class ChannelAction:
    key: str
    approve: bool
    user_id: str
    channel: str
    audit: str | None = None


@dataclass(slots=True)
class _Receipt:
    binding: Binding
    notice: ChannelNotice
    made_at: float
    tag: str
    message_id: int | None = None
    bot_id: int | None = None
    closed: bool = False
    handled: bool = False


def _positive_id(value: object) -> bool:
    return type(value) is int and value > 0


def _object(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _local_path(value: str) -> str:
    if (not value.startswith("/") or value.startswith("//") or "\\" in value
            or any(ord(char) < 33 for char in value) or "%" in value):
        return "/lovelace"
    return value


async def _admin(hass: HomeAssistant, user_id: str, *, external: bool = False) -> bool:
    if not user_id:
        return False
    user = await hass.auth.async_get_user(user_id)
    return bool(user is not None and user.is_active and user.is_admin and not user.system_generated
                and (not external or not user.local_only))


def _entry(hass: HomeAssistant, entry_id: str, domain: str) -> ConfigEntry | None:
    result = hass.config_entries.async_get_entry(entry_id)
    return result if result is not None and result.domain == domain and result.state is ConfigEntryState.LOADED else None


def _mobile_service(hass: HomeAssistant, binding: MobileBinding) -> str | None:
    entry = _entry(hass, binding.mobile_entry_id, _MOBILE_DATA)
    if entry is None or entry.data.get("user_id") != binding.user_id:
        return None
    service = binding.service.removeprefix("notify.")
    if not re.fullmatch(r"mobile_app_[a-z0-9_]+", service) or not hass.services.has_service("notify", service):
        return None
    component = _object(hass.data.get(_MOBILE_DATA))
    targets = _object(getattr(component.get("notify"), "registered_targets", None))
    # Compare against HA's actual active per-device service mapping. Never log,
    # send, or persist the Mobile App's webhook credential.
    webhook = entry.data.get("webhook_id")
    if not isinstance(webhook, str) or not webhook or targets.get(service) != webhook:
        return None
    return service


def _telegram_entry(hass: HomeAssistant, binding: TelegramBinding) -> ConfigEntry | None:
    result = _entry(hass, binding.bot_entry_id, _TELEGRAM)
    if (result is None or not _positive_id(binding.chat_id) or not _positive_id(binding.sender_id)
            or binding.sender_id != binding.chat_id):
        return None
    if not any(sub.subentry_type == "allowed_chat_ids" and sub.data.get("chat_id") == binding.chat_id
               for sub in result.subentries.values()):
        return None
    return result


def _telegram_bot(hass: HomeAssistant, binding: TelegramBinding, entry: ConfigEntry) -> int | None:
    if entry.data.get("platform") not in {"polling", "webhooks"}:
        return None
    reg = er.async_get(hass).async_get(binding.event_entity_id)
    if (reg is None or reg.domain != "event" or reg.platform != _TELEGRAM
            or reg.config_entry_id != entry.entry_id or reg.disabled_by is not None):
        return None
    bot = getattr(getattr(getattr(entry, "runtime_data", None), "bot", None), "id", None)
    return bot if _positive_id(bot) else None


def _telegram_link(hass: HomeAssistant, path: str) -> str | None:
    try:
        base = get_url(hass, require_ssl=True, allow_internal=False, prefer_external=True)
    except NoURLAvailableError:
        return None
    parts = urlsplit(base)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        return None
    return base.rstrip("/") + _local_path(path)


def _message_id(response: Any, chat_id: int) -> int | None:
    chats = _object(response).get("chats")
    if not isinstance(chats, list) or len(chats) != 1:
        return None
    row = _object(chats[0])
    mid = row.get("message_id")
    return mid if row.get("chat_id") == chat_id and _positive_id(mid) else None


class NotificationChannels:
    """Bound deliveries for one DCM entry. The decision callback owns authorization/dispatch."""

    def __init__(self, hass: HomeAssistant, decide: Callable[[ChannelAction], Awaitable[str]]) -> None:
        self.hass = hass
        self.decide = decide
        self._closed = False
        self._send_lock = asyncio.Lock()
        self._by_token: dict[str, tuple[_Receipt, bool]] = {}
        self._latest: dict[tuple[Binding, str], _Receipt] = {}
        self._telegram_unsub: dict[int, Callable[[], None]] = {}
        self._mobile_unsub: Callable[[], None] | None = None

    @callback
    def close(self) -> None:
        self._closed = True
        if self._mobile_unsub:
            self._mobile_unsub()
            self._mobile_unsub = None
        for cancel in self._telegram_unsub.values():
            cancel()
        self._telegram_unsub.clear()
        self._latest.clear()
        self._by_token.clear()

    def _prune(self, now: float) -> None:
        for key, receipt in list(self._latest.items()):
            if now - max(receipt.made_at, receipt.notice.expires or 0) > _RETAIN_AFTER_EXPIRY:
                self._latest.pop(key)
        while len(self._latest) > _MAX_RECEIPTS:
            self._latest.pop(next(iter(self._latest))).closed = True
        for token, (receipt, _) in list(self._by_token.items()):
            if now - max(receipt.made_at, receipt.notice.expires or 0) > _RETAIN_AFTER_EXPIRY:
                self._by_token.pop(token)
        while len(self._by_token) > _MAX_RECEIPTS * 4:
            self._by_token.pop(next(iter(self._by_token)))

    def _register_tokens(self, receipt: _Receipt) -> tuple[str, str]:
        one, two = ("dcm_" + token_urlsafe(18) for _ in range(2))
        self._by_token[one] = receipt, True
        self._by_token[two] = receipt, False
        self._prune(receipt.made_at)
        return one, two

    async def async_send(self, binding: Binding, notice: ChannelNotice, *, edit: bool = False) -> bool:
        """Deliver a notice. The buttons of an earlier one with the same key stop working.
        False means unavailable/failed, not read."""
        async with self._send_lock:
            return await self._send(binding, notice, edit)

    async def _send(self, binding: Binding, notice: ChannelNotice, edit: bool) -> bool:
        if self._closed or not await _admin(self.hass, binding.user_id, external=isinstance(binding, TelegramBinding)) or self._closed:
            return False
        # The channel lock and administrator lookup may both have yielded
        # to a newer plan or preference. Check before creating any delivery.
        if notice.allowed is not None and not notice.allowed():
            return False
        key = binding, notice.key
        prior = self._latest.get(key)
        if prior is not None:
            prior.closed = True
        now = time.time()
        receipt = _Receipt(binding, notice, now, prior.tag if prior is not None else token_urlsafe(12))
        self._latest[key] = receipt
        actionable = (notice.eligible and notice.expires is not None
                      and math.isfinite(notice.expires) and notice.expires > now)
        self._prune(now)
        try:
            if isinstance(binding, MobileBinding):
                return await self._send_mobile(binding, receipt, actionable)
            # Telegram does not alert for an edited message: only an answered request replaces its own message.
            return await self._send_telegram(binding, receipt, prior if edit else None, actionable)
        except (HomeAssistantError, OSError, TimeoutError):
            receipt.closed = True
            return False

    async def async_replace(self, binding: Binding, notice: ChannelNotice) -> bool:
        return await self.async_send(binding, notice, edit=True)

    async def _send_mobile(self, binding: MobileBinding, receipt: _Receipt, actionable: bool) -> bool:
        service = _mobile_service(self.hass, binding)
        if service is None:
            return False
        n = receipt.notice
        uri = _local_path(n.path)
        actions: list[dict[str, Any]] = [{"action": "URI", "title": n.labels[-1], "uri": uri}]
        if actionable:
            if self._mobile_unsub is None:
                self._mobile_unsub = self.hass.bus.async_listen(_MOBILE_EVENT, self._mobile_callback)
            actions[:0] = [{"action": token, "title": title, "authenticationRequired": True}
                           for title, token in zip(n.labels[:-1], self._register_tokens(receipt), strict=False)]
        await self.hass.services.async_call("notify", service, {
            "title": n.title, "message": n.message,
            "data": {"tag": "dcm:" + receipt.tag, "actions": actions, "url": uri, "clickAction": uri},
        }, blocking=True)
        return True

    def _subscribe_telegram(self, bot_id: int) -> None:
        if bot_id in self._telegram_unsub:
            return

        async def receive(kind: str, data: dict[str, Any]) -> None:
            if kind == "telegram_callback":
                await self._telegram_callback(bot_id, data)

        # HA's telegram_bot uses this in-process dispatcher from the bot update
        # handler. Do not listen to the public telegram_callback event or to
        # state_changed, which can be created through the public HA API.
        self._telegram_unsub[bot_id] = async_dispatcher_connect(
            self.hass, f"telegram_bot_update_event_{bot_id}", receive,
        )

    async def _send_telegram(self, binding: TelegramBinding, receipt: _Receipt,
                             prior: _Receipt | None, actionable: bool) -> bool:
        entry = _telegram_entry(self.hass, binding)
        if entry is None or not self.hass.services.has_service(_TELEGRAM, "send_message"):
            return False
        n = receipt.notice
        buttons: list[list[list[str]]] = []
        bot_id = _telegram_bot(self.hass, binding, entry)
        receipt.bot_id = bot_id
        if (uri := _telegram_link(self.hass, n.path)) is not None:
            buttons.append([[n.labels[-1], uri]])
        if actionable and bot_id is not None:
            self._subscribe_telegram(bot_id)
            buttons.insert(0, [[title, token] for title, token in
                               zip(n.labels[:-1], self._register_tokens(receipt), strict=False)])
        data: dict[str, Any] = {
            "config_entry_id": binding.bot_entry_id, "chat_id": binding.chat_id,
            "message": f"{n.title}\n{n.message}", "parse_mode": "plain_text",
            "disable_web_page_preview": True, "inline_keyboard": buttons,
        }
        if (prior is not None and prior.message_id is not None and prior.bot_id == bot_id
                and self.hass.services.has_service(_TELEGRAM, "edit_message")):
            try:
                await self.hass.services.async_call(_TELEGRAM, "edit_message", {
                    **data, "message_id": prior.message_id,
                }, blocking=True)
                receipt.message_id = prior.message_id
                return True
            except HomeAssistantError:
                # A deleted/old Telegram message might not be editable. Its
                # tokens are already revoked; deliver the current state once.
                if n.allowed is not None and not n.allowed():
                    receipt.closed = True
                    return False
        response = await self.hass.services.async_call(_TELEGRAM, "send_message", data, blocking=True, return_response=True)
        receipt.message_id = _message_id(response, binding.chat_id)
        return receipt.message_id is not None

    async def _respond(self, receipt: _Receipt, approve: bool, channel: str) -> str:
        # Put the intent into an already-handled state before the first await.
        n = receipt.notice
        if receipt.handled:
            return n.handled
        if receipt.closed or self._closed:
            return n.superseded
        if n.expires is None or time.time() >= n.expires:
            return n.expired
        receipt.handled = True
        try:
            return await self.decide(ChannelAction(n.key, approve, receipt.binding.user_id, channel, n.audit))
        except (HomeAssistantError, OSError, TimeoutError):
            return n.failed

    async def _mobile_callback(self, event: Event[Any]) -> None:
        action = event.data.get("action")
        result = self._by_token.get(action) if isinstance(action, str) and _TOKEN.fullmatch(action) else None
        if result is None or event.origin is not EventOrigin.remote:
            return
        receipt, approve = result
        binding = receipt.binding
        if (not isinstance(binding, MobileBinding) or event.context.user_id != binding.user_id
                or not await _admin(self.hass, binding.user_id)):
            return
        if (service := _mobile_service(self.hass, binding)) is None:
            return
        feedback = await self._respond(receipt, approve, "mobile_app")
        try:
            # Separate feedback tag: don't overwrite a newer verified result
            # while the central lifecycle concurrently publishes its update.
            await self.hass.services.async_call("notify", service, {
                "title": receipt.notice.title, "message": feedback,
                "data": {"tag": "dcm-feedback:" + receipt.tag, "url": _local_path(receipt.notice.path),
                         "clickAction": _local_path(receipt.notice.path)},
            }, blocking=True)
        except (HomeAssistantError, OSError, TimeoutError):
            pass

    async def _telegram_callback(self, bot_id: int, data: Mapping[str, Any]) -> None:
        token = data.get("data")
        result = self._by_token.get(token) if isinstance(token, str) and _TOKEN.fullmatch(token) else None
        if result is None:
            return
        receipt, approve = result
        binding = receipt.binding
        if not isinstance(binding, TelegramBinding):
            return
        bot = _object(data.get("bot"))
        message = _object(data.get("message"))
        chat = _object(message.get("chat"))
        callback_id = data.get("id")
        if (receipt.message_id is None or receipt.bot_id != bot_id or bot.get("id") != bot_id
                or bot.get("config_entry_id") != binding.bot_entry_id or data.get("chat_id") != binding.chat_id
                or data.get("user_id") != binding.sender_id or chat.get("id") != binding.chat_id
                or chat.get("type") != "private" or message.get("message_id") != receipt.message_id
                or not isinstance(callback_id, str) or not callback_id
                or not await _admin(self.hass, binding.user_id, external=True)):
            return
        entry = _telegram_entry(self.hass, binding)
        if entry is None or _telegram_bot(self.hass, binding, entry) != bot_id:
            return
        feedback = await self._respond(receipt, approve, "telegram")
        try:
            await self.hass.services.async_call(_TELEGRAM, "answer_callback_query", {
                "config_entry_id": binding.bot_entry_id,
                "callback_query_id": callback_id, "message": feedback[:200], "show_alert": True,
            }, blocking=True)
        except (HomeAssistantError, OSError, TimeoutError):
            # Telegram may expire click acknowledgments while fresh NCO data
            # is fetched. Fall back to the same explicitly bound private chat.
            try:
                await self.hass.services.async_call(_TELEGRAM, "send_message", {
                    "config_entry_id": binding.bot_entry_id, "chat_id": binding.chat_id,
                    "parse_mode": "plain_text", "message": f"{receipt.notice.title}\n{feedback}",
                }, blocking=True)
            except (HomeAssistantError, OSError, TimeoutError):
                return
