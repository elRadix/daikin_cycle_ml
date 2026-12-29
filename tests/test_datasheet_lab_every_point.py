"""Every bundled rating, independent arithmetic, no invented ratings."""

import json
import math
from decimal import Decimal
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine.model_datasheets import get_datasheet, load_bundled
from custom_components.daikin_cycle_ml.engine.model_profile import apply_profile
from custom_components.daikin_cycle_ml.engine.physics import datasheet_cop_at
from custom_components.daikin_cycle_ml.engine.thermal import compute_thermal_power_live
from tests.test_v12211_cop_normalized_fallbacks import _coord

RAW = json.loads(Path("custom_components/daikin_cycle_ml/data/datasheets.json").read_text())
MODEL = RAW["models"]
LOADED = load_bundled()
CASES = [(model, p) for model, e in MODEL.items() for p in e["points"]]
PARTS = [
    (model, zone, water, p)
    for model, e in MODEL.items()
    for key in ("part_load_curves", "part_load_curves_warmer")
    if (curve := e.get(key))
    for zone in (curve["climate_zone"],)
    for water in ("w35", "w55")
    for p in curve.get(water, [])
]


@pytest.mark.parametrize("model", sorted(MODEL))
def test_all_distinct_entries_loaded_and_provenance_preserved(model):
    assert LOADED[model] == MODEL[model]
    row = get_datasheet(LOADED, model)
    if row is None:
        assert not MODEL[model].get("nom_cop") and not MODEL[model]["points"]
    else:
        assert row == MODEL[model]
    assert MODEL[model]["lwt_min"] < MODEL[model]["lwt_max"]


@pytest.mark.parametrize("model,point", CASES, ids=[f"{m}:{p['label']}" for m, p in CASES])
async def test_every_rating_point_roundtrips_exactly_and_conserves_synthetic_energy(model, point):
    raw = MODEL[model]
    t, w, cop = point["t_out"], point["t_lwc"], point["cop"]
    assert point["label"] == f"A{t}/W{w}"
    assert all(map(math.isfinite, (t, w, cop))) and cop > 0
    assert raw["lwt_min"] <= w <= raw["lwt_max"]
    prof = apply_profile(LOADED[model], None, model)
    match = next(p for p in prof["points"] if p["label"] == point["label"])
    assert match["cop"] == cop and match["src"]["cop"] == "datasheet"
    out = datasheet_cop_at(prof["points"], t, w)
    assert out["cop"] == pytest.approx(cop, abs=1e-10)
    assert out["distance_k"] == 0 and out["point"] == point["label"]
    c = _coord()
    c.entry.data = {"model": model}
    c._datasheet_merged = LOADED
    await c._refresh_datasheet_state(now=1000.0, lwt_now=w, t_out=t, cop_meas=cop)
    ref = c._datasheet_cache
    anchor = next((p for p in raw["points"] if p["label"] == "A7/W35"), None)
    if anchor:
        assert ref["cop_vs_datasheet_pct"] == pytest.approx(0.0, abs=0.01)
        assert ref["cop_normalized_a7w35"] == pytest.approx(anchor["cop"], abs=0.001)
    else:
        # Generic ERRQ outdoor-only W80 rating has no common anchor.
        assert ref["cop_vs_datasheet_pct"] is None and ref["cop_normalized_a7w35"] is None
    if "hc" in point:
        hc = point["hc"]
        assert hc > 0 and math.isfinite(hc)
        assert match["hmax"] >= hc
        # Electricity is arithmetic derived from Q/COP, not OEM input datum.
        elec = Decimal(str(hc)) / Decimal(str(cop))
        heat, source = compute_thermal_power_live(
            power_w=float(elec) * 1000, cop=cop, flow_lmin=None, dt_k=None, rps=None, mode="heating"
        )
        assert source == "power_cop" and heat == pytest.approx(hc, abs=0.001)
        # Independent synthetic flow at 5K, not rated manufacturer flow/return.
        flow = float(Decimal(str(hc)) * Decimal(60) / (Decimal("4.186") * 5))
        heat, source = compute_thermal_power_live(
            power_w=None, cop=None, flow_lmin=flow, dt_k=5, rps=None, mode="heating"
        )
        assert source == "flow_dt" and heat == pytest.approx(hc, abs=0.001)


@pytest.mark.parametrize(
    "model,zone,water,point", PARTS, ids=[f"{m}:{z}:{w}:{p['t_out']}" for m, z, w, p in PARTS]
)
def test_part_load_entries_no_zone_merging_and_derived_arithmetic(model, zone, water, point):
    # EN14825 part-load is separate from the EN14511 full rating curve.
    e = LOADED[model]
    k = "part_load_curves" if zone == "average" else "part_load_curves_warmer"
    assert point in e[k][water] and e[k]["climate_zone"] == zone
    q = Decimal(str(point["pdh_kw"]))
    cop = Decimal(str(point["cop"]))
    assert q > 0 and cop > 0
    power = q / cop
    heat, source = compute_thermal_power_live(
        power_w=float(power) * 1000,
        cop=float(cop),
        flow_lmin=None,
        dt_k=None,
        rps=None,
        mode="heating",
    )
    assert source == "power_cop" and heat == pytest.approx(float(q), abs=0.001)
    assert all(p is not point for p in e["points"])


def independent_cop(points, t, w):
    """Independent Decimal rendition of the specified Carnot-weighted formula."""
    if not points or w + 13 <= t:
        return None
    w = max(w, min(p["t_lwc"] for p in points))

    def ideal(t, w):
        t = Decimal(str(t))
        w = Decimal(str(w))
        return (w + Decimal("278.15")) / (w - t + 13)

    live = ideal(t, w)
    candidates = []
    for p in points:
        dt = Decimal(str(t)) - Decimal(str(p["t_out"]))
        dw = Decimal(str(w)) - Decimal(str(p["t_lwc"]))
        dd = dt * dt + dw * dw
        converted = Decimal(str(p["cop"])) * live / ideal(p["t_out"], p["t_lwc"])
        candidates.append((dd, converted))
    near = sorted(candidates, key=lambda x: x[0])[:3]
    if near[0][0] < Decimal(".0025"):
        val = near[0][1]
    else:
        weights = [1 / a for a, _ in near]
        val = sum(weight * c for weight, (_, c) in zip(weights, near)) / sum(weights)
    dip = Decimal(1)
    if -7 < t < 7 and not any(-7 < p["t_out"] < 7 for p in points):
        x = Decimal(str(t))
        dip -= Decimal(".09") * ((x + 7) / 9 if t <= 2 else (7 - x) / 5)
    assert min(c for _, c in near) <= val <= max(c for _, c in near) or len(near) == 1
    return float(val * dip)


GRID = (-25, -15, -10, -7, -2, 0, 2, 7, 10, 15, 25, 30, 35, 40)
WATER = (25, 35, 45, 55, 65, 80)


@pytest.mark.parametrize("model", sorted(MODEL))
def test_model_temperature_grid_against_independent_oracle(model):
    points = MODEL[model]["points"]
    for t in GRID:
        for w in WATER:
            # Off-grid estimates are not new OEM ratings. Deliberately test
            # actual algorithm with independent finite arithmetic.
            got = datasheet_cop_at(points, t, w)
            expected = independent_cop(points, t, w)
            if expected is None:
                assert got is None
                continue
            assert got is not None
            assert math.isfinite(got["cop"]) and got["cop"] > 0
            assert got["cop"] == pytest.approx(expected, rel=1e-10)
