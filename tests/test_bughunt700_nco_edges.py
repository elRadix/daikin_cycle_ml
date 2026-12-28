"""Entry-local rollback and receiver lifecycle regressions."""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml import native_p1p2_receipts as receipts
from custom_components.daikin_cycle_ml import native_self_check as check
from tests.test_1086_live_provider import blueprint, real_reload  # noqa: F401
from tests.test_1461_p1p2_review import confirm, site
from tests.test_1538_self_confirmed_heating import unit  # noqa: F401


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("fence", ["manual", "unload", "unload_before"])
async def test_rescue_rechecks_after_durable_return_claim(hass, unit, monkeypatch, fence):  # noqa: F811
    s = unit
    await s.scan("off", "off")
    assert await s.scan("off", "off") == "holding"
    s.runtime.supervised[s.name] = time.time() - check.LOST_S - 1
    original = hass.async_add_executor_job

    async def executor(fn, *args):
        result = await original(fn, *args)
        if fn is check._held and fence == "unload_before":
            monkeypatch.setattr(s.runtime, "current", lambda: False)
        if fn is check._returning:
            if fence == "manual":
                hass.states.async_set(s.climate, "cool")
            else:
                monkeypatch.setattr(s.runtime, "current", lambda: False)
        return result

    # Exercise genuine persisted fleet change and rescue entry point. No mocked journal.
    monkeypatch.setattr(hass, "async_add_executor_job", executor)
    assert not await check.rescue(s.runtime, "lost", s.name)
    assert [c.data["hvac_mode"] for c in s.calls] == ["off"]


@pytest.mark.parametrize("race", ["closed", "inactive", "cancelled", "closed_cancelled"])
async def test_raw_subscription_does_not_leak_when_entry_stops_during_await(hass, monkeypatch, race):
    s = site(hass)
    pair = await confirm(hass, s)
    runtime = NS(hass=hass, entry=s.entry, current=lambda: True, schedule=lambda: None)
    cleanups = []
    monkeypatch.setattr(receipts.mqtt, "async_subscribe_connection_status",
                        lambda *_: lambda: cleanups.append("status"))
    monkeypatch.setattr(receipts.mqtt, "is_connected", lambda *_: True)

    async def subscribe(*_, **__):
        if race == "inactive":
            runtime.current = lambda: False
        elif race.startswith("closed"):
            receipts.close(runtime)
        if race.endswith("cancelled"):
            raise asyncio.CancelledError
        return lambda: cleanups.append("messages")

    monkeypatch.setattr(receipts.mqtt, "async_subscribe", subscribe)
    if race.endswith("cancelled"):
        with pytest.raises(asyncio.CancelledError):
            await receipts.synchronize(runtime)
    else:
        await receipts.synchronize(runtime)
    assert getattr(runtime, "raw_p1p2", None) is None
    assert receipts.registered(hass, pair.binding) is None
    assert sorted(cleanups) == (["status"] if race.endswith("cancelled") else ["messages", "status"])


async def test_future_feedback_does_not_inherit_peer_freshness(hass, freezer):
    """Clock rollback cannot make a future actuator report usable by means of a peer."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.daikin_cycle_ml.native_liveness import current
    from custom_components.daikin_cycle_ml.native_provider import Blocked
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id,
                                                    identifiers={("mqtt", "esp")})
    registry = er.async_get(hass)
    target = registry.async_get_or_create("number", "mqtt", "target", config_entry=entry,
                                          device_id=device.id).entity_id
    peer = registry.async_get_or_create("sensor", "mqtt", "water", config_entry=entry,
                                        device_id=device.id).entity_id
    hass.states.async_set(target, "1")
    freezer.tick(-60)
    hass.states.async_set(peer, "30")
    with pytest.raises(Blocked, match="untrusted_feedback"):
        current(hass, target, time.time())
    hass.states.async_set(target, "1", force_update=True)
    assert current(hass, target, time.time())[0].state == "1"


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_rescue_does_not_publish_from_unloaded_runtime(hass, unit, monkeypatch):  # noqa: F811
    from homeassistant.components.persistent_notification import (
        _async_get_or_create_notifications as notes,
    )

    s = unit
    await s.scan("off", "off")
    assert await s.scan("off", "off") == "holding"
    s.runtime.supervised[s.name] = time.time() - check.LOST_S - 1
    calls = []

    async def restore(service):
        calls.append(service.data["hvac_mode"])
        monkeypatch.setattr(s.runtime, "current", lambda: False)

    hass.services.async_register("climate", "set_hvac_mode", restore)
    assert await check.rescue(s.runtime, "lost", s.name)
    assert calls == ["heat"]
    key = f"dcm_native_{s.entry.entry_id}_heating_restored"
    assert key not in notes(hass)


@pytest.mark.parametrize("operation", ["hot_water_boost", "space_heating"])
@pytest.mark.parametrize("invalid", ["disabled", "foreign"])
async def test_invalid_split_sensor_cannot_hide_own_combined_readback(hass, operation, invalid):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.daikin_cycle_ml import native_pairing as pairing
    from custom_components.daikin_cycle_ml.const import DOMAIN
    from homeassistant.helpers import entity_registry as er
    from tests.test_1334_adapter_isolation import _device, _role
    from tests.test_1474_options import options
    from tests.test_1671_espaltherma_v1 import v1_home

    s = v1_home(hass)
    target = s.tank if operation == "hot_water_boost" else s.climate
    device = _device(hass, "mqtt", "another_gateway")
    bit = _role(hass, device, "binary_sensor", pairing._ESP_BITS[operation], state="off")
    if invalid == "disabled":
        er.async_get(hass).async_update_entity(bit, disabled_by=er.RegistryEntryDisabler.USER)
    else:
        source = _role(hass, device, "sensor", "different_pump_source", state="online")
        MockConfigEntry(domain=DOMAIN, data={"source_sensor": source}).add_to_hass(hass)
    route = "onecta-" + operation
    row, = pairing.review_candidates(hass, s.entry, route)
    assert row["feedback"] == s.esp and row["selectable"]
    flow = options(hass, s.entry)
    await flow.async_step_native_pairing({"route": route})
    result = await flow.async_step_native_pairing_target({"target": target})
    assert result["step_id"] == "native_pairing_confirm"
