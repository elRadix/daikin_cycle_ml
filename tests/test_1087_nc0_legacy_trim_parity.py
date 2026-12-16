"""Exercise the pinned installed Trim blueprint alongside current YAML."""

from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from tests import test_574_blueprints as blueprint

# Official stable v1.40.4 / Comfort Trim 1.5.3, copied byte for byte.
# Source commit: ca8e7a43fdadf559de7b50514b714b576fc5ec9a
_ARCHIVED_ROOT = Path(__file__).parent / "fixtures" / "legacy_blueprints" / "comfort_trim_1_5_3"
_ARCHIVED_SHA256 = "dd63d443f824578d2096381af48ca7c7254594b7d268eaa9d82e1bec9581523c"
_OFFSET = "number.hp_leaving_water_offset"
_CONTROL = "sensor.dcm_control"


@blueprint.HASS
@pytest.mark.parametrize("archived", [True, False], ids=["installed-1.5.3", "current"])
@pytest.mark.parametrize("readiness", [True, False], ids=["allowed", "no-selected-decision"])
async def test_trim_legacy_action_and_current_gate(
    hass: HomeAssistant,
    tmp_path: Path,
    freezer: Any,
    monkeypatch: pytest.MonkeyPatch,
    archived: bool,
    readiness: bool,
) -> None:
    inputs: dict[str, Any] = {"offset_entity": _OFFSET, "cooldown_hours": 0.5}
    if archived:
        artifact = _ARCHIVED_ROOT / "automation" / "daikin_cycle_ml" / blueprint.TRIM
        assert sha256(artifact.read_bytes()).hexdigest() == _ARCHIVED_SHA256
        monkeypatch.setattr(blueprint, "BP_ROOT", _ARCHIVED_ROOT)
    else:
        inputs["run_mode"] = "act"

    # One manual tick, off the blueprint's real /10 schedule.
    freezer.move_to("2026-12-10 09:01:15")
    hass.states.async_set(_OFFSET, "0")
    freezer.tick(3600)
    attrs = blueprint._automation_attrs()
    attrs["entity_map"]["sensor"]["control"] = _CONTROL
    # An empty published mapping withholds eligibility for automation.bp.
    # An absent entire mapping is a different legacy compatibility branch.
    gate = {"automation.bp": {"allowed": True}} if readiness else {}
    hass.states.async_set(_CONTROL, "blueprint", {"act_gate": gate, "controllers": {}})
    calls = await blueprint._setup(hass, tmp_path, blueprint.TRIM, inputs, attrs)
    try:
        await blueprint._run(hass)
        relevant = [
            call.data for call in calls["daikin_cycle_ml.report_action"]
            if call.data.get("kind") in {"step", "advice"}
        ]
        [report] = relevant
        assert not calls["climate.set_temperature"]
        assert report["entity"] == _OFFSET
        if archived or readiness:
            [write] = calls["number.set_value"]
            assert write.data["entity_id"] == [_OFFSET]
            assert write.data["value"] == 1
            assert not isinstance(write.data["value"], str)
            assert report["kind"] == "step"
            assert (report["old"], report["new"]) == (0, 1)
        else:
            assert not calls["number.set_value"]
            assert report["kind"] == "advice"
            assert report["action"] == "Water offset 0 → 1 K"
            assert report["ask"] is False
    finally:
        await blueprint._stop(hass)
