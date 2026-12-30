"""Isolated native notification lifecycle: civil-time boundaries and in-flight policy changes."""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import native_notification_center as module
from tests.test_1725_notification_policy import PRICE, _center

ZONE = ZoneInfo("Europe/Brussels")


def stamp(hour, minute, *, month=10, day=25, fold=0):
    return datetime(2026, month, day, hour, minute, tzinfo=ZONE, fold=fold).timestamp()


@pytest.mark.parametrize("fold", [0, 1])
@pytest.mark.parametrize("minute,allowed", [(10, True), (30, False), (50, True)])
async def test_quiet_hours_both_occurrences_of_dst_fold(hass, monkeypatch, fold, minute, allowed):
    await hass.config.async_set_time_zone("Europe/Brussels")
    center, delivered = _center(hass, monkeypatch)
    now = stamp(2, minute, fold=fold)
    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: now))
    hass.config_entries.async_update_entry(
        center.entry,
        options={
            **center.entry.options,
            "quiet_hours_enabled": True,
            "quiet_hours_start": "02:15",
            "quiet_hours_end": "02:45",
        },
    )
    try:
        # Use the actual plan observer and actual HA notify service.
        center.observe(
            {"requested_modes": {PRICE: "advise"}},
            {
                "ts": now,
                "price_kind": "dynamic",
                "actions": [{"kind": "preheat", "start": now + 3600, "end": now + 7200}],
            },
            now,
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        assert bool(delivered) is allowed
    finally:
        center.close()


@pytest.mark.parametrize(
    "transition", ["quiet", "unload", "unchanged", "fixed_tariff", "function_off"]
)
async def test_queued_plan_respects_delivery_time_policy(hass, monkeypatch, transition):
    await hass.config.async_set_time_zone("Europe/Brussels")
    center, delivered = _center(hass, monkeypatch)
    now = stamp(21, 59, month=12, day=29)
    clock = [now]
    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: clock[0]))
    hass.config_entries.async_update_entry(
        center.entry,
        options={
            **center.entry.options,
            "quiet_hours_enabled": True,
            "quiet_hours_start": "22:00",
            "quiet_hours_end": "07:00",
        },
    )
    entered, release = asyncio.Event(), asyncio.Event()
    real_link = module.native_notification_link.link

    async def blocked_link(*args, **kwargs):
        entered.set()
        await release.wait()
        return await real_link(*args, **kwargs)

    monkeypatch.setattr(module.native_notification_link, "link", blocked_link)
    status = {"requested_modes": {PRICE: "advise"}, "function_modes": {PRICE: "advise"}}

    def day(ts, price="dynamic"):
        return {
            "ts": ts,
            "price_kind": price,
            "actions": [{"kind": "preheat", "start": now + 3600, "end": now + 7200}],
        }

    try:
        center.runtime.status = status
        await center.refresh(status, day(now))
        await asyncio.wait_for(entered.wait(), 2)
        assert not delivered
        if transition == "quiet":
            clock[0] = now + 120
        elif transition == "unload":
            center.close()
        elif transition == "fixed_tariff":
            clock[0] = now + 1
            center.runtime.tracker.coordinator.energy_setup = {
                "lines": {"import_price": {"number": 0.25}}
            }
            await center.refresh(status, day(clock[0], "fixed"))
            assert not center.stale_plan
        elif transition == "function_off":
            clock[0] = now + 1
            center.runtime.status = {
                "requested_modes": {PRICE: "off"},
                "function_modes": {PRICE: "off"},
            }
            await center.refresh(center.runtime.status, day(clock[0]))
            assert not center.stale_plan
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(delivered) == int(transition == "unchanged"), (transition, center.view())
    finally:
        release.set()
        center.close()
