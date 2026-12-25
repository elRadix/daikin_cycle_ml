"""#1671: Room start/stop on Automatic with ESPAltherma 1.x and Onecta, from saving to the confirmed stop.

On a live install the compressor stood still, the unit named no mode, and DCM offered no permission."""
from __future__ import annotations

import time

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from tests import loop_clock
from tests.test_1086_live_provider import blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1671_espaltherma_v1 import MODE, SPACE, V1

RUN = dict(running=True, run_min=90, safe_to_adjust=True, mode="heating")
IDLE = dict(running=False, run_min=0.0, safe_to_adjust=False, mode="unknown")
WATER = dict(running=True, run_min=20, safe_to_adjust=False, mode="dhw")


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("facts", [RUN, IDLE, WATER], ids=["heating", "pause", "hot_water"])
async def test_permission_stop_and_confirmation(hass, tmp_path, monkeypatch, freezer, hass_admin_user, facts):
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, *_ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True)
    coordinator, user, registry = entry.runtime_data, hass_admin_user.id, er.async_get(hass)
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    unit = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "esp-unit")})
    esp = registry.async_get_or_create("sensor", "mqtt", "espaltherma", config_entry=mqtt, device_id=unit.id,
                                       suggested_object_id="althermasensors").entity_id
    climate = _role(hass, _device(hass, "daikin_onecta", "cloud"), "climate",
                    "gw_climateControlMainZone_leavingWaterTemperature", "leaving_water_temperature", state="heat")
    coordinator._heat_loss = {"published": True}
    coordinator.indoor_temp_entity = "sensor.indoor"
    coordinator.backtest = {"history_days": 15, "blueprints": {ROOM: {"days": 15}}}
    start = time.time() - 15 * 86400
    coordinator.observation_history = {"water_days": [], "hours": [
        {"ts": start + d * 86400 + n * 3600, "day": str(d), "room": 22.0, "t_out": 12.0, "run": 1.0}
        for d in range(14) for n in range(6)]}
    cycle = hass.states.get(registry.async_get_entity_id("sensor", "daikin_cycle_ml",
                                                         f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
    auto = {**cycle.attributes["automation"], "room_c": 22, "outdoor_c": 12, "defrost": False, "curve_learning": False, **facts}
    coordinator.data.state = "running" if auto["running"] else "idle"
    coordinator.data.last_record = {"mode": "heating", "end_ts": time.time() - 3700}

    async def scan(value, tick=2):
        freezer.tick(tick)
        coordinator.day_plan = {"now": time.time()}
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        hass.states.async_set(climate, value, force_update=True)
        hass.states.async_set(esp, "Online", {**V1, SPACE: "ON" if value == "heat" else "OFF",
                                              MODE: "Heating" if value == "heat" else "Stop"}, force_update=True)
        for _ in range(5):
            hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes, controls={}, automation=dict(auto)))
            runtime.schedule()
            await hass.async_block_till_done(wait_background_tasks=True)
            outcome = runtime.status["functions"][ROOM]
            if outcome not in ("cycle_changed", "installation_changed", "binding_changed"):
                break
        return outcome

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)

    try:
        await scan("heat")
        pick = dict(backend="onecta", operation="space_heating", target=climate, feedback=esp)
        offered = await np.administer(hass, entry, user, {"action": "review", **pick})
        await np.administer(hass, entry, user, {"action": "confirm", **pick, "same_physical_pump": True,
                                                "review_token": offered["review_token"]})
        await command("save_profile", **dict(edit(await command("read_profiles"), ROOM), mode="act"))
        calls = async_mock_service(hass, "climate", "set_hvac_mode")
        assert await scan("heat") == "awaiting_consent", runtime.function_reviews
        assert not calls                                            # saving Automatic alone sends nothing
        if facts is IDLE:
            assert runtime.status["native_advice"]["decisions"][ROOM] == "keep_native"      # was protected_or_stale
        view = await command("read_profiles")
        row = view["profiles"][ROOM]
        await command("authorize_function", feature=ROOM, scope=row["scope"], revision=view["revision"],
                      ticket=row["function"]["ticket"])
        await scan("heat")
        if facts is WATER:
            assert not calls                                        # permission never interrupts hot water
            auto.update(RUN)
            await scan("heat")
        assert [c.data["hvac_mode"] for c in calls] == ["off"]
        assert await scan("off", tick=40) in ("confirmed", "holding")
        assert await scan("off") == "holding" and len(calls) == 1
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
