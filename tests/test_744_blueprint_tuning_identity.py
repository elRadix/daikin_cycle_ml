"""#744: repaired tuning must never transfer between blueprint types."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.engine import blueprint_tuning as bt
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup

TRIM = "damped_lwt_comfort_trim"
ROOM = "room_temp_climate_start_stop"
AUTO = "automation.heating_control"
OTHER = "automation.independent"
NOW = 2_000_000_000.0


def _instance(blueprint: str, house: bool = True) -> dict[str, Any]:
    return {"blueprint": blueprint, "inputs": {"house_settings": house}}


def _row(blueprint: str | None, level: int, ts: float) -> dict[str, Any]:
    return {"level": level, "ts": ts, **({"blueprint": blueprint} if blueprint is not None else {})}


@pytest.mark.parametrize("old", [TRIM, None])
def test_replacement_or_legacy_row_gets_its_own_first_step(old: str | None) -> None:
    base = ct.suggestions({})
    # Replay persisting/loading the old row and another current installation.
    state = ct.normalize({"tuning": {AUTO: _row(old, 4, NOW - 60), OTHER: _row(ROOM, 2, NOW - 60)}})
    instances = {AUTO: _instance(ROOM), OTHER: _instance(ROOM, house=False)}
    rows = bt.per_automation(base, state["tuning"], instances, {})
    assert rows[AUTO]["level"] == 0
    assert (rows[AUTO]["values"]["min_on_min"], rows[AUTO]["values"]["min_off_min"]) == (60, 45)
    assert rows[OTHER]["level"] == 2 and rows[OTHER]["house"] is False
    assert bt.tune(state, NOW, {AUTO: ROOM})
    assert state["tuning"][AUTO] == _row(ROOM, 1, NOW)
    assert state["tuning"][OTHER] == _row(ROOM, 2, NOW - 60)
    assert bt.per_automation(base, state["tuning"], instances, {})[AUTO]["values"]["min_on_min"] == 75
    assert not bt.tune(state, NOW + 60, {AUTO: ROOM})


def test_same_blueprint_keeps_its_tuning_through_option_edits_and_a_quiet_period() -> None:
    base = ct.suggestions({})
    state = ct.normalize({"tuning": {AUTO: _row(ROOM, 2, NOW), OTHER: _row(ROOM, 1, NOW + 1)}})
    versions = {AUTO: "1.2.2"}
    instances = {AUTO: _instance(ROOM, house=False), OTHER: _instance(ROOM)}
    assert bt.per_automation(base, state["tuning"], instances, versions)[AUTO]["level"] == 2
    assert not bt.tune(state, NOW + bt.RELAX_S - 1, {})
    assert bt.tune(state, NOW + bt.RELAX_S, {})
    assert state["tuning"][AUTO] == _row(ROOM, 1, NOW + bt.RELAX_S)
    assert state["tuning"][OTHER] == _row(ROOM, 1, NOW + 1)


async def test_hunting_alert_does_not_describe_the_replaced_blueprints_tuning(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    hass.data["automation"] = SimpleNamespace(entities=[
        SimpleNamespace(entity_id=AUTO, referenced_blueprint=f"elRadix/{ROOM}.yaml", raw_config=None),
    ])
    hass.states.async_set(AUTO, "on")
    tracker.state["tuning"] = {AUTO: _row(TRIM, 4, NOW - 60)}
    monkeypatch.setattr(control.time, "time", lambda: NOW)
    for i in range(8):
        mode = "stop" if i % 2 == 0 else "start"
        tracker.report({"automation": AUTO, "blueprint": ROOM, "version": "1.2.2", "kind": mode,
                        "entity": "climate.room", "new": "off" if mode == "stop" else "heat"})
    states, context = tracker.alerts()
    assert states["blueprint_hunting"] and "tuned_values" not in context["blueprint_hunting"]
    tracker.tune()
    assert tracker.state["tuning"][AUTO] == _row(ROOM, 1, NOW)
    assert tracker.alerts()[1]["blueprint_hunting"]["tuned_values"]["min_off_min"] == 60
