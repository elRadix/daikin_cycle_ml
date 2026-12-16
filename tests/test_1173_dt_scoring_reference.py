"""#1173: quality-score help describes the rule, not a hydraulic limit."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.daikin_cycle_ml.engine.quality_scorer import score_breakdown

COMP = Path(__file__).resolve().parents[1] / "custom_components" / "daikin_cycle_ml"
KEY = "good_dt_threshold_k"

COPY = {
    "strings.json": ("scoring reference", "in proportion", "not a minimum"),
    "translations/en.json": ("scoring reference", "in proportion", "not a minimum"),
    "translations/nl.json": ("referentie voor de score", "evenredig", "geen minimum"),
    "translations/fr.json": ("pour la note", "proportionnellement", "pas un minimum"),
    "translations/it.json": ("per il punteggio", "in proporzione", "non è un minimo"),
}


def _quality_sections(tree: dict) -> list[dict]:
    sections = []
    for key, value in tree.items():
        if isinstance(value, dict):
            if key == "quality" and KEY in value.get("data", {}):
                sections.append(value)
            sections.extend(_quality_sections(value))
    return sections


def test_quality_forms_explain_proportional_scoring_in_each_language():
    for path, (reference, proportional, not_minimum) in COPY.items():
        sections = _quality_sections(json.loads((COMP / path).read_text(encoding="utf-8")))
        assert len(sections) == 2, path
        for section in sections:
            label = section["data"][KEY].lower()
            help_text = section["data_description"][KEY].lower()
            assert reference in label, (path, label)
            assert proportional in help_text and not_minimum in help_text, path
            assert "20" in help_text and "-20" not in help_text and "−20" not in help_text, path


def test_existing_scoring_is_proportional_and_does_not_judge_open_runs():
    assert score_breakdown({"dT_max": 4.0})["low_dt"] == 4.0
    assert score_breakdown({"dT_max": 1.91})["low_dt"] == 12.4
    assert score_breakdown({"dT_max": 5.0})["low_dt"] == 0.0
    assert score_breakdown({"dT_max": 1.91}, running=True)["low_dt"] == 0.0
    assert score_breakdown({})["low_dt"] == 0.0
