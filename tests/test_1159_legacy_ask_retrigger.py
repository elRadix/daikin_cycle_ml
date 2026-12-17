"""Public legacy Ask applies an exact approved step on its automatic run."""

import asyncio
import shutil
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from tests import test_574_blueprints as blueprint
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
from tests.test_574_control import _eid, _refresh


@pytest.mark.parametrize("scenario", ["eligible", "expired", "changed", "gate", "ownership", "disabled", "rebound"])
@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_public_ask_retrigger_sees_approved_sensor_state(
    hass: HomeAssistant, tmp_path: Path, freezer: Any,
    monkeypatch: pytest.MonkeyPatch, hass_admin_user: Any, scenario: str,
) -> None:
    freezer.move_to("2026-12-10 09:01:15+00:00")
    entry = await _install(hass, "nc0_legacy_ask_retrigger")
    auto, dcm, offset = "automation.bp", "sensor.nc0_ask_cycle", "number.hp_leaving_water_offset"
    sibling = await _install(hass, "nc0_unrelated")
    gate = {"allowed": True}
    monkeypatch.setattr(control.rd, "gates", lambda *_args, **_kwargs: ({auto: dict(gate)}, False))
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

        async def apply(selected=entry):
            return await hass.services.async_call(
                DOMAIN, "approve_advice", {"entry_id": selected.entry_id, "advice_id": advice["id"]},
                blocking=True, return_response=True, context=Context(user_id=hass_admin_user.id),
            )

        other = control.tracker_of(sibling.runtime_data)
        assert other is not None
        with pytest.raises(ServiceValidationError):
            await apply(sibling)
        assert not other.state.get("advice") and advice["status"] == "open" and not writes
        if scenario == "expired":
            freezer.tick(advice["expires_ts"] - freezer().timestamp() + 1)
        elif scenario == "changed":
            hass.states.async_set(offset, "1")
        elif scenario == "gate":
            gate["allowed"] = False
        elif scenario == "ownership":
            hass.states.async_set(dcm, "running", {**attrs, "automation": {**attrs["automation"], "blocked": [auto]}})
        elif scenario == "rebound":
            hass.states.async_set(dcm, "running", {**attrs, "configured_entry_id": sibling.entry_id})
        elif scenario == "disabled":
            await blueprint._stop(hass)
            # Even an already queued trigger must recheck after the automation was turned off.
            await tracker._trigger_approved({**advice, "status": "approved"})

        if scenario in ("expired", "disabled", "rebound"):
            with pytest.raises(ServiceValidationError):
                await apply()
        else:
            assert await apply() == {"approved": advice["id"], "automation": auto}
        # A duplicate tap cannot schedule another run, even before the first reports.
        with pytest.raises(ServiceValidationError):
            await apply()
        for _ in range(80):
            await asyncio.sleep(0)
        assert not other.state.get("advice")
        assert hass.states.get(auto).state == ("off" if scenario == "disabled" else "on")
        if scenario != "eligible":
            assert not writes
            return
        assert [dict(call.data) for call in writes] == [{"entity_id": [offset], "value": 1}]
        assert tracker.state["advice"][0]["status"] == "followed"
        assert hass.states.get(offset).state == "0"  # mock request is not readback
        await blueprint._stop(hass)  # cancel the blueprint cooldown before reloading
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        restored = control.tracker_of(entry.runtime_data)
        assert restored is not None and restored is not tracker
        assert [(r["id"], r["status"]) for r in restored.state["advice"]] == [(advice["id"], "followed")]
        with pytest.raises(ServiceValidationError):
            await apply()
        assert len(writes) == 1 and not other.state.get("advice")
    finally:
        try:
            if started:
                await blueprint._stop(hass)
        finally:
            assert await hass.config_entries.async_unload(sibling.entry_id)
            assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_block_till_done()
