"""#631: source-backed turnover advice does not become an actuator threshold."""
from copy import deepcopy
import shutil
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.diagnostics import _reports_summary
from custom_components.daikin_cycle_ml.engine import control_tracker, heat_loss, season
from custom_components.daikin_cycle_ml.engine.model_catalog import resolve_setup_text
from custom_components.daikin_cycle_ml.sensor import _attrs_heat_loss
from tests.test_495_building_card import _card_case, _run, _text
from tests.test_508_period_reports_coordinator import _coord

FIT = {
    "published": True, "ua_w_k": 150.0, "t_in_mean": 21.0, "gains_w": 300.0,
    "t_out_range": [-2.0, 10.0],
}


@pytest.mark.parametrize("model", ["ERLQ004CAV3", "erlq006cav3", " erlq008cav3 "])
def test_exact_daikin_ratings(model):
    assert heat_loss.turnover_advice(FIT, model) == {
        "source": "datasheet", "temperature_c": 7.0,
        "capacity_kw": 1.8, "rating_outdoor_c": 7, "rating_lwt_c": 35,
    }


@pytest.mark.parametrize("model,fit", [
    ("ERLQ006CV3", FIT), ("ERLQ008CAV3x", FIT), ("EPRA12EAV3", FIT), (None, FIT),
    ("ERLQ006CAV3", {**FIT, "published": False}),
    ("ERLQ006CAV3", {**FIT, "scatter": True}),
    ("ERLQ006CAV3", {**FIT, "t_out_range": [-2.0, 4.0]}),
    ("ERLQ006CAV3", {**FIT, "t_out_range": []}),
    ("ERLQ006CAV3", {**FIT, "t_out_range": [-2.0, None]}),
    ("ERLQ006CAV3", {**FIT, "ua_w_k": 0.0}),
    ("ERLQ006CAV3", {**FIT, "ua_w_k": float("inf")}),
])
def test_absent_or_unsupported_cannot_use_an_estimate(model, fit):
    assert heat_loss.turnover_advice(fit, model) == {"source": "fallback", "temperature_c": None}


@pytest.mark.asyncio
async def test_measured_wins_and_threshold_is_not_replaced():
    c = _coord()
    c.entry = SimpleNamespace(data={"model": "ERLQ006CAV3"})
    c._heat_loss = {**FIT, "turnover_c": None}
    attrs = _attrs_heat_loss(None, c)
    assert attrs["turnover_c"] is None
    assert control_tracker.suggestions({}, attrs["turnover_c"])["turnover_c"] == 6.0
    assert season.heating_limit(attrs["turnover_c"]) == (16.0, "default")
    assert attrs["turnover_advice"]["source"] == "datasheet"
    assert (await _reports_summary(c))["turnover_advice"] == attrs["turnover_advice"]
    measured = heat_loss.turnover(FIT, heat_loss.pmin_fit([(1.0, 2.0)] * 20))
    c._heat_loss["turnover_c"] = measured
    assert _attrs_heat_loss(None, c)["turnover_advice"] == {
        "source": "measured", "temperature_c": 5.7,
    }
    assert c.heat_loss["turnover_c"] == 5.7
    del c.entry
    assert c.heat_loss["turnover_advice"]["source"] == "measured"


@pytest.mark.asyncio
async def test_reports_without_a_coordinator_fit():
    assert "turnover_advice" not in await _reports_summary(SimpleNamespace())


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_card_labels_estimate_and_only_until_measured():
    cases = {}
    for lang in ("en", "nl", "fr", "it"):
        case = _card_case("en" if lang == "it" else lang, {"language": lang})
        case["config"] = {"language": lang}
        cases[lang] = case
        for eid, row in case["states"].items():
            key = case["entities"][eid]["translation_key"]
            if key == "building_heat_loss":
                row["attributes"]["turnover_advice"] = heat_loss.turnover_advice(FIT, "erlq006cav3")
            if key == "building_heat_balance":
                row["attributes"]["turnover_c"] = None
    cases["no_balance"] = deepcopy(cases["en"])
    cases["measured"] = deepcopy(cases["en"])
    cases["unpublished"] = deepcopy(cases["en"])
    for name in ("no_balance", "measured", "unpublished"):
        case = cases[name]
        for eid, row in case["states"].items():
            key = case["entities"][eid]["translation_key"]
            if key == "building_heat_balance" and name == "no_balance":
                row["state"] = "unknown"
            if key == "building_heat_balance" and name == "measured":
                row["attributes"]["turnover_c"] = 5.7
            if key == "building_heat_loss" and name == "unpublished":
                row["attributes"]["published"] = False
    out = _run(cases)
    for lang in ("en", "nl", "fr", "it"):
        label = out["i18n"][lang]["battery"]["turnover_datasheet"]
        assert label in _text(out["cases"][lang]["battery"])
    assert "Estimated turnover near 7.0" in _text(out["cases"]["no_balance"]["battery"])
    assert "Datasheet estimate" not in _text(out["cases"]["measured"]["battery"])
    assert "Datasheet estimate" not in _text(out["cases"]["unpublished"]["battery"])


