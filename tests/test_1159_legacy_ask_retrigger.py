"""Public legacy Ask applies an exact approved step on its automatic run."""

import asyncio
import shutil
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from tests import test_574_blueprints as blueprint
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
from tests.test_574_control import _eid, _refresh


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_public_ask_retrigger_sees_approved_sensor_state(
    hass: HomeAssistant, tmp_path: Path, freezer: Any,
    monkeypatch: pytest.MonkeyPatch, hass_admin_user: Any,
) -> None:
    freezer.move_to("2026-12-10 09:01:15+00:00")
    entry = await _install(hass, "nc0_legacy_ask_retrigger")
    auto, dcm, offset = "automation.bp", "sensor.nc0_ask_cycle", "number.hp_leaving_water_offset"
    monkeypatch.setattr(control.rd, "gates", lambda *_args, **_kwargs: ({auto: {"allowed": True}}, False))
    started = False
    try:
        tracker = control.tracker_of(entry.runtime_data)
        assert tracker is not None
        control_sensor = _eid(hass, entry, "control")
        hass.states.async_set(offset, "0")
        freezer.tick(7200)
        attrs = blueprint._automation_attrs()
        attrs["configured_entry_id"] = entry.entry_id
        attrs["entity_map"]["sensor"]["control"] = control_sensor
        hass.states.async_set(dcm, "running", attrs)
        dest = Path(hass.config.config_dir) / "blueprints" / "automation" / "daikin_cycle_ml"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(blueprint.BP_ROOT / "automation" / "daikin_cycle_ml" / blueprint.TRIM,
                        dest / blueprint.TRIM)
        writes = async_mock_service(hass, "number", "set_value")
        started = await async_setup_component(hass, "automation", {"automation": {
            "id": "bp", "alias": "bp", "use_blueprint": {
                "path": f"daikin_cycle_ml/{blueprint.TRIM}",
                "input": {"dcm_sensor": dcm, "offset_entity": offset, "run_mode": "ask",
                          "cooldown_hours": 1, "house_settings": False, "notify_steps": False},
            },
        }})
        assert started
        await hass.async_block_till_done()
        await _refresh(hass, entry)
        await blueprint._run(hass)
        await hass.async_block_till_done()
        [advice] = tracker.state["advice"]
        assert (advice["status"], advice["action"], advice["ask"]) == ("open", "Water offset 0 → 1 K", True)
        assert not writes
        freezer.tick(1)
        await _refresh(hass, entry)
        assert [(row["id"], row["status"]) for row in hass.states.get(control_sensor).attributes["advice"]] == [
            (advice["id"], "open"),
        ]

        out = await hass.services.async_call(
            DOMAIN, "approve_advice", {"entry_id": entry.entry_id, "advice_id": advice["id"]},
            blocking=True, return_response=True, context=Context(user_id=hass_admin_user.id),
        )
        assert out == {"approved": advice["id"], "automation": auto}
        # The installed blueprint intentionally remains in its cooldown delay.
        # Let the automatic run reach its report without waiting for that timer.
        for _ in range(80):
            await asyncio.sleep(0)
            if tracker.state["advice"][0]["status"] == "followed":
                break
        assert [dict(call.data) for call in writes] == [{"entity_id": [offset], "value": 1}]
        assert tracker.state["advice"][0]["status"] == "followed"
        assert hass.states.get(offset).state == "0"  # mock request is not readback
    finally:
        try:
            if started:
                await blueprint._stop(hass)
        finally:
            assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_block_till_done()
