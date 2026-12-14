"""Regression coverage for model installation metadata and exact inventory."""
from custom_components.daikin_cycle_ml.model_metadata import (
    cylinder_litres, effective_supply_phases, model_supply_phases,
)
from custom_components.daikin_cycle_ml.engine.model_catalog import resolve_model_text


def test_outdoor_phases():
    assert model_supply_phases("EBLQ011CAW1") == 3
    assert model_supply_phases("EPRA14DAW17") == 3
    assert model_supply_phases("EPSK08ARV3") == 1
    assert model_supply_phases("ETVX12S23EA9W") is None
    assert model_supply_phases(None) is None
    assert effective_supply_phases({"supply_phases": "1"}, "EPRA14DAW17") == 1
    assert effective_supply_phases({}, "EPRA14DAW17") == 3
    assert effective_supply_phases({}, None) == 1


def test_cylinder_codes():
    assert cylinder_litres("ETVX12S23EA9W") == 230
    assert cylinder_litres("EHVH08SU26CB6W") == 260
    assert cylinder_litres("EPVX10S18A") == 180
    assert cylinder_litres("EKHWS200") == 200
    assert cylinder_litres("ETSH16P50EF") is None
    assert cylinder_litres("ETVX12S3EJ9W") is None
    assert cylinder_litres("EPSK08ARV3") is None
    assert cylinder_litres("ETVX12S23EA9W", "EKHWS200") is None
    assert cylinder_litres(None) is None


def test_indoor_only_and_outdoor_priority():
    assert resolve_model_text("EHBX08CB3V").key == "ehbx08cb3v"
    assert resolve_model_text("EHBX08CB3V + ERGA06EAV3").key == "erga06eav3"


def test_blueprint_preserves_unknown_reported_unit_code():
    """Unrecognised nameplates still reach the write-support classifier."""
    from types import SimpleNamespace
    from unittest.mock import Mock

    from custom_components.daikin_cycle_ml.blueprint_support import _unit_model

    hass = Mock()
    hass.states.async_all.return_value = [
        SimpleNamespace(entity_id="sensor.hp_unit_model", state="UNKNOWNMODEL123"),
    ]
    hass.states.get.return_value = None
    assert _unit_model(hass) == "UNKNOWNMODEL123"


def test_tank_override_invalid_and_disabled():
    from types import SimpleNamespace

    from custom_components.daikin_cycle_ml.dhw_usage import known_tank_litres

    coord = SimpleNamespace(
        entry=SimpleNamespace(data={"model_code": "ETVX12S23EA9W"}, options={}),
        options={},
        energy_setup={},
    )
    assert known_tank_litres(coord) == 230
    coord.entry.options["energy_tank"] = "invalid"
    assert known_tank_litres(coord) == 230
    coord.entry.options["energy_tank"] = "260"
    assert known_tank_litres(coord) == 260
    coord.entry.options["energy_not_used"] = ["tank"]
    assert known_tank_litres(coord) is None
