"""An installed Room Start/Stop copy preserves a person's heating stop."""

from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant

from tests import test_574_blueprints as blueprint

# Stable v1.41.0, commit d36e775af4872642d2f15f48c7821a125931a038.
_ARCHIVED = Path(__file__).parent / "fixtures" / "legacy_blueprints" / "room_start_stop_1_2_2"
_SHA = "11dcffdce5780b9a4359f7ed3f4472df1b74bf797f2eef54b7f89e7aadbd0779"
_TARGET = "climate.hp_room"
_CONTROL = "sensor.dcm_control"
_AUTOMATION = "automation.bp"


@blueprint.HASS
@pytest.mark.parametrize("archived", [True, False], ids=["installed-1.2.2", "current"])
@pytest.mark.parametrize("manual_stop", [False, True], ids=["normal-start", "manual-stop-preserved"])
async def test_room_start_stop_preserves_manual_off(
    hass: HomeAssistant,
    tmp_path: Path,
    freezer: Any,
    monkeypatch: pytest.MonkeyPatch,
    hass_admin_user: Any,
    archived: bool,
    manual_stop: bool,
) -> None:
    inputs: dict[str, Any] = {"notify_changes": False}
    if archived:
        artifact = _ARCHIVED / "automation" / "daikin_cycle_ml" / blueprint.ROOM
        assert sha256(artifact.read_bytes()).hexdigest() == _SHA
        monkeypatch.setattr(blueprint, "BP_ROOT", _ARCHIVED)
    else:
        inputs["run_mode"] = "act"

    # Age the off state before registering the real /5 trigger. Manually run
    # once off that schedule, above frost and below the room threshold.
    freezer.move_to("2026-12-10 09:01:15+00:00")
    context = Context(user_id=hass_admin_user.id) if manual_stop else Context()
    hass.states.async_set(_TARGET, "off", context=context)
    freezer.tick(7200)
    attrs = blueprint._automation_attrs(
        controls=blueprint.ROOM_CTL,
        automation={"room_c": 19.0, "outdoor_c": 10.0, "turnover_c": 7.0},
    )
    attrs["entity_map"]["sensor"]["control"] = _CONTROL
    hass.states.async_set(_CONTROL, "ok", {
        "controllers": {}, "act_gate": {_AUTOMATION: {"allowed": True}},
    })
    calls = await blueprint._setup(hass, tmp_path, blueprint.ROOM, inputs, attrs)
    try:
        assert not calls["climate.set_hvac_mode"]
        await blueprint._run(hass)
        reports = [
            c.data for c in calls["daikin_cycle_ml.report_action"]
            if c.data.get("kind") in {"start", "user_off"}
        ]
        [report] = reports
        assert report["automation"] == _AUTOMATION
        assert report["entity"] == _TARGET
        assert not calls["switch.turn_on"]
        if manual_stop:
            assert report["kind"] == "user_off"
            assert not calls["climate.set_hvac_mode"]
        else:
            assert report["kind"] == "start"
            [write] = calls["climate.set_hvac_mode"]
            assert dict(write.data) == {"entity_id": [_TARGET], "hvac_mode": "heat"}
        assert hass.states.get(_AUTOMATION).state == "on"
    finally:
        await blueprint._stop(hass)
