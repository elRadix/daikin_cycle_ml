"""HA reload retains a legacy schedule's exact original without releasing it."""

from contextlib import AsyncExitStack
from copy import deepcopy

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.core import Context, HomeAssistant
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401


@pytest.mark.usefixtures("real_reload")
async def test_real_reload_preserves_schedule_until_explicit_scoped_release(
    hass: HomeAssistant, hass_admin_user,
) -> None:
    async def unload(entry_id: str) -> None:
        assert await hass.config_entries.async_unload(entry_id)
        await hass.async_block_till_done()

    async with AsyncExitStack() as stack:
        a = await _install(hass, "nc0_persisted_schedule_a")
        stack.push_async_callback(unload, a.entry_id)
        b = await _install(hass, "nc0_persisted_schedule_b")
        stack.push_async_callback(unload, b.entry_id)
        prior_a, prior_b = a.runtime_data, b.runtime_data
        old_a, tracker_b = control.tracker_of(prior_a), control.tracker_of(prior_b)
        assert old_a is not None and tracker_b is not None
        options = (dict(a.options), dict(b.options))
        schedule_calls = async_mock_service(hass, "daikin_onecta", "set_schedule_data")
        number_calls = async_mock_service(hass, "number", "set_value")

        water_a = "water_heater.nc0_persisted_schedule_a"
        key_a = f"{water_a}#schedule"
        key_b = "water_heater.nc0_persisted_schedule_b#schedule"
        owner = "automation.nc0_persisted_schedule_shared"
        schedules = {"heating": {"weekly": {
            "actions": {
                "monday": {
                    "11:00:00": {"domesticHotWaterTemperature": "comfort"},
                    "12:00:00": {"domesticHotWaterTemperature": "reheat"},
                },
                "tuesday": {"17:00:00": {"domesticHotWaterTemperature": "comfort"}},
            },
        }}}
        original = {
            "schedules": schedules, "weekday": "monday", "from": "11:00", "to": "13:00",
        }
        for entry, key in ((a, key_a), (b, key_b)):
            response = await hass.services.async_call(
                DOMAIN, "report_action", {
                    "entry_id": entry.entry_id, "automation": owner,
                    "blueprint": "smart_hot_water", "kind": "hold", "entity": key,
                    "old": "11:00", "new": "13:00", "restore": deepcopy(original),
                }, blocking=True, return_response=True,
            )
            assert response["recorded"] and response["kind"] == "hold"
        saved_a = deepcopy(old_a.state["held"])
        saved_b = deepcopy(tracker_b.state["held"])
        assert saved_a[key_a]["normal"] == original
        assert saved_b[key_b]["normal"] == original

        # Real unload saves through HA Store; the new tracker must load that
        # exact nested original without dispatching from an inherited hold.
        assert await hass.config_entries.async_reload(a.entry_id)
        await hass.async_block_till_done()
        assert a.runtime_data is not prior_a and b.runtime_data is prior_b
        current_a = control.tracker_of(a.runtime_data)
        assert current_a is not None and current_a is not old_a
        assert current_a.state["held"] == saved_a
        assert tracker_b.state["held"] == saved_b
        assert not schedule_calls and not number_calls

        # Exact entry and owner are both necessary after restoration from Store.
        miss = await hass.services.async_call(
            DOMAIN, "release_control", {
                "entry_id": a.entry_id, "automation": "automation.nc0_unrelated",
            }, blocking=True, return_response=True, context=Context(user_id=hass_admin_user.id),
        )
        assert not miss["released"] and not miss["failed"]
        assert current_a.state["held"] == saved_a and tracker_b.state["held"] == saved_b
        assert not schedule_calls and not number_calls

        released = await hass.services.async_call(
            DOMAIN, "release_control", {"entry_id": a.entry_id, "automation": owner},
            blocking=True, return_response=True, context=Context(user_id=hass_admin_user.id),
        )
        await hass.async_block_till_done()
        assert released == {"released": [key_a], "failed": [], "held": []}
        [request] = schedule_calls
        assert dict(request.data) == {"entity_id": water_a, "schedules": schedules}
        assert not number_calls and current_a.state["held"] == {}
        assert tracker_b.state["held"] == saved_b and b.runtime_data is prior_b
        assert (dict(a.options), dict(b.options)) == options
