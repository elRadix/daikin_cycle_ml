"""#1047: manufacturer reference records — data integrity, mapping, resolver, diagnostics.

The bundled file is built from transcriptions of Daikin documents
(tools/reference_ratings). These tests pin the file to its sources, the
rules that keep regimes and model revisions apart, and the bounded
interpolation.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.diagnostics import (
    _reference_operating_point,
    async_get_config_entry_diagnostics,
)
from custom_components.daikin_cycle_ml.engine import reference_ratings as rr
from tests.test_diagnostics import _coord, _entry

REPO = Path(__file__).resolve().parent.parent
TOOLS = REPO / "tools" / "reference_ratings"
DATA = REPO / "custom_components" / "daikin_cycle_ml" / "data"


def _tool(name: str):
    spec = importlib.util.spec_from_file_location(f"rr_{name}", TOOLS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def data():
    return rr.load()


@pytest.fixture(scope="module")
def raw():
    return json.loads((DATA / "reference_ratings.json").read_text(encoding="utf-8"))


# --- the bundled file is exactly what the transcriptions build ---------------

def test_bundled_file_is_built_from_the_transcriptions():
    build = _tool("build")
    assert (DATA / "reference_ratings.json").read_text(encoding="utf-8") == build.render(build.build())
    assert build.main(["--check"]) == 0


def test_coverage_report_is_current():
    assert _tool("coverage").main(["--check"]) == 0


def test_coverage_report_matches_issue_baseline_and_counts():
    rep = json.loads((REPO / "docs" / "reference_coverage.json").read_text(encoding="utf-8"))
    t = rep["totals"]
    # #1047 audit baseline: 69 profiles, 191 points, 50 verified, 168/1035 grid cells
    assert (t["profiles"], t["datasheet_points"], t["profiles_verified"]) == (69, 191, 50)
    assert (t["grid_before"], t["grid_positions"]) == (168, 1035)
    assert t["grid_after"] > t["grid_before"]
    assert t["reference_records"] == len(rr.load()["records"])
    kinds = {f["kind"] for f in rep["audit"]}
    assert {"value_from_other_model", "identical_across_families", "same_value_two_conditions"} <= kinds


def test_every_csv_row_reaches_the_bundled_file(raw):
    # one transcription per source; a missing file (e.g. ignored by git) fails here
    assert {p.stem for p in (TOOLS / "transcriptions").glob("*.csv")} == set(raw["sources"])
    rows = 0
    for path in sorted((TOOLS / "transcriptions").glob("*.csv")):
        with path.open(encoding="utf-8") as fh:
            rows += sum(1 for _ in csv.DictReader(fh))
    # Two EBLQ rows repeat the same rating under another programme (merged).
    assert rows - len(raw["records"]) == 2


# --- record integrity --------------------------------------------------------

def test_units_positive_power_and_cop_consistency(raw):
    for r in raw["records"]:
        assert r["capacity_kw"] > 0
        assert r["regime"] in rr.REGIMES and r["mode"] in ("heating", "cooling")
        assert r["source"] in raw["sources"] and r["pdf_page"]
        if r.get("quarantine"):
            continue
        assert r["input_kw"] > 0
        if r.get("cop_basis") == "derived":
            assert r["cop"] == round(r["capacity_kw"] / r["input_kw"], 2)
        if r.get("input_basis") == "derived":
            assert r["input_kw"] == round(r["capacity_kw"] / r["cop"], 3)
        assert abs(r["capacity_kw"] / r["input_kw"] - r["cop"]) <= 0.011 * r["cop"] + 0.01
        assert not (r.get("cop_basis") == "derived" and r.get("input_basis") == "derived")


def test_no_duplicate_ratings(raw):
    keys = [(r["source"], r["model"], r["mode"], r["regime"], r.get("condition"), r.get("application"),
             r.get("t_out_db"), r.get("t_out_wb"), r.get("t_lwc"), r.get("plr_pct"), r["shared_row"])
            for r in raw["records"]]
    assert len(keys) == len(set(keys))


def test_seasonal_points_keep_lwt_unknown_unless_printed(raw):
    seasonal = [r for r in raw["records"] if r["regime"] == "en14825_seasonal"]
    assert seasonal
    for r in seasonal:
        assert ("t_lwc" in r) == (r["condition"] == "TOL")


def test_source_values_spot_checks(raw):
    def one(**kw):
        hits = [r for r in raw["records"] if all(r.get(k) == v for k, v in kw.items())]
        assert len(hits) == 1, (kw, hits)
        return hits[0]

    # 4D126945E: DAW1 differs from DAV3 at A7/W35
    assert one(model="EPRA14DAV3", regime="en14511_rated", mode="heating", t_out_db=7, t_lwc=35)["cop"] == 4.67
    assert one(model="EPRA14DAW1", regime="en14511_rated", mode="heating", t_out_db=7, t_lwc=35)["cop"] == 4.79
    # EEDEN25 p40: EPSK14ARW1 MCS row
    r = one(model="EPSK14ARW1", regime="en14511_rated", mode="heating", t_out_db=-2, t_lwc=45)
    assert (r["capacity_kw"], r["cop"], r["t_ewc_note"]) == (13.03, 2.58, "bracketed_in_source")
    # catalogue: capacity and input both published, COP derived
    r = one(model="EPRA12EV3", regime="max_output", t_out_db=7, t_lwc=35)
    assert (r["capacity_kw"], r["input_kw"], r["cop"], r["cop_basis"]) == (9.97, 2.28, 4.37, "derived")
    # EEDEN17 (visual): highlighted cell kept with its note
    r = one(model="*(B/D)LQ07*", regime="en14511_rated", t_out_db=-7, t_lwc=45)
    assert r["capacity_kw"] == 5.94 and "highlighted" in r["note"]


# --- mapping and revision isolation -------------------------------------------

def test_profile_map_points_at_existing_profiles_only(raw):
    ds = json.loads((DATA / "datasheets.json").read_text(encoding="utf-8"))["models"]
    assert set(raw["profiles"]) <= set(ds)
    assert set(raw["unmapped_profiles"]) <= set(ds)
    assert not set(raw["profiles"]) & set(raw["unmapped_profiles"])


@pytest.mark.parametrize("profile", ["epra14daw17", "erla11dav3", "erra08eav3", "epsk06aw1", "erga06eav3"])
def test_revisions_are_not_equated(data, profile):
    level, recs = rr.profile_records(data, profile)
    assert (level, recs) == (None, [])
    assert rr.diagnostics_view(data, profile, 7, 35)["unmapped_reason"]


def test_phase_variants_stay_apart(data):
    # EEDEN22 p106: at A-7/W35 the W1 unit rates 3.00, the V3 unit 2.86
    assert rr.expected(data, "ebla14d3w1", -7, 35)["value"] == 3.0
    assert rr.expected(data, "edla14d3v3", -7, 35)["value"] == 2.86


def test_best_level_is_chosen_per_regime(data):
    cov = rr.coverage(data, "edla04ev3")
    assert cov["regimes"]["en14511_rated"]["level"] == "row_label"
    assert cov["regimes"]["max_output"]["level"] == "exact"
    assert rr.profile_records(data, None) == (None, [])


# --- resolver ------------------------------------------------------------------

def test_published_point_is_exact_even_when_other_water_levels_interpolate(data):
    hit = rr.expected(data, "ebla04ev3", 2, 35)
    assert (hit["value"], hit["basis"]) == (4.1, "exact")


def test_exact_interpolated_and_outside(data):
    exact = rr.expected(data, "epra14dav3", 7, 35)
    assert (exact["value"], exact["basis"], exact["level"], exact["regime"]) == (4.67, "exact", "exact", "en14511_rated")
    mid = rr.expected(data, "epra14dav3", 4.5, 35)
    assert mid["basis"] == "interpolated" and 4.31 < mid["value"] < 4.67
    # between LWT 35 and 55 at A7: (4.67 + 3.01) / 2 at W45 is not used: W45 is rated (3.42)
    assert rr.expected(data, "epra14dav3", 7, 45)["value"] == 3.42
    assert rr.expected(data, "epra14dav3", 7, 40)["value"] == round((4.67 + 3.42) / 2, 2)
    # no extrapolation below the coldest rated point or above the warmest LWT
    assert rr.expected(data, "epra14dav3", -10, 35) is None
    assert rr.expected(data, "epra14dav3", 7, 60) is None
    assert rr.expected(data, "epra14dav3", None, 35) is None
    assert rr.expected(data, "epra14dav3", 7, 35, regime="nope") is None


def test_regimes_are_never_mixed(data):
    # epra12eav3 only has catalogue maximum-output records: no rated COP
    assert rr.expected(data, "epra12eav3", 7, 35) is None
    mx = rr.expected(data, "epra12eav3", 7, 35, regime="max_output", field="capacity_kw")
    assert (mx["value"], mx["level"]) == (9.97, "family_code")
    cop_max = rr.expected(data, "epra12eav3", 7, 35, regime="max_output")
    assert cop_max["value"] == 4.37  # max-output COP stays in its regime


def test_shared_rows_never_take_part(data):
    # EEDEN22 p106 prints a per-model A2/W35 (3.50) and a BAFA row common to all (4.01)
    assert rr.expected(data, "edla14d3v3", 2, 35)["value"] == 3.5


def test_quarantined_cells_are_not_used(data):
    # EPSK14AW1 A7/W35 is quarantined and A7 has no colder LWT to bracket from
    assert rr.expected(data, "epsk14aw1", 7, 35, regime="max_output", field="capacity_kw") is None
    # EPSK10AW1 A-7/W55 (9.10, a copy of its W35 cell) is skipped: the value
    # comes from W35 (9.10) and W60 (9.36): 9.10 + 0.26 * 20/25
    hit = rr.expected(data, "epsk10aw1", -7, 55, regime="max_output", field="capacity_kw")
    assert (hit["value"], hit["basis"]) == (9.308, "interpolated")
    for profile in ("epsk14aw1", "epsk10aw1"):
        assert rr.coverage(data, profile)["regimes"]["max_output"]["quarantined"] == 1


def test_interpolate_on_synthetic_points():
    pts = {(-7.0, 35.0): 3.0, (7.0, 35.0): 5.0, (-7.0, 55.0): 2.0, (7.0, 55.0): 3.0}
    assert rr.interpolate(pts, 0, 45) == {"value": pytest.approx(3.25), "basis": "interpolated"}
    assert rr.interpolate(pts, 7, 35) == {"value": 5.0, "basis": "exact"}
    assert rr.interpolate(pts, 7, 45)["basis"] == "interpolated"
    assert rr.interpolate(pts, 8, 35) is None
    assert rr.interpolate({}, 7, 35) is None


def test_points_skip_unusable_records():
    recs = [
        {"model": "m", "regime": "en14511_rated", "mode": "heating", "t_out_db": 7, "t_lwc": 35, "cop": 4.0},
        {"model": "m", "regime": "en14511_rated", "mode": "heating", "t_out_db": 7, "t_lwc": 35, "cop": 5.0},
        {"model": "m", "regime": "en14511_rated", "mode": "cooling", "t_out_db": 7, "t_lwc": 35, "cop": 9.0},
        {"model": "m", "regime": "en14511_rated", "mode": "heating", "t_out_db": 2, "t_lwc": 35, "cop": 9.0,
         "quarantine": "x"},
        {"model": "m", "regime": "en14511_rated", "mode": "heating", "t_out_db": 2, "cop": 9.0},
        {"model": "m", "regime": "en14511_rated", "mode": "heating", "t_out_db": 2, "t_lwc": 35, "cop": 0},
        {"model": "m", "regime": "max_output", "mode": "heating", "t_out_db": 2, "t_lwc": 35, "cop": 9.0},
    ]
    assert rr._points(recs, "en14511_rated", "cop") == {(7.0, 35.0): 4.5}


# --- loader --------------------------------------------------------------------

@pytest.mark.parametrize("bad", [None, [], {"schema_version": 2, "records": [], "profiles": {}},
                                 {"schema_version": 1, "records": {}, "profiles": {}},
                                 {"schema_version": 1, "records": [], "profiles": []}])
def test_parse_rejects_unusable_payloads(bad):
    assert rr.parse(bad) == {}


def test_parse_drops_invalid_records_and_links(caplog):
    good = {"model": "M", "regime": "max_output", "mode": "heating", "capacity_kw": 5}
    raw = {"schema_version": 1, "records": [good, "x", {**good, "regime": "?"}, {**good, "mode": "dhw"},
                                             {**good, "capacity_kw": 0}, {**good, "capacity_kw": float("nan")},
                                             {**good, "capacity_kw": True}, {**good, "model": 1}],
           "profiles": {"p": [{"model": "M", "level": "exact"}, {"model": "M", "level": "guess"}, "x"], 3: []},
           "sources": [], "unmapped_profiles": None}
    with caplog.at_level(logging.WARNING):
        out = rr.parse(raw)
    assert out["records"] == [good] and out["profiles"] == {"p": [{"model": "M", "level": "exact"}]}
    assert out["sources"] == {} and out["unmapped_profiles"] == {}
    assert "7 invalid records dropped" in caplog.text


def test_load_survives_missing_and_broken_files(tmp_path, caplog):
    with caplog.at_level(logging.ERROR):
        assert rr.load(tmp_path / "missing.json") == {}
        bad = tmp_path / "bad.json"
        bad.write_text("{", encoding="utf-8")
        assert rr.load(bad) == {}
    assert "unreadable" in caplog.text


# --- diagnostics -----------------------------------------------------------------

def test_diagnostics_view_shape(data):
    view = rr.diagnostics_view(data, "EPRA14DAV3", "7", 35)
    assert view["profile"] == "epra14dav3" and view["loaded"] and view["records_total"] == len(data["records"])
    assert view["at"] == {"t_out": None, "lwt": 35.0}  # a string is not a temperature
    assert view["rated_cop"] is None and view["max_capacity_kw"] is None
    view = rr.diagnostics_view(data, None, 7, 35)
    assert view["profile"] is None and view["regimes"] == {} and "unmapped_reason" not in view
    assert rr.diagnostics_view({}, "epra14dav3", 7, 35)["loaded"] is False


def test_reference_operating_point_reads_the_coordinator_resolvers():
    snap = SimpleNamespace()
    coord = SimpleNamespace(_resolve_outdoor_temp=lambda s: 2.0 if s is snap else None,
                            _resolve_lwt_for_datasheet=lambda s: 40.0)
    assert _reference_operating_point(coord, snap) == (2.0, 40.0)
    assert _reference_operating_point(object(), snap) == (None, None)


async def test_diagnostics_export_carries_reference_ratings():
    coord = _coord(snap=DataSnapshot())
    coord._resolve_outdoor_temp = lambda s: 0.0
    coord._resolve_lwt_for_datasheet = lambda s: 40.0
    out = await async_get_config_entry_diagnostics(MagicMock(), _entry(coord=coord, data={"model": "epra14dav3"}))
    ref = out["reference_ratings"]
    assert ref["profile"] == "epra14dav3"
    assert ref["rated_cop"] == {"value": 3.72, "basis": "interpolated", "regime": "en14511_rated", "field": "cop",
                                "level": "exact", "points": 6}
    out = await async_get_config_entry_diagnostics(MagicMock(), _entry(coord=coord, data={"model": 5}))
    assert out["reference_ratings"]["profile"] is None
