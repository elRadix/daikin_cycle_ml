"""One private-copy status notification per installation. No automation contents."""
from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations

from .const import DOMAIN


async def async_snapshot_notice(hass: HomeAssistant, entry_id: str, snapshot: str) -> None:
    """Only report actionable backup failures. An inert copy is never a migration."""
    key = f"{DOMAIN}_trim_backup_{entry_id}"
    if snapshot == "saved":
        persistent_notification.async_dismiss(hass, key)
    elif snapshot in ("changed", "unavailable"):
        messages = await async_get_translations(hass, hass.config.language, "common", [DOMAIN])
        prefix = f"component.{DOMAIN}.common.trim_backup_"
        persistent_notification.async_create(
            hass, messages[prefix + snapshot], title=messages[prefix + "title"], notification_id=key,
        )
