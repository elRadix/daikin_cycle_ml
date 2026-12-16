"""#1173: an open cycle does not confirm circulation after compressor shutdown."""

from __future__ import annotations

import shutil

import pytest

from tests.test_efficiency_native_card import _case, _run, _set

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _live(flow: float, compressor_state: str) -> dict:
    case = _case(history={}, config={"target_dt": 5, "min_flow": 11})
    _set(case, "thermal_power_live", state="unknown", input_flow_lmin=flow, input_dt_k=1.91)
    return _set(case, "compressor_running", state=compressor_state)


def test_compressor_off_does_not_make_an_open_cycle_proof_of_flow_demand():
    out = _run({
        "closed": _set(_live(0, "off"), "current_cycle", state="idle"),
        "open_off_zero": _live(0, "off"),
        "open_off_below": _live(4, "off"),
        "open_on_zero": _live(0, "on"),
        "open_on_below": _live(4, "on"),
        "open_uncertain": _live(0, "unavailable"),
        "actual_defrost": _set(_live(0, "off"), "defrost_active", state="on"),
        "actual_dhw": _set(_live(0, "off"), "dhw_active", state="on"),
        "actual_backup": _set(_live(0, "off"), "buh_active", state="on"),
    })["cases"]

    assert out["closed"]["v"]["hydraulics"] == ["info", "h_idle"]
    for name in ("open_off_zero", "open_off_below"):
        assert out[name]["v"]["hydraulics"] == ["info", "h_observed"], name
        assert out[name]["v"]["water"] == ["info", "w_dt_observed"], name
        assert out[name]["v"]["compressor"] == ["info", "c_off"], name
        assert out[name]["live"]["running"] is False
        assert all('data-dx="no_flow"' not in tab for tab in out[name]["html"].values()), name
    for name in ("open_on_zero", "open_uncertain", "actual_defrost", "actual_dhw", "actual_backup"):
        assert out[name]["v"]["hydraulics"] == ["bad", "h_no_flow"], name
    assert out["open_on_below"]["v"]["hydraulics"] == ["bad", "h_below_min"]


def test_frozen_stop_cannot_override_new_activity_or_unavailable_data():
    def frozen():
        return _set(_live(0, "on"), "thermal_power_live", input_rps=0, hydraulics_frozen_stop_observed=True)

    out = _run({
        "defrost": _set(frozen(), "defrost_active", state="on"),
        "dhw": _set(frozen(), "dhw_active", state="on"),
        "backup": _set(frozen(), "buh_active", state="on"),
        "running": _set(frozen(), "thermal_power_live", input_rps=24),
        "stale": _set(frozen(), "source_stale", state="on"),
        "unavailable": _set(frozen(), "thermal_power_live", state="unavailable"),
        "invalid_flag": _set(frozen(), "thermal_power_live", hydraulics_frozen_stop_observed="false"),
    })["cases"]
    for name, result in out.items():
        assert result["live"]["running"] is True, name
        expected = "h_no_sensor" if name in {"stale", "unavailable"} else "h_no_flow"
        assert result["v"]["hydraulics"][1] == expected, name