@pytest.mark.parametrize(("model", "plate"), [
    ("edlq05cv3", "EDLQ05CAV3"), ("edlq07cv3", "EDLQ07CAV3"),
    ("eblq05cv3", "EBLQ05CAV3"), ("eblq07cv3", "EBLQ07CAV3"),
    ("evlq05cv3", "EVLQ05CAV3"), ("evlq08cv3", "EVLQ08CAV3"),
])
def test_outdoor_turnover_model_keys_are_exact_aliases(model, plate):
    assert resolve_setup_text(plate).key == model
    expected = {"source": "datasheet", "temperature_c": 7.0, "capacity_kw": 1.8,
                "rating_outdoor_c": 7, "rating_lwt_c": 35}
    assert heat_loss.turnover_advice(FIT, model) == expected
    assert heat_loss.turnover_advice(FIT, model, model_code=f" {plate} ") == expected
    assert heat_loss.turnover_advice(FIT, plate, model_code=model) == expected
    assert heat_loss.turnover_advice(FIT, plate) == expected
    for other in (plate + "7", plate[:-2] + "W1", "ERLQ006CAV3", False):
        assert heat_loss.turnover_advice(FIT, model, model_code=other)["source"] == "fallback"


@pytest.mark.parametrize("model", [
    "edlq11cv3", "edlq011cav3", "eblq011caw1", "ebla04ev3", "erga04eav3", "rblq05cav3", "eblq05cav37",
])
def test_nearby_or_nominal_only_ratings_do_not_supply_minimum(model):
    assert heat_loss.turnover_advice(FIT, model) == {"source": "fallback", "temperature_c": None}


@pytest.mark.parametrize(("model", "plate", "other"), [
    ("eblq05cv3", "EBLQ05CAV3", "RBLQ05CAV3"),
    ("evlq05cv3", "EVLQ05CAV3", "EHYHBH05AV32"),
    ("evlq08cv3", "EVLQ08CAV3", "EHYHBX08AV3"),
])
async def test_exact_outdoor_sensor_and_diagnostics_never_change_controls(model, plate, other):
    c = _coord()
    c.entry = SimpleNamespace(data={"model": model, "model_code": plate})
    c._heat_loss = {**FIT, "turnover_c": None}
    attrs = _attrs_heat_loss(None, c)
    assert attrs["turnover_c"] is None
    assert attrs["turnover_advice"]["source"] == "datasheet"
    assert (await _reports_summary(c))["turnover_advice"] == attrs["turnover_advice"]
    assert control_tracker.suggestions({}, attrs["turnover_c"])["turnover_c"] == 6.0
    assert season.heating_limit(attrs["turnover_c"]) == (16.0, "default")
    c.entry.data["model_code"] = other
    assert _attrs_heat_loss(None, c)["turnover_advice"]["source"] == "fallback"
    c._heat_loss["turnover_c"] = 5.7
    assert _attrs_heat_loss(None, c)["turnover_advice"] == {"source": "measured", "temperature_c": 5.7}


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_monobloc_reference_renders_in_building_card():
    c = _coord()
    c.entry = SimpleNamespace(data={"model": "edlq07cv3", "model_code": "EDLQ07CAV3"})
    c._heat_loss = dict(FIT)
    case = _card_case("en", {"language": "en"})
    fit = _attrs_heat_loss(None, c)
    for eid, row in case["states"].items():
        key = case["entities"][eid]["translation_key"]
        if key == "building_heat_loss":
            row["attributes"].update(fit)
        if key == "building_heat_balance":
            row["attributes"]["turnover_c"] = None
    rendered = _run({"monobloc": case})
    battery = _text(rendered["cases"]["monobloc"]["battery"])
    assert "Estimated turnover near 7.0" in battery
    assert rendered["i18n"]["en"]["battery"]["turnover_datasheet"] in battery


@pytest.mark.parametrize(("code", "model"), [
    ("EHYHBH05AV32", "evlq05cv3"), ("EHYHBX08AV3", "evlq08cv3"),
    ("EHYHBH08AV32", "evlq08cv3"),
])
def test_hybrid_indoor_profile_match_is_insufficient_for_minimum_output(code, model):
    assert resolve_setup_text(code).key == model
    assert heat_loss.turnover_advice(FIT, model, model_code=code)["source"] == "fallback"
    assert heat_loss.turnover_advice(FIT, code)["source"] == "fallback"


def test_hybrid_size_mismatch_and_unreliable_fit_suppress_advice():
    assert heat_loss.turnover_advice(FIT, "evlq05cv3", model_code="EVLQ08CAV3")["source"] == "fallback"
    for fit in ({"scatter": True}, {"published": False}, {"t_out_range": [8, 15]}):
        assert heat_loss.turnover_advice({**FIT, **fit}, "evlq08cv3")["source"] == "fallback"
