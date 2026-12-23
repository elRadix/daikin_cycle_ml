"""#1416: German for the 2.0 beta parts.

The German translation (#1416) reached main before the beta had German:
after merging main, a German Home Assistant still got Italian-only beta
texts in English (blueprint notices, advice questions, hot-water, price,
solar and curve advice) and de.json missed the beta options, services and
sensors. Every beta table now has German with the same placeholders.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from custom_components.daikin_cycle_ml import advice_ask, control, curve_advice
from custom_components.daikin_cycle_ml import blueprint_notice_text as notice
from custom_components.daikin_cycle_ml.engine import dhw_advice, dhw_best_time, dhw_boost, dhw_schedule, price_shift, solar_boost

FIELD = re.compile(r"\{(\w+)(?::[^}]*)?\}")
TRANSLATIONS = Path(__file__).resolve().parents[1] / "custom_components/daikin_cycle_ml/translations"


def _fields(value: object) -> list[str]:
    texts = value if isinstance(value, (tuple, list)) else [value]
    return sorted(f for text in texts for f in FIELD.findall(str(text)))


def _leaves(node: object, path: str = "") -> dict[str, str]:
    if isinstance(node, dict):
        out: dict[str, str] = {}
        for key, value in node.items():
            out.update(_leaves(value, f"{path}.{key}" if path else key))
        return out
    return {path: str(node)}


TABLES = {
    "advice_ask.TEXTS": advice_ask.TEXTS,
    "control.ROOM_NOTE": control.ROOM_NOTE,
    "curve_advice.TEXT": curve_advice.TEXT,
    "dhw_advice.TEXT": dhw_advice.TEXT,
    "dhw_advice.DAYS": dhw_advice.DAYS,
    "dhw_best_time.TEXTS": dhw_best_time.TEXTS,
    "dhw_best_time.MONEY": dhw_best_time.MONEY,
    "dhw_boost.TEXTS": dhw_boost.TEXTS,
    "dhw_boost.MOVE_TEXTS": dhw_boost.MOVE_TEXTS,
    "dhw_schedule.TEXTS": dhw_schedule.TEXTS,
    "price_shift.TEXTS": price_shift.TEXTS,
    "price_shift.EFFICIENCY_TEXTS": price_shift.EFFICIENCY_TEXTS,
    "solar_boost.TEXTS": solar_boost.TEXTS,
    "blueprint_notice_text._PERSISTENT_WARNINGS": notice._PERSISTENT_WARNINGS,
}


def test_every_beta_text_table_has_german_with_the_same_fields() -> None:
    for name, table in TABLES.items():
        assert "de" in table, name
        en, de = table["en"] if "en" in table else table["it"], table["de"]
        if isinstance(en, dict):
            assert set(de) == set(en), name
            for key in en:
                assert _fields(de[key]) == _fields(en[key]), (name, key)
        elif isinstance(en, str):
            assert isinstance(de, str) and _fields(de) == _fields(en), name
        else:
            assert len(de) == len(en) and _fields(de) == _fields(en), name


def test_blueprint_notice_in_german() -> None:
    assert "de" in notice._LOCALES
    title, body = notice.localized_notice({
        "automation": "automation.room", "category": "heating_resumed", "localize_blueprint": True,
        "notice_readings": {"owner": "Wohnzimmer", "outdoor": -0.5, "cause": "frost"},
    }, "de", "Heating resumed", "Original")
    assert title == "Daikin Cycle ML · Heizung fortgesetzt"
    assert "Automation: Wohnzimmer" in body and "Außen: -0,5 °C" in body and "Frostschutz" in body
    _, body = notice.localized_notice({
        "automation": "automation.trim", "category": "lwt_trim", "localize_blueprint": True,
        "notice_readings": {"offset": 1.5, "old_offset": 0, "reason": "comfort floor"},
    }, "de", "Trim", "Original")
    assert "Temperaturverschiebung: 1,5 K" in body and "Untere Komfortgrenze erreicht." in body
    # every localized tuple carries one text per locale
    for table in (notice._TITLES, notice._ROOM, notice._DETAIL, notice._REASONS, notice._PROBLEMS,
                  notice._STATES, notice._TIME, notice._NOTES):
        assert all(len(v) == len(notice._LOCALES) for v in table.values())
    assert all(len(labels) == len(notice._LOCALES) for labels, _unit in notice._FIELDS.values())


def test_german_advice_question_and_weekday() -> None:
    assert advice_ask.TEXTS["de"]["ask"] == "Daikin Cycle ML - diese Empfehlung anwenden?"
    assert dhw_advice.DAYS["de"][0] == "Montag"


def test_de_json_matches_en_json() -> None:
    en = _leaves(json.loads((TRANSLATIONS / "en.json").read_text(encoding="utf-8")))
    de = _leaves(json.loads((TRANSLATIONS / "de.json").read_text(encoding="utf-8")))
    assert set(de) == set(en)
    for key, text in en.items():
        assert _fields(de[key]) == _fields(text), key
    assert de["options.step.energy.title"] == "Energie"
    assert de["entity.sensor.savings.name"] == "Einsparung"
