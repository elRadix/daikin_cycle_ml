"""#1173: Efficiency help treats ΔT as a chart comparison, not pump guidance."""

from __future__ import annotations

import shutil

import pytest

from tests.test_efficiency_native_card import FRONT, _case, _run, _text


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_efficiency_help_qualifies_delta_t_in_all_locales():
    cases = _run({
        lang: _case(lang, config={"target_dt": 3})
        for lang in ("en", "nl", "fr", "it")
    })["cases"]
    for lang, (reference, no_pump_adjustment) in {
        "en": ("Your target is 3 K for this chart", "does not establish a flow problem"),
        "nl": ("Je doel is 3 K voor deze grafiek", "Dat alleen wijst niet op een doorstroomprobleem"),
        "fr": ("Votre cible est 3 K pour ce graphique", "Cela ne prouve pas un problème de débit"),
        "it": ("L’obiettivo per questo grafico è 3 K", "Questo non dimostra un problema di portata"),
    }.items():
        text = _text(cases[lang]["html"]["live"])
        assert reference in text and no_pump_adjustment in text, lang
        assert ("1.8 K" if lang == "en" else "1,8 K") in text and "6 K" in text, lang
        assert "Daikin" not in text.split(reference, 1)[1].split(no_pump_adjustment, 1)[0], lang


def test_efficiency_editor_names_chart_reference_and_not_equipment_setting():
    editor = (FRONT / "daikin-efficiency-card.js").read_text(encoding="utf-8")
    assert 'target_dt: "Chart ΔT reference (K;' in editor
    assert "not a heat-pump setting)" in editor
