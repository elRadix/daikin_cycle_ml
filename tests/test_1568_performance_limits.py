"""#1568: the Performance card's limits agree with what the heat pump measured."""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import State

from custom_components.daikin_cycle_ml import curve_tracking
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator as Coord
from custom_components.daikin_cycle_ml.engine import hmax_learning as hl
from custom_components.daikin_cycle_ml.engine import model_profile as mp
from tests.test_467_performance_card import BUNDLED, MERGED_KEYS, _run, _specs
from tests.test_efficiency_native_card import _case, _set, _text

DATA = json.loads((Path(__file__).parent / "fixtures/performance_1568.json").read_text())
PEAKS = [(20.0, float(rps)) for rps, n in DATA["peaks"].items() for _ in range(n)]
W = {"unit_of_measurement": "W", "device_class": "power"}


def _learned() -> tuple[dict, dict]:
    speeds = mp.learn_rps(PEAKS)
    rows = [(1.8e9 + (d * 1440 + m) * 60, out, water, kw, rps, 0)
            for d, m, out, water, kw, _w, rps, _buh in DATA["samples"]]
    return speeds, hl.learn_hmax(rows, speeds["rps_max"], share=hl.NEAR_TOP, localtime=time.gmtime)


def _points(**kw) -> dict:
    speeds, heat = _learned()
    return {p["label"]: p for p in mp.apply_profile(BUNDLED, kw.get("profile"), "epra12eav3", speeds, heat)["points"]}


def test_the_highest_speed_is_one_that_three_runs_reached():
    assert _learned()[0]["rps_max"] == 80.0                           # was 74: the 95th percentile
    mild = [(18.0, 41.0)] * 60
    assert mp.learn_rps(mild)["rps_max"] == 41.0
    assert mp.learn_rps(mild, PEAKS)["rps_max"] == 80.0               # a mild spell does not lower it
    assert mp.learn_rps(mild + [(18.0, 140.0)] * 2)["rps_max"] == 41.0


