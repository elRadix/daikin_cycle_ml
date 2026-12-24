"""Who may do what in the services and notifications of Daikin Cycle ML.

A call without a user comes from Home Assistant itself (an automation, a
blueprint, the fail-safe) and passes. A call by a person needs the rights
that the cards ask for: an administrator to change the setup or the learned
data, control of the entity to report a change on it.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.exceptions import Unauthorized

Handler = Callable[[HomeAssistant, ServiceCall], Awaitable[dict[str, Any]]]


async def is_admin_or_system(hass: HomeAssistant, context: Context) -> bool:
    """No user (Home Assistant itself) or an active administrator."""
    if context.user_id is None:
        return True
    user = await hass.auth.async_get_user(context.user_id)
    return user is not None and user.is_active and user.is_admin


async def require_admin_if_user(hass: HomeAssistant, call: ServiceCall) -> None:
    if not await is_admin_or_system(hass, call.context):
        raise Unauthorized(context=call.context)


async def require_control_if_user(hass: HomeAssistant, call: ServiceCall, entities: Iterable[str]) -> None:
    """A person reports only on entities they may control themselves."""
    if call.context.user_id is None:
        return
    user = await hass.auth.async_get_user(call.context.user_id)
    if user is None or not user.is_active or not all(
            user.permissions.check_entity(entity, POLICY_CONTROL) for entity in entities):
        raise Unauthorized(context=call.context)


async def admin_if_user(hass: HomeAssistant, handler: Handler, call: ServiceCall) -> dict[str, Any]:
    """Run ``handler`` for Home Assistant itself or an administrator."""
    await require_admin_if_user(hass, call)
    return await handler(hass, call)
