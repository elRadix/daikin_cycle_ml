"""What an entry leaves in ``.storage``, for its removal (#1639)."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import ALERT_STORE_KEY, DOMAIN

_LOGGER = logging.getLogger(__name__)


def store_keys(entry_id: str, *, control: bool = True) -> list[str]:
    """The stores that belong to one entry only. ``control`` False keeps what could not be put back."""
    keys = [f"{ALERT_STORE_KEY}.{entry_id}", f"{DOMAIN}.boiler_{entry_id}", f"{DOMAIN}.native_notices.{entry_id}",
            f"{DOMAIN}.user_datasheets.{entry_id}", f"{DOMAIN}.model_profile.{entry_id}"]
    return [*keys, f"{DOMAIN}.control_{entry_id}"] if control else keys


async def async_remove_stores(hass: HomeAssistant, entry_id: str, *, control: bool) -> None:
    for key in store_keys(entry_id, control=control):
        try:
            await Store[dict[str, Any]](hass, 1, key).async_remove()
        except OSError:
            _LOGGER.exception("failed to remove %s", key.removesuffix(entry_id))


def remove_database(path: Path) -> None:
    """The database, with what SQLite can leave next to it."""
    path.unlink(missing_ok=True)
    for suffix in ("-wal", "-shm"):
        path.with_name(path.name + suffix).unlink(missing_ok=True)
