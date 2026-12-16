"""#1173: unavailable hydraulic inputs cannot corroborate a heat-balance warning."""

from __future__ import annotations

import shutil

import pytest

from tests.test_efficiency_native_card import _case, _run, _set

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _live() -> dict:
    case = _case(history={}, config={"target_dt": 5, "min_flow": 11})
    return _set(
        case, "thermal_power_live", state="unknown",
        lwt_c=32, return_c=30.1, input_flow_lmin=0.1, input_dt_k=1.9,
        input_power_w=500, input_cop=4,
    )


def test_known_unavailable_water_inputs_are_not_used_for_heat_balance():
    roles = ("flow", "supply", "return")
    out = _run({
        "valid": _live(),
        "valid_zero": _set(_live(), "thermal_power_live", input_flow_lmin=0),
        "stale": _set(_live(), "source_stale", state="on"),
        "composite": _set(_live(), "thermal_power_live", hydraulics_source_unavailable=True),
        **{role: _set(_live(), "thermal_power_live", unavailable_hydraulic_inputs=[role]) for role in roles},
    })["cases"]
    for name in ("stale", "composite", *roles):
        case = out[name]
        assert case["v"]["balance"] == ["info", "ba_none"], name
        assert 'data-dx="measure"' not in case["html"]["advice"], name
    for name in ("valid", "valid_zero"):
        case = out[name]
        assert case["v"]["balance"] == ["bad", "ba_bad"], name
        assert 'data-dx="measure"' in case["html"]["advice"], name
    for name in ("valid", "supply", "return"):
        assert out[name]["v"]["hydraulics"] == ["bad", "h_below_min"], name
    assert out["valid_zero"]["v"]["hydraulics"] == ["bad", "h_no_flow"]


def test_curve_tile_uses_the_same_qualified_heat_balance_inputs():
    """Keep independently reported supply visible without showing a stale difference."""
    roles = ("flow", "supply", "return")
    out = _run({
        "valid": _live(),
        "valid_zero": _set(_live(), "thermal_power_live", input_flow_lmin=0),
        "stale": _set(_live(), "source_stale", state="on"),
        "composite": _set(_live(), "thermal_power_live", hydraulics_source_unavailable=True),
        **{role: _set(_live(), "thermal_power_live", unavailable_hydraulic_inputs=[role]) for role in roles},
    })["cases"]
    for name in ("stale", "composite", *roles):
        tile = out[name]["html"]["curve"].split('<div class="tl">Heat balance</div>', 1)[1]
        assert tile.startswith('<div class="tv">—</div><div class="ts">in the water — · produced 2.00 kW</div>'), name
    for name, difference, demand in (("valid", "-1.99", "0.01"), ("valid_zero", "-2.00", "0.00")):
        tile = out[name]["html"]["curve"].split('<div class="tl">Heat balance</div>', 1)[1]
        assert tile.startswith(
            f'<div class="tv">{difference} kW</div><div class="ts">in the water {demand} · produced 2.00 kW</div>',
        ), name
