"""Actual HA trace evidence remains separate from readiness and actions."""
import json
from pathlib import Path

import pytest

from homeassistant.components.trace.util import async_get_trace, async_list_traces
from homeassistant.core import HomeAssistant
from tests.test_574_blueprints import HASS, ROOM, ROOM_CTL, _automation_attrs, _run, _setup, _stop
from tests.test_643_preheat_bp import BP, OFFSET, _attrs, _ctrl, _shift


@pytest.mark.parametrize("mode", ["advise", "ask", "act"])
@pytest.mark.parametrize("scenario", ["start_stop", "preheat"])
# Manually triggered cases must not also hit the live periodic trigger.
@pytest.mark.freeze_time("2026-12-15 01:23:15+00:00")
@HASS
async def test_native_trace_never_reports_shadow_as_advice(
    hass: HomeAssistant, tmp_path: Path, mode: str, scenario: str, freezer,
) -> None:
    await _ctrl(hass)
    if scenario == "preheat":
        hass.states.async_set(OFFSET, "0", {"min": -10, "max": 10})
        calls = await _setup(hass, tmp_path, BP, {"run_mode": mode},
                             _attrs({"onecta": {"lwt_offset": OFFSET}}, _shift()))
        reason = "no_verified_preheat_dispatch_and_comfort_window"
        call = "number.set_value"
    else:
        hass.states.async_set("climate.hp_room", "heat")
        freezer.tick(601)  # Satisfy the supported ten-minute minimum before enabling periodic triggers.
        attrs = _automation_attrs(controls=ROOM_CTL, automation={"outdoor_c": 18.0, "room_c": 25.0})
        calls = await _setup(hass, tmp_path, ROOM, {
            "run_mode": mode, "min_on_minutes": 10,
        }, attrs)
        reason = "no_verified_restart_dispatch"
        call = "climate.set_hvac_mode"
    await _run(hass)
    old = await async_list_traces(hass, "automation", "automation.bp")
    assert old
    trace = json.dumps(await async_get_trace(hass, "automation.bp", old[-1]["run_id"]), default=str)
    assert '"heat_delay_shadow"' in trace and '"status": "withheld"' in trace and reason in trace
    report_kinds = [c.data["kind"] for c in calls["daikin_cycle_ml.report_action"]]
    assert report_kinds == (["hold" if scenario == "preheat" else "stop"] if mode == "act" else ["advice"])
    assert bool(calls[call]) == (mode == "act")
    await _stop(hass)
