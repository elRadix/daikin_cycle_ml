"""#661: the Efficiency card changes the curve with a number entity.

Daikin Onecta 6.2+ exposes the leaving water offset as a number entity
(state = the offset, attributes min / max / step). The card read only a
climate entity (attribute temperature) and called climate.set_temperature:
with the number entity it showed "—" and its buttons did nothing. Now it
reads the state and min / max / step and calls number.set_value (input_number
too); the editor offers climate, number and input_number entities.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.test_491_card_feedback import CLICK, THERMOSTAT, _raise, _with_entities, node
from tests.test_efficiency_native_card import FRONT, ORDER, _case, _text
from tests.test_efficiency_native_card import _run as eff_run
from tests.test_native_cards_responsive import _playwright

# the offset entity as Daikin Onecta 6.2 publishes it (the #629 fixture of a
# real install; the reporter's number.pac_decalage_de_l_eau_en_sortie has the
# same shape: device_class temperature_delta, min / max / step). Onecta 6.2's
# climate entity of the offset has no temperature attribute any more.
_ONECTA = json.loads((Path(__file__).parent / "fixtures" / "onecta" / "lwt_weather_dependent.json").read_text(encoding="utf-8"))
_ENTS = _ONECTA["entities"].values() if isinstance(_ONECTA["entities"], dict) else _ONECTA["entities"]
_NUM = next(e for e in _ENTS if e["domain"] == "number" and e["translation_key"] == "leaving_water_offset")
_CLI = next(e for e in _ENTS if e["domain"] == "climate" and e["translation_key"] == "leaving_water_offset")
NUMBER = {"entity_id": "number.pac_decalage_de_l_eau_en_sortie", "state": "-1.0",
          "attributes": {**_NUM["attributes"], "friendly_name": "Altherma Leaving water offset"}}
HELPER = {"entity_id": "input_number.lwt_offset", "state": "2.0",
          "attributes": {"friendly_name": "LWT offset helper", "min": -5, "max": 5, "step": 0.5}}


def _cases() -> dict:
    return {lang: _with_entities(_raise(_case(lang), 22.5), NUMBER, THERMOSTAT,
                                 climate_entity=NUMBER["entity_id"], room_entity=THERMOSTAT["entity_id"])
            for lang in ("en", "nl", "fr")} | {
        "helper": _with_entities(_raise(_case("en"), 22.5), HELPER, THERMOSTAT,
                                 climate_entity=HELPER["entity_id"], room_entity=THERMOSTAT["entity_id"]),
        "unavailable": _with_entities(_case("en"), {**NUMBER, "state": "unavailable"}, climate_entity=NUMBER["entity_id"]),
    }


def test_661_onecta_62_offset_shapes() -> None:
    assert _NUM["attributes"]["device_class"] == "temperature_delta" and {"min", "max", "step"} <= set(_NUM["attributes"])
    assert "temperature" not in _CLI["attributes"]                    # why the climate entity showed "—"


@node
def test_661_number_entity_shows_its_value_and_steps() -> None:
    out = eff_run(_cases())["cases"]
    for lang in ("en", "nl", "fr"):
        html = out[lang]["html"]["advice"]
        assert re.findall(r'data-act="set-lwt" data-v="([-\d.]+)"', html) == ["-2", "0", "1"], lang   # −1, +1, apply +2
        assert "Altherma Leaving water offset" in _text(html) and re.search(r"-1[.,]0 °", _text(html).replace("−", "-")), lang
        assert "disabled" not in html.split('class="ctlrow"')[1].split("</div>")[0], lang
    helper = out["helper"]["html"]["advice"]
    assert re.findall(r'data-act="set-lwt" data-v="([-\d.]+)"', helper)[:2] == ["1.5", "2.5"]
    un = out["unavailable"]["html"]["advice"]
    assert un.count("disabled") >= 2                                   # no value: buttons off


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_661_apply_calls_number_set_value() -> None:
    case = _cases()["en"]
    proc = subprocess.run(["node", "-e", CLICK], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({**case, "files": [str(FRONT / f) for f in ORDER]}))
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == [["number", "set_value", {"entity_id": NUMBER["entity_id"], "value": 1}]]
    case = _cases()["helper"]
    proc = subprocess.run(["node", "-e", CLICK], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({**case, "files": [str(FRONT / f) for f in ORDER]}))
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == [["input_number", "set_value", {"entity_id": HELPER["entity_id"], "value": 4}]]
