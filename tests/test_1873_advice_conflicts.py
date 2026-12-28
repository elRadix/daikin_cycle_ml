"""#1873: the cards' advice agrees with itself and with the unit's own curve.

The numbers are the reported case: water 33.5 °C at 11.7 °C outside while the
target is 27.9 °C, almost flat bands, and a weather-dependent curve in the unit.
"""
from __future__ import annotations

import shutil
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1, ATTR_FLOW_SENSOR, ATTR_INV_FREQUENCY_RPS
from tests.test_495_building_card import PROFILE, _card_case
from tests.test_495_building_card import _run as _run_building
from tests.test_495_building_day import HEAT
from tests.test_508_period_reports_coordinator import _coord
from tests.test_42_efficiency_diagnosis import _text
from tests.test_efficiency_native_card import _case, _run, _set, _settled

node = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
LANGS = ("en", "nl", "fr", "it", "de", "pl")
FLAT = {k: {"lwt": lwt, "cop": 6, "n": n, "n_paired": n} for k, lwt, n in (
    ("0-2", 31.8, 190), ("2-4", 30.6, 540), ("4-6", 29.9, 1200), ("6-8", 30.0, 1600), ("8-10", 30.3, 1800),
    ("10-12", 30.7, 960), ("14-16", 28.2, 18))}
CURVE = {"low_ambient_c": -10.0, "low_lwt_c": 34.0, "high_ambient_c": 15.0, "high_lwt_c": 27.0}


def _curve(lang: str = "en", target: float = 27.9, **curve) -> dict:
    # one settled reading only, as after a restart: the tracker does not judge yet
    case = _settled(_case(lang), minutes=5, outdoor_c=11.7, lwt_c=33.5)
    _set(case, "heating_curve_advice", huidige_setpoint=target, buckets=FLAT, curve_2pt={"current_curve": {**CURVE, **curve}})
    return case


@node
def test_efficiency_advice_agrees_with_the_target_and_the_units_curve():
    out = _run({**{lang: _curve(lang) for lang in LANGS},
                "high_target": _curve(target=33.5), "fixed": _curve(high_lwt_c=34.0),
                "unread": _curve(high_lwt_c=None)})["cases"]
    for lang in LANGS:
        r = out[lang]
        assert r["v"]["curveLive"] == ["info", "cl_above_target"], lang
        assert r["v"]["curveFit"] == ["info", "cv_flat_wd"], lang
        html = _text(r["html"]["curve"])
        assert "{" not in html and "27.9 °" in html.replace(",", "."), lang
    assert "No reason to lower the curve" in _text(out["en"]["html"]["curve"])
    assert "higher than what works best" not in _text(out["en"]["html"]["advice"] + out["en"]["html"]["curve"])
    assert "fixed setpoint" not in _text(out["en"]["html"]["curve"])
    # "keep the curve" needs no explanation of how to change it
    assert "climate_entity" not in out["en"]["html"]["advice"] and "Onecta app" not in out["en"]["html"]["advice"]
    # the setting really is too high: the warning stays
    assert out["high_target"]["v"]["curveLive"] == ["watch", "cl_above"]
    # a flat or an unknown curve in the unit: the old text
    assert out["fixed"]["v"]["curveFit"] == out["unread"]["v"]["curveFit"] == ["info", "cv_flat"]
    assert "K below the trend line" in _text(out["en"]["html"]["curve"])
    assert "K onder de trendlijn" in _text(out["nl"]["html"]["curve"])


@node
def test_battery_tab_speaks_of_the_floor_only_with_a_floor():
    cases = {f"{system}_{lang}": _card_case(lang, dict(PROFILE, heating_system=system), running=True)
             for system in ("fan_coils", "underfloor", "mixed", "unknown") for lang in ("en", "nl", "fr")}
    out = _run_building(cases)
    for lang in ("en", "nl", "fr"):
        text = out["i18n"][lang]["battery"]
        coils = _text(out["cases"][f"fan_coils_{lang}"]["battery"])
        assert text["title_house"] in coils and text["title"] not in coils and text["no_cap"] not in coils
        assert text["say_house"]["charging"].split("{b}")[1] in coils
        for system in ("underfloor", "mixed", "unknown"):
            assert text["title"] in _text(out["cases"][f"{system}_{lang}"]["battery"])
        assert text["no_cap"] in _text(out["cases"][f"unknown_{lang}"]["battery"])


def test_a_pause_with_the_pump_running_is_measured():
    c = _coord()
    c.detector = SimpleNamespace(state="idle")
    now = 1798440000.0
    c._last_energy_tick_ts = now
    pause = {**HEAT, ATTR_FLOW_SENSOR: 22.0}

    def tick(attrs):
        nonlocal now
        now += 60
        c._tick_energy(attrs, now, "unknown", None, None)
        return c._forecast_totals.get("heat_el_s", 0.0)
    assert tick({**pause, ATTR_INV_FREQUENCY_RPS: 0}) == 60.0
    assert tick(pause) == 60.0                                          # no compressor reading: not known
    assert tick({**pause, ATTR_INV_FREQUENCY_RPS: 0, ATTR_BUH_STEP1: "ON"}) == 60.0
    assert c._forecast_totals["el"] == 0.0
