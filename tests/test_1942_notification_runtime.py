"""Actual NativeRuntime publication across asynchronous local notification delivery."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import energy_setup
from custom_components.daikin_cycle_ml import native_notification_center as notices
from custom_components.daikin_cycle_ml import native_runtime as runtime_module
from custom_components.daikin_cycle_ml.control import ControlTracker
from homeassistant.config_entries import ConfigEntryState

PRICE = "cheap_hours_preheat"
NOW = 1798581540.0


@pytest.mark.parametrize("transition", ["unchanged", "function_off", "fixed_tariff"])
async def test_runtime_keeps_queued_plan_audit_but_rechecks_latest_delivery_policy(
    hass, monkeypatch, transition
):
    clock = [NOW]
    monkeypatch.setattr(notices, "time", SimpleNamespace(time=lambda: clock[0]))
    entry = MockConfigEntry(
        domain="daikin_cycle_ml",
        title="Fixture pump",
        state=ConfigEntryState.LOADED,
        options={
            "native_notifications_enabled": True,
            "native_notify_target": "notify.fixture_notices",
            "native_notify_path": "/dashboard/heating",
            "native_notify_modes": ["plan"],
        },
    )
    entry.add_to_hass(hass)
    coord = SimpleNamespace(
        energy_setup={"lines": {"import_price": {"entity": "sensor.fixture_dynamic"}}},
        dhw_usage={},
        entry=entry,
    )

    def plan(ts, kind="dynamic"):
        return {
            "ts": ts,
            "price_kind": kind,
            "actions": [{"kind": "preheat", "start": NOW + 3600, "end": NOW + 7200}],
        }

    coord.day_plan = plan(NOW)
    tracker = ControlTracker(hass, coord, entry.entry_id)
    coord.control = tracker
    entry.runtime_data = coord
    runtime = runtime_module.NativeRuntime(hass, entry, tracker)
    tracker.native = runtime
    assert runtime.current(), "HA fixture must represent a loaded runtime"
    status = [
        {
            "mode": "off",
            "phase": "restored",
            "functions": {},
            "requested_modes": {PRICE: "advise"},
            "function_modes": {PRICE: "advise"},
        }
    ]

    async def scan():
        return status[0]

    monkeypatch.setattr(runtime, "scan", scan)
    monkeypatch.setattr(runtime_module.native_trim_self, "rescue", AsyncMock(return_value=False))
    monkeypatch.setattr(runtime_module.native_self_check, "rescue", AsyncMock(return_value=False))
    monkeypatch.setattr(runtime_module.native_notice, "report", lambda *a, **k: "unclaimed")
    delivered = []

    async def notify(call):
        delivered.append(call.data["message"])

    hass.services.async_register("notify", "fixture_notices", notify)
    entered, release = asyncio.Event(), asyncio.Event()
    real_link = notices.native_notification_link.link

    async def delayed_link(*a, **kw):
        entered.set()
        await release.wait()
        return await real_link(*a, **kw)

    monkeypatch.setattr(notices.native_notification_link, "link", delayed_link)
    try:
        runtime.dirty = True
        await runtime.refresh()
        await asyncio.wait_for(entered.wait(), 2)
        assert not delivered and runtime.current()
        assert runtime.status["requested_modes"][PRICE] == "advise"
        if transition != "unchanged":
            clock[0] += 1
            if transition == "function_off":
                status[0] = {
                    **status[0],
                    "requested_modes": {PRICE: "off"},
                    "function_modes": {PRICE: "off"},
                }
            else:
                fixed = {"lines": {"import_price": {"number": 0.25}, "export_price": {}}}
                monkeypatch.setattr(energy_setup, "async_detect", AsyncMock(return_value=fixed))
                assert await energy_setup.async_refresh(hass, coord) == fixed
                assert coord.energy_setup == fixed
            coord.day_plan = plan(clock[0], "fixed" if transition == "fixed_tariff" else "dynamic")
            runtime.dirty = True
            await runtime.refresh()
            assert (
                runtime.status == status[0]
                and runtime.current()
                and not runtime.notifications.stale_plan
            )
            assert not notices._plan_notification_allowed(
                runtime.status, PRICE, notices._fixed_price(coord.day_plan, coord)
            )
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(runtime.notifications.view()) == 1
        assert runtime.notifications.view()[0]["command"] == "not_sent"
        assert len(delivered) == int(transition == "unchanged"), (
            transition,
            runtime.notifications.view(),
        )
    finally:
        release.set()
        runtime.stop()
