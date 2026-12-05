"""#571 diagnostics: the Building card showed a negative heat loss.

Six days into the fit the reporter's UA came out at -43.7 W/K (r2 0.025,
not published): the sensor passed it on as ``ua_w_k_learning`` and the
card showed "learning: -44 W/K" with a falling line. A heat loss is never
below zero: no learning value then, on the sensor and on the card.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import sensor as s_mod
from tests import test_495_building_card as bc

FIX = Path(__file__).parent / "fixtures/diagnostics/erga08evh7_1_36_1_00d1db6c66_202612011834.json"
DOC = json.loads(FIX.read_text())
FIT = DOC["period_reports"]["forecast_models"]["fit"]


def _attrs(**res):
    return s_mod._attrs_heat_loss(None, SimpleNamespace(heat_loss=res))


def test_report_had_a_negative_learning_value():
    assert FIT["ua_w_k"] == -43.7 and FIT["published"] is False
    assert DOC["entities"]["sensor:building_heat_loss"]["attributes"]["ua_w_k_learning"] == -43.7


@pytest.mark.parametrize("ua, published, shown", [
    (-43.7, False, None), (0.0, False, None), (None, False, None), (88.9, False, 88.9), (120.0, True, None),
])
def test_sensor_publishes_only_a_positive_learning_value(ua, published, shown):
    assert _attrs(ua_w_k=ua, published=published)["ua_w_k_learning"] == shown


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_card_shows_no_negative_heat_loss():
    case = bc._card_case("en", {}, days=6)
    hl = next(k for k, v in case["entities"].items() if v["translation_key"] == "building_heat_loss")
    attrs = dict(case["states"][hl]["attributes"], published=False, ua_w_k_learning=-43.7)
    case["states"][hl] = dict(case["states"][hl], state="unknown", attributes=attrs)
    out = bc._run({"neg": case})
    m, txt = out["cases"]["neg"]["model"], bc._text(out["cases"]["neg"]["overview"] + out["cases"]["neg"]["heat_loss"])
    assert m["learning"] is None and m["published"] is False
    assert "-44" not in txt and "−44" not in txt
