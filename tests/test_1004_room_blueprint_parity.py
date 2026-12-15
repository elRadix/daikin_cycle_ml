"""Golden decisions from the real HA Advise branch; never run actuator writes."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant

from tests.test_574_blueprints import DCM, HASS, ROOM, ROOM_CTL, _automation_attrs, _run, _setup, _stop

CONTROL = "sensor.dcm_control"


@dataclass(frozen=True)
class Case:
    room: float
    state: str
    minutes: int
    expected: str


CASES = {
    "warm-at-exact-hysteresis": Case(21.3, "heat", 60, ""),
    "warm-past-hysteresis": Case(21.31, "heat", 60, "Stop"),
    "cold-at-exact-hysteresis": Case(20.7, "off", 45, ""),
    "cold-past-hysteresis": Case(20.69, "off", 45, "Start"),
}


@HASS
@pytest.mark.parametrize("case", list(CASES.values()), ids=list(CASES))
async def test_room_start_stop_golden_decision(
    hass: HomeAssistant, tmp_path: Path, freezer: Any, case: Case,
) -> None:
    # Trigger manually between /5 ticks; the age advances below are whole
    # five-minute multiples and must not add a periodic run to the mock.
    freezer.move_to("2026-01-15T12:01:15+00:00")
    entity = "climate.hp_room"
    hass.states.async_set(entity, case.state, context=Context())
    attrs = _automation_attrs(controls=ROOM_CTL, automation={"room_c": case.room, "outdoor_c": 10})
    attrs["entity_map"]["sensor"]["control"] = CONTROL
    # Observe the real decision as Advise. An existing "open" recommendation
    # forces the blueprint to emit a clearing event for no-action cases.
    hass.states.async_set(CONTROL, "manual", {
        "advice": [{"automation": "automation.bp", "action": "previous advice", "status": "open"}],
        "act_gate": {"automation.bp": {"allowed": False}},
    })
    inputs = {"dcm_sensor": DCM, "run_mode": "advise"}
    freezer.tick(case.minutes * 60)
    calls = await _setup(hass, tmp_path, ROOM, inputs, attrs)
    try:
        await _run(hass)
        advice, = calls["daikin_cycle_ml.report_action"]
        assert advice.data["blueprint"] == "room_temp_climate_start_stop"
        assert advice.data["kind"] == "advice" and not advice.data["ask"]
        assert advice.data["entity"] == entity
        assert advice.data["action"] == (f"{case.expected} the heating ({entity})" if case.expected else "")
        for service in ("climate.set_hvac_mode", "switch.turn_on", "switch.turn_off", "daikin_cycle_ml.notify"):
            assert not calls[service], service
    finally:
        await _stop(hass)
