"""Entry-local, administrator-selected notification destinations."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from .conditional_fields import conditional_field

OFF_LABELS = {
    "en": ["Advice", "Ask", "Automatic", "Off / Stop", "Planner"],
    "pl": ["Zalecenie", "Pytaj", "Automatycznie", "Wyłącz / Zatrzymaj", "Planner"],
    "nl": ["Advies", "Vragen", "Automatisch", "Uit / Stop", "Planner"],
    "fr": ["Conseil", "Demander", "Automatique", "Arrêt", "Planification"],
    "it": ["Consiglio", "Chiedi", "Automatico", "Spento / Stop", "Pianificazione"],
    "de": ["Beraten", "Fragen", "Automatisch", "Aus / Stopp", "Planung"],
}
MODES = ("advise", "ask", "act", "off", "plan")
LOCAL_PATH = re.compile(r"/(?!/)[A-Za-z0-9._/-]{0,192}(?:\?[A-Za-z0-9._&=%/-]{0,192})?\Z")
DEFAULT_PATH = "/lovelace/0"       # as long as this stands, DCM looks for the Planner card itself
_CHAT = re.compile(r"[1-9][0-9]{0,15}\Z")
_MOBILE = re.compile(r"notify\.mobile_app_[a-z0-9_]+\Z")
_NOTIFY = re.compile(r"notify\.[a-z0-9_]+\Z")
_ENABLE = "native_notifications_enabled"


def _positive_id(value: Any) -> int | None:
    if type(value) is int and value > 0:
        return value
    return int(value) if type(value) is str and value.isascii() and value.isdecimal() and len(value) <= 16 and int(value) else None


@dataclass(frozen=True)
class Settings:
    enabled: bool
    modes: frozenset[str]
    path: str
    admin: str
    mobile: str
    mobile_entry: str
    telegram_event: str
    telegram_entry: str
    telegram_chat: int | None
    notify: str

    @classmethod
    def read(cls, options: Any) -> Settings:
        configured = options.get("native_notify_modes")
        modes = (frozenset(x for x in configured if isinstance(x, str)) & frozenset(MODES)
                 if isinstance(configured, list) else frozenset(MODES))
        path = str(options.get("native_notify_path") or DEFAULT_PATH)
        path = path if LOCAL_PATH.fullmatch(path) else DEFAULT_PATH
        own = str(options.get("native_notify_target") or "")
        if not own and not options.get("native_notify_mobile") and not options.get("native_notify_telegram_event"):
            # Nothing chosen here: use the destination that DCM's alerts already have (#1584).
            own = str(options.get("notify_service") or "")
        return cls(
            options.get(_ENABLE) is True, modes, path,
            str(options.get("native_notify_admin") or ""),
            str(options.get("native_notify_mobile") or ""),
            str(options.get("native_notify_mobile_entry") or ""),
            str(options.get("native_notify_telegram_event") or ""),
            str(options.get("native_notify_telegram_entry") or ""),
            _positive_id(options.get("native_notify_telegram_chat")),
            own if _NOTIFY.fullmatch(own) else "",
        )


async def async_schema(hass: HomeAssistant, opts: Mapping[str, Any]) -> vol.Schema:
    lang = hass.config.language.partition("-")[0]
    svcs = hass.services.async_services().get("notify", {})
    mobile = sorted(f"notify.{key}" for key in svcs if key.startswith("mobile_app_"))
    apps = sorted(hass.config_entries.async_entries("mobile_app"), key=lambda entry: (entry.title, entry.entry_id))
    reg = er.async_get(hass)
    events = sorted(entry.entity_id for entry in reg.entities.values()
                    if entry.domain == "event" and entry.platform == "telegram_bot" and entry.disabled_by is None)
    admins = sorted((user for user in await hass.auth.async_get_users()
                     if user.is_active and user.is_admin and not user.system_generated), key=lambda user: user.name or "")
    labels = OFF_LABELS.get(lang, OFF_LABELS["en"])

    def choices(values: list[selector.SelectOptionDict]) -> selector.SelectSelector:
        return selector.SelectSelector(selector.SelectSelectorConfig(
            options=[selector.SelectOptionDict(value="", label="—"), *values],
            mode=selector.SelectSelectorMode.DROPDOWN))
    enabled = {"field": _ENABLE, "value": True}

    def field(name: str, prerequisite: str | None = None) -> Any:
        conditions: list[dict[str, Any]] = [enabled] if prerequisite is None else [enabled, {"field": prerequisite, "operator": "exists"}]
        return conditional_field(name, visible=conditions, description={"suggested_value": opts.get(name, "")})

    return vol.Schema({
        vol.Required(_ENABLE, default=opts.get(_ENABLE, False)): bool,
        conditional_field("native_notify_modes", required=True, visible=enabled,
                          default=opts.get("native_notify_modes", list(MODES))):
            selector.SelectSelector(selector.SelectSelectorConfig(multiple=True,
                options=[selector.SelectOptionDict(value=mode, label=label) for mode, label in zip(MODES, labels, strict=True)])),
        field("native_notify_admin"): choices([selector.SelectOptionDict(value=u.id, label=u.name or "—") for u in admins]),
        field("native_notify_mobile"): choices([selector.SelectOptionDict(value=item, label=item) for item in mobile]),
        field("native_notify_mobile_entry", "native_notify_mobile"): choices([selector.SelectOptionDict(value=entry.entry_id, label=entry.title) for entry in apps]),
        field("native_notify_telegram_event"): choices([selector.SelectOptionDict(value=e, label=e) for e in events]),
        field("native_notify_telegram_chat", "native_notify_telegram_event"): selector.TextSelector(),
        field("native_notify_target"): selector.TextSelector(),
        conditional_field("native_notify_path", visible=enabled, default=opts.get("native_notify_path", DEFAULT_PATH)): selector.TextSelector(),
    })


async def async_validate(hass: HomeAssistant, values: Mapping[str, Any]) -> tuple[dict[str, Any], str | None]:
    fields = ("native_notify_admin", "native_notify_mobile", "native_notify_mobile_entry", "native_notify_telegram_event",
              "native_notify_telegram_chat", "native_notify_target", "native_notify_path")
    out: dict[str, Any] = {field: str(values.get(field, "")).strip() for field in fields}
    out[_ENABLE] = values.get(_ENABLE) is True
    out["native_notify_modes"] = [mode for mode in MODES if mode in (values.get("native_notify_modes") or ())]
    out["native_notify_path"] = out["native_notify_path"] or DEFAULT_PATH
    out["native_notify_telegram_entry"] = ""
    if not LOCAL_PATH.fullmatch(out["native_notify_path"]):
        return out, "nco_invalid_path"
    if out["native_notify_target"] and not _NOTIFY.fullmatch(out["native_notify_target"]):
        return out, "nco_invalid_target"
    if not out[_ENABLE]:
        return out, None
    if out["native_notify_admin"]:
        owner = await hass.auth.async_get_user(out["native_notify_admin"])
        if owner is None or not owner.is_admin or not owner.is_active or owner.system_generated:
            return out, "nco_invalid_admin"
    service, app = out["native_notify_mobile"], out["native_notify_mobile_entry"]
    if app:
        entry = hass.config_entries.async_get_entry(app)
        if not service or entry is None or entry.domain != "mobile_app" or not out["native_notify_admin"]:
            return out, "nco_invalid_mobile"
    if service and not _MOBILE.fullmatch(service):
        return out, "nco_invalid_mobile"
    event, chat = out["native_notify_telegram_event"], out["native_notify_telegram_chat"]
    if event or chat:
        reg = er.async_get(hass).async_get(event)
        if (reg is None or reg.platform != "telegram_bot" or reg.domain != "event" or reg.disabled_by is not None
                or not reg.config_entry_id or not _CHAT.fullmatch(chat) or not out["native_notify_admin"]):
            return out, "nco_invalid_telegram"
        out["native_notify_telegram_entry"] = reg.config_entry_id
    return out, None
