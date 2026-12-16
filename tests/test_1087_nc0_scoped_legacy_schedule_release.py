"""A scoped legacy Onecta schedule release leaves other HA holds intact."""

from contextlib import AsyncExitStack
from copy import deepcopy

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401


@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("shared_owner", [False, True], ids=["distinct-owners", "same-reported-owner"])
async def test_scoped_schedule_release_preserves_numeric_and_sibling_holds(
    hass: HomeAssistant, hass_admin_user, shared_owner: bool,
) -> None:
    async def unload(entry_id: str) -> None:
        assert await hass.config_entries.async_unload(entry_id)
        await hass.async_block_till_done()

    async with AsyncExitStack() as stack:
        a = await _install(hass, "nc0_schedule_a")
        stack.push_async_callback(unload, a.entry_id)
        b = await _install(hass, "nc0_schedule_b")
        stack.push_async_callback(unload, b.entry_id)
        coord_a, coord_b = a.runtime_data, b.runtime_data
        tracker_a, tracker_b = control.tracker_of(coord_a), control.tracker_of(coord_b)
        assert tracker_a is not None and tracker_b is not None
        options = (dict(a.options), dict(b.options))

        water_a = "water_heater.nc0_schedule_a"
        water_b = "water_heater.nc0_schedule_b"
        key_a, key_b = f"{water_a}#schedule", f"{water_b}#schedule"
        numeric = "number.nc0_schedule_a_target"
        schedule_owner = "automation.nc0_schedule_a"
        target_owner = "automation.nc0_numeric_a"
        # This is the legacy reported owner string, not an assertion that
        # one installed automation is physically bound to both entries.
        sibling_owner = schedule_owner if shared_owner else "automation.nc0_schedule_b"
        schedules = {"heating": {"weekly": {
            "actions": {"monday": {
                "11:00:00": {"domesticHotWaterTemperature": "comfort"},
                "12:00:00": {"domesticHotWaterTemperature": "reheat"},
            }},
        }}}
        original = {
            "schedules": schedules, "weekday": "monday", "from": "11:00", "to": "13:00",
        }

        for entry, owner, entity, old, new, restore in (
            (a, schedule_owner, key_a, "11:00", "13:00", original),
            (a, target_owner, numeric, 49, 54, 49),
            (b, sibling_owner, key_b, "11:00", "13:00", deepcopy(original)),
        ):
            result = await hass.services.async_call(
                DOMAIN, "report_action", {
                    "entry_id": entry.entry_id, "automation": owner,
                    "blueprint": "smart_hot_water", "kind": "hold",
                    "entity": entity, "old": old, "new": new, "restore": restore,
                }, blocking=True, return_response=True,
            )
            assert result["recorded"] and result["kind"] == "hold"

        assert set(tracker_a.state["held"]) == {key_a, numeric}
        assert set(tracker_b.state["held"]) == {key_b}
        numeric_hold = deepcopy(tracker_a.state["held"][numeric])
        sibling_holds = deepcopy(tracker_b.state["held"])
        calls = async_mock_service(hass, "daikin_onecta", "set_schedule_data")
        numeric_calls = async_mock_service(hass, "number", "set_value")

        if shared_owner:
            # Even an exact matching owner cannot replace an explicit entry
            # when two coordinators exist.
            with pytest.raises(ServiceValidationError) as ambiguous:
                await hass.services.async_call(
                    DOMAIN, "release_control", {"automation": schedule_owner},
                    blocking=True, return_response=True,
                    context=Context(user_id=hass_admin_user.id),
                )
            assert ambiguous.value.translation_key == "multiple_entries"
            assert not calls and not numeric_calls
            assert set(tracker_a.state["held"]) == {key_a, numeric}
            assert tracker_b.state["held"] == sibling_holds

        result = await hass.services.async_call(
            DOMAIN, "release_control", {
                "entry_id": a.entry_id, "automation": schedule_owner,
            }, blocking=True, return_response=True,
            context=Context(user_id=hass_admin_user.id),
        )
        await hass.async_block_till_done()

        assert result == {"released": [key_a], "failed": [], "held": [numeric]}
        [request] = calls
        assert dict(request.data) == {"entity_id": water_a, "schedules": schedules}
        assert not numeric_calls
        assert tracker_a.state["held"] == {numeric: numeric_hold}
        assert tracker_b.state["held"] == sibling_holds
        assert a.runtime_data is coord_a and b.runtime_data is coord_b
        assert (dict(a.options), dict(b.options)) == options
