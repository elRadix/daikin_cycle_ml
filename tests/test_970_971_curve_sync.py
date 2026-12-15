"""Exercise the installed curve script against mocked Home Assistant services."""
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from tests.test_574_blueprints import CURVE, SYNC, _automation_attrs, _ctl, _script, _setup

HELPER = "input_datetime.dcm_sync"
OFFSET = "climate.hc_lwt_deviation_heating"
BUDGET = "number.hc_bridge_write_budget"
POINTS = (-10, 15, 35, 25)


async def _prepare(hass: HomeAssistant, tmp_path: Path, inputs: dict[str, Any],
                   points: tuple[int, ...] = POINTS) -> dict[str, list[Any]]:
    for entity, value in zip(CURVE.values(), points, strict=True):
        hass.states.async_set(entity, str(value))
    hass.states.async_set(BUDGET, "80")
    hass.states.async_set(OFFSET, "heat", {"temperature": 2})
    attrs = _automation_attrs(controls=_ctl(p1p2={**CURVE, "write_budget": BUDGET, "lwt_offset": OFFSET}))
    return await _setup(hass, tmp_path, SYNC, {"last_sync_helper": HELPER, **inputs}, attrs, domain="script")


@pytest.mark.parametrize("inputs", [
    {"fs_1_01": CURVE["curve_1_00"]},  # auto/manual collision
    {"fs_1_00": CURVE["curve_1_01"], "fs_1_01": CURVE["curve_1_01"]},
])
@pytest.mark.parametrize("mode", ["act", "advise"])
async def test_duplicate_bindings_never_write(hass: HomeAssistant, tmp_path: Path,
                                              inputs: dict[str, Any], mode: str) -> None:
    calls = await _prepare(hass, tmp_path, {**inputs, "run_mode": mode}, (-8, 17, 36, 26))
    await _script(hass)
    assert not calls["number.set_value"]
    assert not calls["climate.set_temperature"]
    assert not calls["input_datetime.set_datetime"]
    reports = calls["daikin_cycle_ml.report_action"]
    assert not any(c.data["kind"] == "sync" for c in reports)
    if reports:
        assert not reports[0].data["action"]
    notice = calls["daikin_cycle_ml.notify"][0].data
    assert "four distinct" in notice["message"]
    assert "heating curve written" not in notice["title"]


@pytest.mark.parametrize("reset_offset", [False, True])
async def test_matching_curve_does_not_consume_sync_cooldown(hass: HomeAssistant, tmp_path: Path,
                                                             reset_offset: bool) -> None:
    calls = await _prepare(hass, tmp_path, {"reset_offset": reset_offset})
    await _script(hass)
    assert not calls["number.set_value"]
    assert bool(calls["climate.set_temperature"]) is reset_offset
    assert not calls["daikin_cycle_ml.report_action"]
    assert not calls["input_datetime.set_datetime"]
    notice = calls["daikin_cycle_ml.notify"][0].data
    assert "already matches" in notice["message"]
    assert "heating curve written" not in notice["title"]
    hass.states.async_set(CURVE["curve_1_02"], "37")
    await _script(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [35]
    assert [c.data["kind"] for c in calls["daikin_cycle_ml.report_action"]] == ["sync"]
    assert len(calls["input_datetime.set_datetime"]) == 1


async def test_failed_second_write_does_not_report_completion(hass: HomeAssistant, tmp_path: Path) -> None:
    calls = await _prepare(hass, tmp_path, {}, (-8, 17, 35, 25))
    attempts = []

    async def write(call: ServiceCall) -> None:
        attempts.append(call.data["value"])
        if len(attempts) == 2:
            raise HomeAssistantError("mock bridge write failed")

    hass.services.async_register("number", "set_value", write)
    await _script(hass)
    assert attempts == [-10, 15]
    assert not calls["climate.set_temperature"]
    assert not calls["daikin_cycle_ml.report_action"]
    assert not calls["input_datetime.set_datetime"]
    assert not calls["daikin_cycle_ml.notify"]
