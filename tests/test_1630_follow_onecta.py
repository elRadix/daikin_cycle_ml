"""#1630: a schedule changed outside DCM is seen at the next look, not after 6 hours."""
from __future__ import annotations

import copy
from typing import Any

from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml.engine import dhw_schedule as dsch
from tests.test_642_dhw_schedule import REAL, _setup

TANK = "water_heater.water_heater"
OFF, HOT = {"domesticHotWaterTemperature": "turn_off"}, {"domesticHotWaterTemperature": "comfort"}


async def test_a_run_added_in_the_app_shows_at_the_next_look(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    usage = entry.runtime_data.dhw_tank
    row = er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "tank-1", suggested_object_id="water_heater")
    assert row.entity_id == TANK
    hass.states.async_set(TANK, "heat_pump")
    now: dict[str, Any] = {"raw": copy.deepcopy({TANK: REAL[TANK]})}

    async def read(call: Any) -> Any:
        return copy.deepcopy(now["raw"])

    hass.services.async_register("daikin_onecta", "get_schedule_data", read, supports_response=SupportsResponse.ONLY)

    def friday() -> list[int]:
        return [r["time_s"] for r in entry.runtime_data.dhw_schedule["reheats"] if r["weekday"] == "friday"]

    await usage.async_judge_schedule()
    before, judged = friday(), usage.schedule_ts
    await usage._on_interval()
    assert usage.schedule_ts == judged                              # the same schedule: nothing to do

    acts = now["raw"][TANK]["schedules"]["heating"]["scheduleHeatingMode1"]["actions"]
    acts["friday"] = {**acts["friday"], "20:30:00": HOT, "23:30:00": OFF}
    await usage._on_interval()
    assert usage.schedule_ts > judged and friday() == [*before, 73800]
    judged = usage.schedule_ts
    await usage._on_interval()
    assert usage.schedule_ts == judged

    hass.states.async_set(TANK, "unavailable")                      # no answer is no change
    await usage._on_interval()
    assert usage.schedule_ts == judged and friday() == [*before, 73800]
    assert dsch.parse_onecta(usage.schedule_raw)
