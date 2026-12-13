"""Defensive checks of the manual action boundary using harmless stubs."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, Unauthorized

from custom_components.daikin_cycle_ml import services
from custom_components.daikin_cycle_ml.const import DOMAIN


@pytest.mark.parametrize(
    ("action", "data"),
    [
        ("run_maintenance", {"entry_id": "test"}),
        ("assign_legacy_db", {"entry_id": "test", "target_entry_id": "other"}),
        ("archive_legacy_db", {"entry_id": "test"}),
        ("export_legacy_db", {"entry_id": "test"}),
    ],
)
async def test_database_actions_check_role_before_invoking_handler(hass, monkeypatch, action, data):
    handler = AsyncMock(return_value=None)
    monkeypatch.setattr(services, "_handle_" + action, handler)
    inactive_admin = SimpleNamespace(is_active=False, is_admin=True)
    viewer = SimpleNamespace(is_active=True, is_admin=False)
    admin = SimpleNamespace(is_active=True, is_admin=True)
    users = {"inactive-admin": inactive_admin, "viewer": viewer, "admin": admin}
    monkeypatch.setattr(hass.auth, "async_get_user", AsyncMock(side_effect=users.get))
    await services.async_register_services(hass)

    with_response = action != "run_maintenance"
    if with_response:
        handler.return_value = {"ok": True}
    for user_id in (None, "unknown", "inactive-admin", "viewer"):
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN, action, data, blocking=True, return_response=with_response,
                context=Context(user_id=user_id),
            )
    handler.assert_not_awaited()

    result = await hass.services.async_call(
        DOMAIN, action, data, blocking=True, return_response=with_response,
        context=Context(user_id="admin"),
    )
    handler.assert_awaited_once()
    assert result == ({"ok": True} if with_response else None)


async def test_database_export_and_maintenance_validate_the_entry_before_work(hass, monkeypatch):
    coordinator = SimpleNamespace(async_run_maintenance=AsyncMock())
    foreign = SimpleNamespace(entry_id="other", domain="other", runtime_data=coordinator)
    monkeypatch.setattr(hass.config_entries, "async_get_entry", {"other": foreign}.get)
    run_io = AsyncMock()
    monkeypatch.setattr(hass, "async_add_executor_job", run_io)
    call = SimpleNamespace(data={"entry_id": "other"})
    with pytest.raises(HomeAssistantError) as err:
        await services._handle_run_maintenance(hass, call)
    assert err.value.translation_key == "unknown_entry"
    assert await services._handle_export_legacy_db(hass, call) == {
        "ok": False, "reason": "entry_not_found",
    }
    coordinator.async_run_maintenance.assert_not_awaited()
    run_io.assert_not_awaited()
