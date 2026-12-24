"""#1608: a restart may not lose the hot-water run from the day plan, nor report it as cancelled."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import plan_input_watch as piw
from tests.test_1433_native_notification_center import NOW, _runtime
from tests.test_642_dhw_schedule import REAL, _setup, _with_onecta
from tests.test_652_plan_builder import _with_history


async def test_the_plan_of_a_restart_cancels_nothing(hass, monkeypatch):
    """The times of a real restart: plan without the run at 10:35, message at 10:40, the run back at 10:49."""
    center, _ = _runtime(hass, monkeypatch)
    run = [{"kind": "dhw_reheat", "start": NOW + 8400, "end": NOW + 12000}]
    center.observe({}, {"ts": NOW, "actions": run}, NOW)
    for later in (0, 304, 840):
        center.observe({}, {"ts": NOW + 100, "actions": []}, NOW + 100 + later)
    center.observe({}, {"ts": NOW + 946, "actions": run}, NOW + 950)
    assert [row["status"] for row in center.view()] == ["proposed"]


async def test_the_plan_is_made_again_once_the_schedule_is_known(hass, monkeypatch):
    coordinator = SimpleNamespace(db=(await _with_history(hass)).db)
    monkeypatch.setattr(pb, "async_refresh", AsyncMock())
    asked = Mock()
    monkeypatch.setattr(piw.Debouncer, "async_schedule_call", asked)
    stop = await pb.async_setup_plan(hass, coordinator)
    hint = coordinator.plan_hint
    hint()
    asked.assert_called_once()
    stop()
    assert coordinator.plan_hint is None
    hint()                                      # a late one does nothing after an unload
    asked.assert_called_once()


async def test_a_schedule_read_after_the_plan_asks_for_a_new_plan(hass):
    """The real Onecta answer (#642), read after the start as on a real install."""
    c = (await _setup(hass)).runtime_data
    c.plan_hint = Mock()
    await c.dhw_tank.async_judge_schedule()
    c.plan_hint.reset_mock()
    await _with_onecta(hass, {"water_heater.altherma": REAL["water_heater.water_heater"]})
    er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "tank-1", suggested_object_id="altherma")
    hass.states.async_set("water_heater.altherma", "auto")
    for _ in range(2):                          # the same schedule again changes nothing
        await c.dhw_tank.async_judge_schedule()
        c.plan_hint.assert_called_once()
    c.plan_hint = None                          # before the planner is ready
    c.dhw_schedule = None
    await c.dhw_tank.async_judge_schedule()
    assert len(c.dhw_schedule["reheats"]) == 6
