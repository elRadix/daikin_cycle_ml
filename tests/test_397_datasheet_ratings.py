"""#397: verify exact Daikin equipment and heating conditions, not adjacent families."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.engine import model_datasheets as md
from custom_components.daikin_cycle_ml.sensor import _attrs_hp_specs
from tests.test_efficiency_native_card import _case, _run, _set
from tests.test_v12211_cop_normalized_fallbacks import _coord

# Daikin certification sheet 3D121031A p. 1. Heating capacity (kW), COP.
EPGA_RATINGS = [
    ("epga11dav3", {"A7/W35": (11.10, 5.15), "A2/W35": (11.34, 3.47), "A-7/W35": (11.12, 3.06),
                    "A7/W45": (11.29, 3.88)}),
    ("epga14dav3", {"A7/W35": (14.54, 4.99), "A2/W35": (12.66, 3.30), "A-7/W35": (13.17, 2.81),
                    "A7/W45": (14.47, 3.65)}),
    ("epga16dav3", {"A7/W35": (16.50, 4.78), "A2/W35": (13.12, 3.20), "A-7/W35": (14.50, 2.79),
                    "A7/W45": (15.61, 3.71), "A7/W55": (15.84, 3.06)}),
]


@pytest.mark.parametrize(("model", "ratings"), EPGA_RATINGS)
def test_verified_epga_uses_the_certified_condition(model, ratings) -> None:
    mapped = md.merge(md.load_bundled(), {})
    row = md.get_datasheet(mapped, model)
    assert row is not None
    assert row["source"] == "bundled" and row["verified"] is True
    assert "3D121031A" in row["ref"]
    assert row["nom_cop"] == ratings["A7/W35"][1]
    assert (row["refrigerant"], row["gwp"], row["charge_kg"]) == ("R32", 675, 3.5)
    assert {point["label"]: (point["hc"], point["cop"]) for point in row["points"]} == ratings
    for point in row["points"]:
        assert point["label"] == f'A{point["t_out"]}/W{point["t_lwc"]}'


def test_non_catalogue_epga10_remains_unverified() -> None:
    row = md.load_bundled()["epga10dav3"]
    assert row["verified"] is False and row["points"] == []


@pytest.mark.parametrize(("size", "cop"), [(11, 2.50), (14, 2.48), (16, 2.41)])
async def test_generic_errq_keeps_only_the_shared_w80_rating(size: int, cop: float) -> None:
    model = f"errq{size:03d}"
    mapped = md.merge(md.load_bundled(), {})
    row = md.get_datasheet(mapped, model)
    assert row is not None
    assert row["source"] == "bundled" and "nom_cop" not in row and not row.get("verified")
    assert (row["refrigerant"], row["gwp"], row["charge_kg"]) == ("R410A", 2087.5, 4.5)
    assert "ECPEN15-767" in row["ref"] and "ECPEN17-767" in row["ref"]
    assert row["points"] == [{"label": "A7/W80", "t_out": 7, "t_lwc": 80, "cop": cop, "hc": size}]

    # A model is still configured and the W80 rating remains available to
    # describe it, but no A7/W35 comparison or alert is invented.
    c = _coord()
    c.entry.data = {"model": model}
    c._datasheet_merged = mapped
    await c._refresh_datasheet_state(now=1000.0, lwt_now=80.0, t_out=7.0, cop_meas=cop)
    state = c._datasheet_cache
    points = state["datasheet"]["points"]
    assert [(p["label"], p["cop"], p["hc"]) for p in points if "cop" in p] == [("A7/W80", cop, size)]
    assert next(p for p in points if p["label"] == "A7/W35")["src"] == {"hmax": "estimate"}
    assert state["cop_normalized_a7w35"] is state["cop_vs_datasheet_pct"] is None
    attrs = _attrs_hp_specs(SimpleNamespace(datasheet=state["datasheet"]), None)
    assert attrs["configured"] is True and attrs["nom_cop"] is None


def test_point_only_data_is_allowed_only_in_bundled_tables(tmp_path: Path) -> None:
    point = {"label": "A7/W80", "t_out": 7, "t_lwc": 80, "cop": 2.50, "hc": 11}
    row = {"family": "Split", "kw": 11, "lwt_min": 25, "lwt_max": 80, "points": [point]}
    document = {"schema_version": 1, "models": {
        "valid": row,
        "empty": {**row, "points": []},
        "wrong_type": {**row, "points": "not a list"},
        "broken": {**row, "points": [{**point, "cop": 0.0}]},
        "null_nominal": {**row, "nom_cop": None},
    }}
    specfile = tmp_path / "bundled.json"
    specfile.write_text(json.dumps(document), encoding="utf-8")
    assert md.load_bundled(specfile) == {"valid": row}
    clean, errors = md.validate_user_payload({"schema_version": 1, "models": {"valid": row}})
    assert clean == {} and errors == ["valid: missing ['nom_cop']"]
    assert md.validate_spec(row) == ({}, ["missing ['nom_cop']"])


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_efficiency_card_does_not_show_w80_as_nominal_w35() -> None:
    datasheet = md.load_bundled()["errq011"]
    attrs = _attrs_hp_specs(SimpleNamespace(datasheet=datasheet), None)
    case = _set(_case(), "hp_specs", state="errq011", **attrs)
    result = _run({"errq": case})["cases"]["errq"]["html"]["curve"]
    assert "Nominal COP A7/W35</span><b>—</b>" in result
    assert "NaN" not in result


@pytest.mark.parametrize("family", ["edlq", "eblq"])
@pytest.mark.parametrize(
    ("size", "minimum", "gwp", "charge", "rating"),
    [
        (5, 15, 2088, 1.30, [(4.4, 5.0), (4.03, 3.58)]),
        (7, 15, 2088, 1.45, [(7.0, 4.52), (6.9, 3.42)]),
        (11, 25, 2087.5, 3.40, [(11.2, 4.61), (11.0, 3.55)]),
        (14, 25, 2087.5, 3.40, [(14.5, 4.30), (13.6, 3.32)]),
        (16, 25, 2087.5, 3.40, [(16.0, 4.26), (15.2, 3.26)]),
    ],
)
def test_cv3_specifications_match_existing_cav3_reference(
    family: str, size: int, minimum: int, gwp: float, charge: float,
    rating: list[tuple[float, float]],
) -> None:
    mapped = md.merge(md.load_bundled(), {})
    row = md.get_datasheet(mapped, f"{family}{size:02d}cv3")
    assert row is not None
    attrs = _attrs_hp_specs(SimpleNamespace(datasheet=row), None)
    assert (attrs["lwt_min"], attrs["lwt_max"]) == (minimum, 55)
    assert (attrs["refrigerant"], attrs["gwp"], attrs["charge_kg"]) == ("R410A", gwp, charge)
    assert row["verified"] is True
    assert row["nom_cop"] == rating[0][1]
    assert [point["label"] for point in row["points"]] == ["A7/W35", "A7/W45"]
    assert [(point["hc"], point["cop"]) for point in row["points"]] == rating
