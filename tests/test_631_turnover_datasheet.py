"""#631: source-backed turnover advice does not become an actuator threshold."""
from copy import deepcopy
import shutil
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.diagnostics import _reports_summary
from custom_components.daikin_cycle_ml.engine import control_tracker, heat_loss, season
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
