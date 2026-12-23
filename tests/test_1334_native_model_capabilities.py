"""Model-family eligibility is conservative and never authorizes a write by itself."""
import pytest

from custom_components.daikin_cycle_ml.const import MODEL_ALIASES, MODEL_CHOICES, resolve_model_key
from custom_components.daikin_cycle_ml.engine.p1p2_writes import supports_native


@pytest.mark.parametrize("role", ("field_settings", "quiet_mode"))
def test_restricted_native_writes_across_all_catalog_models_and_aliases(role):
    hybrids = {"evlq05cv3", "evlq08cv3", "ejha04aav3"}
    codes = set(MODEL_CHOICES) | set(MODEL_ALIASES)
    assert hybrids <= codes
    assert {code for code in codes if supports_native(code, role)} == {
        code for code in codes if resolve_model_key(code) in hybrids
    }


@pytest.mark.parametrize("role", ("field_settings", "quiet_mode"))
def test_same_bridge_model_is_a_veto_not_an_upgrade(role):
    assert supports_native("EVLQ08CV3", role, unit_model="EHYHBX08AV3")
    assert not supports_native("EVLQ08CV3", role, unit_model="ETVX12S23EJ6V")
    assert not supports_native("EVLQ08CV3", role, unit_model="unverified code")
    assert not supports_native("EPRA12EAV3", role, unit_model="EVLQ08CV3")
    assert supports_native("EJHA04AAV3", role)          # README: all hybrid systems
    assert not supports_native("EVLQ99-not-a-catalogue-model", role)
    assert not supports_native(None, role, unit_model="EVLQ08CV3")


def test_unknown_capability_is_not_allowed_by_restricted_model_gate():
    assert not supports_native("EVLQ08CV3", "dhw_boost")
