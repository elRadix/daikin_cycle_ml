"""#1634: an administrator's action needs an administrator, also in a notification or a service.

Home Assistant itself (automations, blueprints) has no user and keeps working.
"""
from __future__ import annotations

from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockUser, async_mock_service

from custom_components.daikin_cycle_ml import advice_ask as aa
from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
from tests.test_645_ask import TRIM_ADVICE, _entry


def _member(hass: HomeAssistant, entities: Any = True, **kw: Any) -> Context:
    """A person of the household without administrator rights."""
    user = MockUser(**kw).add_to_hass(hass)
    user.mock_policy({"entities": entities})
    return Context(user_id=user.id)


async def _ask(hass: HomeAssistant) -> str:
    res = await hass.services.async_call(DOMAIN, "report_action", {**TRIM_ADVICE, "ask": True},
                                         blocking=True, return_response=True)
    await hass.async_block_till_done()
    return str(res["advice_id"])


@pytest.mark.parametrize("action", [aa.APPLY, aa.DISMISS])
async def test_a_tap_counts_only_for_an_administrator(hass: HomeAssistant, hass_admin_user: Any, action: str) -> None:
    sent = async_mock_service(hass, "notify", "mobile_app_phone")
    trig = async_mock_service(hass, "automation", "trigger")
    entry = await _entry(hass, notify_service="notify.mobile_app_phone", language_override="nl")
    tracker = control.tracker_of(entry.runtime_data)
    rid = await _ask(hass)
    gone = Context(user_id="removed-user")
    for context in (_member(hass), _member(hass, is_active=False), gone):
        sent.clear()
        hass.bus.async_fire(aa.EVENT_ACTION, {"action": f"{action}|{rid}"}, context=context)
        await hass.async_block_till_done()
        assert tracker.state["advice"][-1]["status"] == "open" and not trig
        assert aa.texts(entry.runtime_data)["admin"] in sent[0].data["message"]      # the person is told why
        assert "actions" not in (sent[0].data.get("data") or {})
    sent.clear()
    hass.bus.async_fire(aa.EVENT_ACTION, {"action": f"{action}|other:1"}, context=_member(hass))
    await hass.async_block_till_done()
    assert not sent                                                                  # another entry's advice
    hass.bus.async_fire(aa.EVENT_ACTION, {"action": f"{action}|{rid}"}, context=Context(user_id=hass_admin_user.id))
    await hass.async_block_till_done()
    assert tracker.state["advice"][-1]["status"] == ("approved" if action == aa.APPLY else "dismissed")
    assert len(trig) == (action == aa.APPLY)


CALLS: dict[str, dict[str, Any]] = {
    "reset_counters": {}, "label_cycle": {"cycle_id": 1, "label": "x"}, "recompute_baseline": {},
    "import_datasheet": {"payload": {}}, "recompute_kmeans": {}, "set_model_profile": {"reset": True},
    "set_unit_curve": {"remove": True}, "remove_user_datasheet": {"model_key": "x"},
    "set_home_profile": {"floor_area_m2": 100}, "recompute_building": {}, "rebuild_reports": {},
    "reset_savings_baseline": {}, "set_blueprint_active": {"automation": "automation.trim", "active": False},
    "send_test_notification": {"message": "Test"}, "notify": {"message": "Test"},
}


async def test_services_that_change_the_setup_need_an_administrator(hass: HomeAssistant) -> None:
    entry = await _entry(hass)
    before, member = dict(entry.options), _member(hass)
    for name, data in CALLS.items():
        response = hass.services.supports_response(DOMAIN, name).value == "only"
        with pytest.raises(Unauthorized):
            await hass.services.async_call(DOMAIN, name, {**data, "entry_id": entry.entry_id}, blocking=True,
                                           return_response=response, context=member)
    assert dict(entry.options) == before
    # reading stays open to everyone; Home Assistant itself and an administrator may change
    await hass.services.async_call(DOMAIN, "get_report", {}, blocking=True, return_response=True, context=member)
    await hass.services.async_call(DOMAIN, "reset_counters", {"entry_id": entry.entry_id}, blocking=True)


async def test_notification_services_preserve_admin_and_automation(hass: HomeAssistant, hass_admin_user: Any) -> None:
    entry = await _entry(hass, notify_service="notify.test_sink", persistent_enabled=False)
    sink = async_mock_service(hass, "notify", "test_sink")
    for context in (Context(user_id=hass_admin_user.id), Context()):
        for service in ("notify", "send_test_notification"):
            await hass.services.async_call(
                DOMAIN, service, {"entry_id": entry.entry_id, "message": "Synthetic test"},
                blocking=True, context=context,
            )
            await hass.async_block_till_done()
    assert len(sink) == 4


async def test_an_administrator_changes_the_setup(hass: HomeAssistant, hass_admin_user: Any) -> None:
    entry = await _entry(hass)
    await hass.services.async_call(DOMAIN, "set_home_profile", {"floor_area_m2": 100}, blocking=True,
                                   context=Context(user_id=hass_admin_user.id))
    assert entry.options["floor_area_m2"] == 100


async def test_a_person_reports_only_what_they_may_control(hass: HomeAssistant) -> None:
    entry = await _entry(hass)
    tracker = control.tracker_of(entry.runtime_data)
    step = {"automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "kind": "hold",
            "entity": "number.offset", "old": 0, "new": 1, "restore": 5}

    async def report(context: Context | None, **over: Any) -> None:
        await hass.services.async_call(DOMAIN, "report_action", {**step, **over}, blocking=True, context=context)

    only_trim = {"entity_ids": {"automation.trim": True}}
    for context in (_member(hass, only_trim), _member(hass, {"all": {"read": True}}),
                    _member(hass, is_active=False), Context(user_id="removed-user")):
        with pytest.raises(Unauthorized):
            await report(context)
    schedule = {"entity": "water_heater.tank#schedule", "old": "a", "new": "b", "restore": None}
    with pytest.raises(Unauthorized):
        await report(_member(hass, only_trim), **schedule)
    assert not tracker.state.get("held")
    tank = {"entity_ids": {"automation.trim": True, "water_heater.tank": True}}
    await report(_member(hass, tank), **schedule)            # the schedule belongs to the tank
    await report(_member(hass))                              # a script that a person starts keeps working
    await report(None)
    assert "number.offset" in tracker.state["held"]
