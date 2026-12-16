"""Archived retained-cap refresh is not the current release behavior."""

from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from tests import test_574_blueprints as blueprint

_ARCHIVED = Path(__file__).parent / "fixtures" / "legacy_blueprints" / "mild_weather_1_4_1"
_SHA = "f288c8930c13909ecfb5a22404ac1b230433e1311672da9d8a46654392f37b3c"
_CAP = "number.nc0_retained_cap"
_CONTROL = "sensor.dcm_control"
_OWNER = "automation.bp"


@blueprint.HASS
@pytest.mark.parametrize("archived", [True, False], ids=["installed-1.4.1", "current"])
@pytest.mark.parametrize("scenario", ["warm-owned", "working-memory-off", "cool-owned"])
async def test_retained_cap_refresh_is_historical_but_owned_restore_remains(
    hass: HomeAssistant,
    tmp_path: Path,
    freezer: Any,
    monkeypatch: pytest.MonkeyPatch,
    archived: bool,
    scenario: str,
) -> None:
    inputs: dict[str, Any] = {
        "method": "power_limit",
        "control_entity": _CAP,
        "power_cutoff": 3,
        "power_normal": 10,
        "esp_working_memory": scenario != "working-memory-off",
        "notify_changes": False,
    }
    if archived:
        artifact = _ARCHIVED / "automation" / "daikin_cycle_ml" / blueprint.GUARD
        assert sha256(artifact.read_bytes()).hexdigest() == _SHA
        monkeypatch.setattr(blueprint, "BP_ROOT", _ARCHIVED)
    else:
        inputs["run_mode"] = "act"

    # Age the owned state before loading either YAML and stay off its /5 tick.
    freezer.move_to("2026-12-10 09:01:15+00:00")
    hass.states.async_set(_CAP, "3", {"unit_of_measurement": "kW"})
    changed = hass.states.get(_CAP).last_changed.timestamp()
    freezer.tick(7200)
    attrs = blueprint._automation_attrs(
        controls=blueprint._ctl(espaltherma_v2={"power_limit": _CAP}),
        automation={
            "room_c": 18.0 if scenario == "cool-owned" else 22.0,
            "outdoor_c": 12.0,
            "turnover_c": 7.0,
        },
    )
    attrs["entity_map"]["sensor"]["control"] = _CONTROL
    hass.states.async_set(_CONTROL, "ok", {
        "controllers": {_OWNER: {
            "hold": {"entity": _CAP, "changed_ts": changed},
            "last": {},
        }},
        "act_gate": {_OWNER: {"allowed": True}},
        "espaltherma_power_limit": {
            "entity": _CAP, "unit": "kW", "min": 1, "max": 20,
            "blocked": False, "valid_until": changed + 7260,
        },
    })

    calls = await blueprint._setup(hass, tmp_path, blueprint.GUARD, inputs, attrs)
    try:
        assert not calls["number.set_value"]
        await blueprint._run(hass)
        expected = (
            [10] if scenario == "cool-owned"
            else [3] if archived and scenario == "warm-owned"
            else []
        )
        writes = calls["number.set_value"]
        assert [call.data["value"] for call in writes] == expected
        assert all(call.data["entity_id"] == [_CAP] for call in writes)
        if scenario == "cool-owned":
            assert [
                call.data["kind"] for call in calls["daikin_cycle_ml.report_action"]
            ] == ["release"]
        assert hass.states.get(_OWNER).state == "on"
    finally:
        await blueprint._stop(hass)
