"""The language of the person who has a DCM screen open (#1653).

Home Assistant translates the fixed texts of a form in the browser. A text that
DCM fills in is made on the server, whose language can be another one.
"""
from __future__ import annotations

from homeassistant.components.frontend.storage import async_user_store
from homeassistant.components.http.const import KEY_HASS_USER
from homeassistant.core import HomeAssistant
from homeassistant.helpers.http import current_request


async def own_language(hass: HomeAssistant) -> str:
    """The language in the user's profile, or the language of Home Assistant."""
    request = current_request.get()
    user = request.get(KEY_HASS_USER) if request is not None else None
    if user is None:
        return str(hass.config.language)
    chosen = (await async_user_store(hass, user.id)).data.get("language")
    # The browser stores {"language": "nl", "number_format": ...}.
    language = chosen.get("language") if isinstance(chosen, dict) else chosen
    return language if isinstance(language, str) and language else str(hass.config.language)
