"""Efficiency card Control log, prod-1 on 2.0.0-beta.1 (2026-12-13).

The user's log (control sensor ``log``, names from their screenshot) read
"Teruggelezen Teruggelezen bridge0_LWT Deviation_Heating · heat/1.0 ->
heat/0.0" next to every blueprint step: one row per readback, the label
twice, the integration prefix and underscores in every name, a climate's
"mode/value" pair and "kamerregel" instead of the room reason.

Now a readback within 15 min of a blueprint write folds into that row as
"confirmed by the unit"; names are shortened; climate values show the
number (same mode) or the mode (mode change); the blueprint's reason shows.
"""
from __future__ import annotations

import re
from typing import Any

from tests.test_574_control_card import LANGS, _with_control
from tests.test_efficiency_native_card import _run, _text

TRIM = "automation.daikin_cycle_ml_damped_lwt_comfort_trim"
SS = "automation.daikin_cycle_ml_room_temperature_start_stop"
NAMES = {TRIM: "Daikin Cycle ML - Damped LWT comfort trim", SS: "Daikin Cycle ML - Room temperature start / stop",
         "climate.bridge0_lwt_deviation_heating": "bridge0_LWT Deviation_Heating",
         "switch.bridge0_mode_altherma_on": "bridge0_Mode Altherma_On",
         "number.daikin_leaving_water_offset": "Altherma Leaving water offset",
         "climate.altherma_leaving_water_offset": "Altherma Leaving water"}

LOG: list[dict[str, Any]] = [
    {"ts": 1797184803.164929, "by": "readback", "entity": "climate.bridge0_lwt_deviation_heating", "old": "heat/1.0", "new": "heat/0.0"},
    {"ts": 1797184801.803368, "by": "blueprint", "automation": TRIM, "blueprint": "damped_lwt_comfort_trim", "kind": "step",
     "entity": "number.daikin_leaving_water_offset", "old": 1, "new": 0, "reason": "Room 22.1 °C, target 21.5 °C, outdoor 7.8 °C", "source": "room"},
    {"ts": 1797180602.3019063, "by": "external", "entity": "switch.bridge0_mode_altherma_on", "old": "off", "new": "on"},
    {"ts": 1797180602.3009498, "by": "readback", "entity": "climate.bridge0_lwt_deviation_heating", "old": "off/1.0", "new": "heat/1.0"},
    {"ts": 1797180600.8792114, "by": "blueprint", "automation": SS, "blueprint": "room_temp_climate_start_stop", "kind": "start",
     "entity": "climate.altherma_leaving_water_offset", "old": "off", "new": "on",
     "reason": "room 21.1 °C, setpoint 21.5 °C, outdoor 8.8 °C, turnover 8.0 °C"},
    {"ts": 1797174902.2732103, "by": "external", "entity": "switch.bridge0_mode_altherma_on", "old": "on", "new": "off"},
    {"ts": 1797174902.2726283, "by": "readback", "entity": "climate.bridge0_lwt_deviation_heating", "old": "heat/1.0", "new": "off/1.0"},
    {"ts": 1797174900.8259814, "by": "blueprint", "automation": SS, "blueprint": "room_temp_climate_start_stop", "kind": "stop",
     "entity": "climate.altherma_leaving_water_offset", "old": "heat", "new": "off",
     "reason": "room 22.3 °C, setpoint 21.5 °C, outdoor 9.2 °C, turnover 8.0 °C"},
    {"ts": 1797174602.6608925, "by": "readback", "entity": "climate.bridge0_lwt_deviation_heating", "old": "heat/2.0", "new": "heat/1.0"},
    {"ts": 1797174600.7439048, "by": "blueprint", "automation": TRIM, "blueprint": "damped_lwt_comfort_trim", "kind": "step",
     "entity": "number.daikin_leaving_water_offset", "old": 2, "new": 1, "reason": "Room 22.3 °C, target 21.5 °C, outdoor 9.2 °C", "source": "room"},
]


def _ctl(log: list[dict[str, Any]]) -> dict[str, Any]:
    return {"state": "blueprint", "last_updated": "2026-12-13T20:40:38+00:00", "last_changed": "2026-12-13T20:17:24+00:00",
            "attributes": {"blueprints": {}, "controllers": {}, "active": [], "log": log, "controlled_entities": {}}}


def _cases(log: list[dict[str, Any]]) -> dict[str, Any]:
    cases = {}
    for lang in LANGS:
        case = _with_control(lang, _ctl(log))
        for eid, name in NAMES.items():
            case["states"][eid] = {"entity_id": eid, "state": "on", "attributes": {"friendly_name": name}}
        cases[lang] = case
    return cases


def test_readbacks_fold_into_the_blueprint_row() -> None:
    out = _run(_cases(LOG))["cases"]
    for lang in LANGS:
        html = out[lang]["html"]["control"]
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html)), lang
        assert html.count('data-log="readback"') == 0, lang                 # all four confirmed a write
        assert html.count('data-log="blueprint"') == 4 and html.count('class="lok"') == 4, lang
        assert html.count('data-log="external"') == 2, lang                 # stored before the fix: still shown
        ul = html[html.index('<ul class="log ctl">'):]
        ul = ul[:ul.index("</ul>")]
        assert "Daikin Cycle ML" not in ul and "bridge0_" not in ul and "/1.0" not in ul, lang
    en = _text(out["en"]["html"]["control"])
    assert "Damped LWT comfort trim · step Altherma Leaving water offset · 1 → 0 Room 22.1 °C, target 21.5 °C, outdoor 7.8 °C ✓ confirmed by the unit" in en
    assert "Room temperature start / stop · start Altherma Leaving water · off → on" in en
    assert "Outside bridge0 Mode Altherma On off → on" in en
    nl = _text(out["nl"]["html"]["control"])
    assert "✓ bevestigd door de warmtepomp" in nl and "Teruggelezen Teruggelezen" not in nl and "kamerregel" not in nl


def test_a_readback_alone_shows_the_climate_value() -> None:
    out = _run(_cases([LOG[0]]))["cases"]
    en = _text(out["en"]["html"]["control"])
    assert "Read back bridge0 LWT Deviation Heating 1 → 0" in en            # was "heat/1.0 → heat/0.0"
    out = _run(_cases([LOG[6]]))["cases"]
    assert "Read back bridge0 LWT Deviation Heating heat → off" in _text(out["en"]["html"]["control"])