def test_estimates_follow_the_measured_maximum():
    points = _points()
    a3 = points["A3/W35"]
    assert a3["src"]["hmax"] == "learned" and a3["hmax"] == pytest.approx(13.77, abs=0.05)
    row = [points[k]["hmax"] for k in ("A-7/W35", "A2/W35", "A3/W35", "A7/W35")]
    assert row == sorted(row)                                         # was 8.57, 9.47, 13.77, 9.97
    assert row[-1] <= a3["hmax"]                                      # never above a measurement
    assert points["A2/W35"]["src"]["hmax"] == "estimate" and points["A2/W35"]["hmax_ref"] == "A3/W35"
    # a check on samples that did not take part: the 69 rps runs around -6 degC
    frost = sorted(kw for *_x, out, _water, kw, _w, rps, buh in DATA["samples"] if out < -5 and rps < 70 and not buh)
    assert points["A-7/W35"]["hmax"] == pytest.approx(frost[len(frost) // 2], rel=0.1)


def test_a_manual_value_and_a_low_measurement_change_nothing_else():
    profile = mp.edit({}, "epra12eav3", points=[{"t_out": 2, "t_lwc": 35, "hmax": 9.0}])
    a2 = _points(profile=profile)["A2/W35"]
    assert (a2["hmax"], a2["src"]["hmax"]) == (9.0, "manual") and "hmax_ref" not in a2
    low = {"bands": [{"t_out": 3.0, "t_lwc": 35.0, "hmax": 6.0, "n": 40}]}
    assert not any("hmax_ref" in p for p in mp.apply_profile(BUNDLED, None, "epra12eav3", None, low)["points"])
    only = mp.apply_profile({"points": []}, {"model": "x", "fields": {"rps_min": 20}}, "x", None, low)
    assert [p["hmax"] for p in only["points"]] == [6.0]               # no anchor: the measurement alone


@pytest.mark.parametrize(("state", "unit", "watts"), [
    (DATA["buh_meter_idle_w"], "W", 0.0), (-0.002, "kW", 0.0), (-40, "W", None), (0, "W", 0.0), (2900, "W", 2900.0),
])
def test_an_idle_meter_just_below_zero_is_no_load(state, unit, watts):
    assert Coord._buh_meter_w_from_state(State("sensor.buh", str(state), {**W, "unit_of_measurement": unit})) == watts


@pytest.mark.parametrize(("manual", "floor"), [(1.0, 16.8), (12.0, 12.0), (None, 16.8)])
async def test_an_impossible_minimum_does_not_block_the_curve_evidence(hass, monkeypatch, manual, floor):
    seen = []
    monkeypatch.setattr(curve_tracking.ce, "low_load_gap", lambda rows, now, rps: seen.append(rps))
    coordinator = SimpleNamespace(
        control=None, _lwt_motion_state=SimpleNamespace(rows=[]), source_entity="sensor.s",
        entry=SimpleNamespace(data={"model": "epra12eav3"}), _rps_learned={"rps_min": 16.8, "rps_max": 80.0},
        _model_profile={"model": "epra12eav3", "fields": {} if manual is None else {"rps_min": manual}},
        data=SimpleNamespace(source_entity_ids=("sensor.s",), is_hybrid=False, is_bivalent=False),
        db=MagicMock(async_get_model_state=AsyncMock(return_value=None), async_set_model_state=AsyncMock()))
    await curve_tracking.async_evidence(hass, coordinator, 1.8e9)
    assert seen == [floor]


def _shown(lang: str, **live) -> dict:
    case = _case(lang)
    speeds, heat = _learned()
    merged = mp.apply_profile(_specs(case), {"model": "epra12eav3", "fields": {"rps_min": 1.0}}, "epra12eav3", speeds, heat)
    case = _set(case, "hp_specs", **{k: merged.get(k) for k in MERGED_KEYS}, rps_learned=speeds)
    case = _set(case, "thermal_power_live", "6.0", outdoor_c=7.6, lwt_c=53.5, input_power_w=1961.0, input_rps=41.0,
                input_cop=3.0, **live)
    device = next(e.get("device_id") for e in case["entities"].values() if e["translation_key"] == "hp_specs")
    for role, state, attrs in (("building_heat_loss", "315", dict(published=True, t_in_mean=22.0, gains_w=1100)),
                               ("building_peak_load", "8.8", dict(design_temp_c=-7.0))):
        entity = f"sensor.daikin_cycle_ml_{role}"
        case["entities"][entity] = dict(entity_id=entity, platform="daikin_cycle_ml", translation_key=role, device_id=device)
        case["states"][entity] = dict(entity_id=entity, state=state, attributes=attrs)
    return case


@pytest.fixture(scope="module")
def cards() -> dict:
    cases = {}
    for lang in ("en", "nl", "fr", "it", "de", "pl"):
        cases[lang] = _set(_shown(lang), "current_cycle", "dhw")
        cases[f"{lang}_heat"] = _set(_shown(lang), "current_cycle", "heating")
    cases["short"] = _set(_shown("en"), "building_peak_load", "16.0", design_temp_c=-7.0)
    cases["no_peak"] = _set(_shown("en"), "building_peak_load", "unknown")
    return _run(cases)


@pytest.mark.parametrize("lang", ["en", "nl", "fr", "it", "de", "pl"])
def test_a_hot_water_run_is_not_compared_with_the_house(cards, lang):
    card, words = cards["cases"][lang], cards["i18n"][lang]
    text = _text(card["html"])
    assert (card["lvl"], card["key"]) == ("info", "dhw") and words["v_dhw"].split("'")[0] in text
    tank = words["house_dhw"].split(". ")[-1]
    assert tank in text and tank not in _text(cards["cases"][f"{lang}_heat"]["html"])
    assert "undefined" not in text and "NaN" not in text and "{" not in text


def test_power_limit_cold_day_and_profile_texts(cards):
    card, words = cards["cases"]["en"], cards["i18n"]["en"]
    limits, text = card["limits"], _text(card["html"])
    assert limits["elMax"] == pytest.approx(limits["thMax"] / limits["copSpec"]) and limits["elMax"] > 3.0   # was 2.28
    assert limits["thRef"]["label"] == "A3/W35" and "Estimate from your own measurements (13.8 kW at A3/W35)" in text
    assert "Your runs show about 20 rps" in text
    assert card["cold"]["can"] == pytest.approx(12.33, abs=0.05) and "Cold day (-7 °C)" in text.replace("−", "-")
    assert "kW short" not in text and "about 3.7 kW short" in _text(cards["cases"]["short"]["html"])
    assert cards["cases"]["no_peak"]["cold"] is None
    assert "kW Estimate" in text and "COP Datasheet" in text          # one label per value
    assert 'placeholder="≈ 4.' in card["html"] and words["calc"] in card["html"]
