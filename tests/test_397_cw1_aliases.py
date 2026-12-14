"""Exact phase-specific model aliases and ratings for #397."""
import pytest

from custom_components.daikin_cycle_ml.const import MODEL_CHOICES, resolve_model_key
from custom_components.daikin_cycle_ml.engine import model_datasheets as md
from custom_components.daikin_cycle_ml.engine.model_profiles import MODEL_PROFILES


@pytest.mark.parametrize(
    ("size", "hc", "cop", "hc45", "cop45"),
    [(11, 11.2, 4.61, 11.0, 3.55),
     (14, 14.5, 4.30, 13.6, 3.32),
     (16, 16.0, 4.26, 15.2, 3.26)],
)
def test_cw1_exact_model(size, hc, cop, hc45, cop45):
    key = f"eblq{size}cw1"
    assert resolve_model_key(f"eblq0{size}caw1") == key
    assert resolve_model_key(f"eblq0{size}cw1") == key
    assert resolve_model_key(f"eblq0{size}cav3") == f"eblq{size}cv3"
    assert key in MODEL_CHOICES and key in MODEL_PROFILES
    row = md.load_bundled()[key]
    assert row["verified"] is True
    assert row["nom_cop"] == cop
    assert (row["lwt_min"], row["lwt_max"], row["charge_kg"]) == (25, 55, 3.4)
    assert [(p["hc"], p["cop"]) for p in row["points"]] == [(hc, cop), (hc45, cop45)]
    assert "scop_w35" not in row and "scop_w55" not in row


@pytest.mark.parametrize("size", ["08", "10"])
def test_epsk_exact_phase_alias(size):
    key = f"epsk{size}aw1"
    assert resolve_model_key(f"epsk{size}arw1") == key
    row = md.load_bundled()[key]
    assert row["charge_kg"] == 1.0
    assert "EPSK08-10AW1" in row["ref"]
    assert not row.get("verified")
