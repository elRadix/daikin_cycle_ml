"""Report only verified ownership transitions, independently of profile import."""
from __future__ import annotations

from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant


def ownership(status: dict[str, Any]) -> str:
    phase = status["phase"]
    if phase == "recovery_required" or (phase in ("sending", "held", "returning", "active")
                                        and status["mode"] == "off"):
        return "recovery"
    if phase == "restored":
        return "restored"
    if phase in ("active", "sending", "held", "returning") and status["mode"] in ("ask", "act"):
        return "native"
    if phase in ("disabling", "disabled", "enabling", "fenced", "deleting", "recreating"):
        return "pending"
    return "unclaimed"


def report(hass: HomeAssistant, entry: str, prior: str, status: dict[str, Any]) -> str:
    current = ownership(status)
    status["ownership"] = current
    if current == prior or current == "pending":
        return prior
    key = f"dcm_ownership_{entry}"
    messages = {
        "recovery": "Ownership could not be verified. Check the original automation, device and pending commands before intervening.",
        "native": "Comfort Trim handoff verified. Native control owns the selected channel. The original automation is disabled.",
        "restored": "Comfort Trim rollback verified. The original automation is enabled again.",
    }
    # Reopening an old restored record does not prove a new rollback.
    if current == "unclaimed" or (current == "restored" and prior not in ("native", "recovery")):
        persistent_notification.async_dismiss(hass, key)
    else:
        persistent_notification.async_create(hass, messages[current], title="Daikin Cycle ML · Comfort Trim",
                                             notification_id=key)
    return current
