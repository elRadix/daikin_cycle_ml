"""M7.5: the control actions the card shows to administrators only
(Release all, Apply, Dismiss) are refused for other logged-in users by the
services too. Calls without a user (automations, the fail-safe) and the
mobile notification's Apply / Dismiss keep working."""
from __future__ import annotations

from typing import Any

import pytest

from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
from tests.test_645_ask import TRIM_ADVICE, _entry


async def _advice(hass: HomeAssistant) -> str:
    res = await hass.services.async_call(DOMAIN, "report_action", {**TRIM_ADVICE, "ask": True},
                                         blocking=True, return_response=True)
    return str(res["advice_id"])


@pytest.mark.parametrize("service", ["approve_advice", "dismiss_advice", "release_control"])
async def test_non_admin_users_are_refused(hass: HomeAssistant, hass_read_only_user: Any, service: str) -> None:
    await _entry(hass)
    data = {} if service == "release_control" else {"advice_id": await _advice(hass)}
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, service, data, blocking=True,
                                       context=Context(user_id=hass_read_only_user.id))
    inactive = await hass.auth.async_create_user("gone", group_ids=["system-admin"])
    await hass.auth.async_deactivate_user(inactive)
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, service, data, blocking=True, context=Context(user_id=inactive.id))
    with pytest.raises(Unauthorized):                      # a user id that no longer exists
        await hass.services.async_call(DOMAIN, service, data, blocking=True, context=Context(user_id="nobody"))


async def test_admins_and_calls_without_a_user_pass(hass: HomeAssistant, hass_admin_user: Any) -> None:
    await _entry(hass)
    out = await hass.services.async_call(DOMAIN, "dismiss_advice", {"advice_id": await _advice(hass)},
                                         blocking=True, return_response=True,
                                         context=Context(user_id=hass_admin_user.id))
    assert out["automation"] == "automation.trim"
    out = await hass.services.async_call(DOMAIN, "approve_advice", {"advice_id": await _advice(hass)},
                                         blocking=True, return_response=True)          # an automation: no user
    assert out["automation"] == "automation.trim"
    res = await hass.services.async_call(DOMAIN, "release_control", {}, blocking=True, return_response=True,
                                         context=Context(user_id=hass_admin_user.id))
    assert res["failed"] == []


def test_restore_error_text_is_readable() -> None:
    """Older Home Assistant gives only 'service_not_found'; a timeout has no text."""
    from homeassistant.exceptions import HomeAssistantError, ServiceNotFound

    from custom_components.daikin_cycle_ml.control import _error_text

    assert _error_text(ServiceNotFound("climate", "set_temperature"), "climate", "set_temperature") == (
        "Action climate.set_temperature not found")
    assert _error_text(TimeoutError(), "number", "set_value") == "TimeoutError"
    assert _error_text(HomeAssistantError("refused"), "number", "set_value") == "refused"
