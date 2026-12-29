"""Model-specific reference qualification; synthetic telemetry, bundled data."""

import pytest

from custom_components.daikin_cycle_ml.engine.model_datasheets import load_bundled
from tests.test_v12211_cop_normalized_fallbacks import _coord

BUNDLED = load_bundled()


async def _reference(t, lwt, learned=None):
    c = _coord()
    c.entry.data = {"model": "erga08evh7"}
    c._datasheet_merged = BUNDLED
    c._hmax_learned = learned
    await c._refresh_datasheet_state(now=1000.0, lwt_now=lwt, t_out=t, cop_meas=3.0)
    return c._datasheet_cache


@pytest.mark.parametrize(
    ("hmax_band", "t", "lwt"),
    [
        (
            {"t_out": 2, "t_lwc": 35, "hmax": 6.2, "n": 12},
            2.0,
            35.0,
        ),  # only capacity does not prove a defrost COP point
        (
            {"t_out": 7, "t_lwc": 25, "hmax": 6.2, "n": 12},
            7.0,
            26.0,
        ),  # only capacity does not lower rated COP water limit
    ],
)
async def test_capacity_only_learning_cannot_change_rated_cop_reference(hmax_band, t, lwt):
    before = await _reference(t, lwt)
    after = await _reference(t, lwt, {"bands": [hmax_band]})
    assert any(p.get("hmax") for p in after["datasheet"]["points"])
    assert after["cop_datasheet_live"] == before["cop_datasheet_live"]
    assert after["defrost_dip"] == before["defrost_dip"]
    assert after["lwt_ref"] == before["lwt_ref"]


@pytest.mark.parametrize(
    ("outdoor", "leaving"),
    [
        (7.0, float("inf")),
        (-float("inf"), 35.0),
        (7.0, 1e308),
        (-1e308, 35.0),
        (float("nan"), 35.0),
        (7.0, float("nan")),
    ],
)
async def test_bad_temperature_does_not_crash_or_publish_reference(outdoor, leaving):
    out = await _reference(outdoor, leaving)
    assert out["cop_normalized_a7w35"] is None
    assert out["cop_vs_datasheet_pct"] is None
    assert out.get("cop_datasheet_live") is None


async def test_exact_evh7_datasheet_not_shadowed_by_historical_alias():
    from custom_components.daikin_cycle_ml.engine.model_datasheets import merge

    c = _coord()
    c.entry.data = {"model": "erga08evh7"}
    c._datasheet_merged = merge(BUNDLED, {})
    await c._refresh_datasheet_state(now=1000.0, lwt_now=35.0, t_out=7.0, cop_meas=4.6)
    published = c._datasheet_cache["datasheet"]
    assert published["scop_w55"] == BUNDLED["erga08evh7"]["scop_w55"] == 3.35
    assert published["ref"] == BUNDLED["erga08evh7"]["ref"]
    assert published["model"] == "erga08evh7"


def test_datasheet_exact_entry_preserves_explicit_legacy_alias_override():
    from custom_components.daikin_cycle_ml.engine.model_datasheets import get_datasheet, merge

    canonical = "erga08eav3"
    alias = "erga08evh7"
    override = {**BUNDLED[canonical], "scop_w55": 3.55}
    merged = merge(BUNDLED, {canonical: override})
    assert get_datasheet(merged, alias)["source"] == "user"  # existing alias-group override
    assert get_datasheet(merged, alias)["scop_w55"] == 3.55
    # If two user rows are available, the exact one is authoritative.
    merged = merge(BUNDLED, {canonical: override, alias: {**BUNDLED[alias], "scop_w55": 3.65}})
    assert get_datasheet(merged, alias)["scop_w55"] == 3.65


def test_invalid_point_rows_cannot_supply_a_reference():
    from custom_components.daikin_cycle_ml.engine.physics import datasheet_cop_at

    rows = [
        {"t_out": 2, "t_lwc": 35, "hmax": 7},
        {"t_out": 2, "t_lwc": 35, "cop": "bad"},
        {"t_out": 2, "t_lwc": 35, "cop": float("inf")},
        {"t_out": 2, "t_lwc": 35, "cop": 0},
        {"t_out": 41, "t_lwc": 10, "cop": 4},
        {"t_out": 40, "t_lwc": 10, "cop": 4},  # nonpositive rated lift
    ]
    assert datasheet_cop_at(rows, 7, 35) is None
    assert datasheet_cop_at([], 7, 35) is None
    assert datasheet_cop_at([{"t_out": 7, "t_lwc": 35, "cop": 4}], 7, 35)["point"] == "A7/W35"
