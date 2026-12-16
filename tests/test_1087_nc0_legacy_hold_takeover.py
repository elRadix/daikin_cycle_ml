"""Exact-ID legacy manual takeover must not restore or mutate a sibling hold."""

from copy import deepcopy

import pytest
from homeassistant.core import Context, HomeAssistant
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401


@pytest.mark.usefixtures("real_reload")
async def test_same_value_manual_call_retires_only_selected_legacy_hold(
    hass: HomeAssistant, hass_admin_user,
) -> None:
    a = await _install(hass, "nc0_hold_a")
    b = await _install(hass, "nc0_hold_b")
    tracker_a = control.tracker_of(a.runtime_data)
    tracker_b = control.tracker_of(b.runtime_data)
    assert tracker_a is not None and tracker_b is not None
    target_a = "number.nc0_hold_a_offset"
    target_b = "number.nc0_hold_b_offset"

    for entry, target, automation in (
        (a, target_a, "automation.nc0_trim_a"),
        (b, target_b, "automation.nc0_trim_b"),
    ):
        hass.states.async_set(target, "2")
        result = await hass.services.async_call(
            DOMAIN, "report_action",
            {
                "entry_id": entry.entry_id,
                "automation": automation,
                "blueprint": "damped_lwt_comfort_trim",
                "kind": "step",
                "entity": target,
                "old": 0,
                "new": 2,
            },
            blocking=True, return_response=True,
        )
        assert result["recorded"] and result["kind"] == "step"

    assert set(tracker_a.state["held"]) == {target_a}
    assert set(tracker_b.state["held"]) == {target_b}
    hold_b = deepcopy(tracker_b.state["held"])
    changes_b = deepcopy(tracker_b.state["changes"])
    calls = async_mock_service(hass, "number", "set_value")
    manual = Context(user_id=hass_admin_user.id)

    await hass.services.async_call(
        "number", "set_value", {"entity_id": target_a, "value": 2},
        blocking=True, context=manual,
    )
    await hass.async_block_till_done()

    # The mock deliberately does not emit a state change. The authenticated
    # service event alone must retire the held value on the exact target.
    assert hass.states.get(target_a).state == "2"
    assert tracker_a.state["held"] == {}
    change = tracker_a.state["changes"][-1]
    assert (change["entity"], change["by"], change["context_id"]) == (
        target_a, "user", manual.id,
    )
    assert tracker_b.state["held"] == hold_b
    assert tracker_b.state["changes"] == changes_b

    result = await hass.services.async_call(
        DOMAIN, "release_control", {"entry_id": a.entry_id},
        blocking=True, return_response=True, context=manual,
    )
    assert result == {"released": [], "failed": [], "held": []}
    assert tracker_b.state["held"] == hold_b
    assert [dict(call.data) for call in calls] == [
        {"entity_id": target_a, "value": 2},
    ]

    assert await hass.config_entries.async_unload(a.entry_id)
    assert await hass.config_entries.async_unload(b.entry_id)
    await hass.async_block_till_done()
