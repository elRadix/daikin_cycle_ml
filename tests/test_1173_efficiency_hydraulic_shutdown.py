"""#1173: an open cycle does not confirm circulation after compressor shutdown."""

from __future__ import annotations

import shutil
from datetime import datetime

import pytest

from tests.test_efficiency_native_card import _case, _run, _set, _text

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _live(flow: float, compressor_state: str) -> dict:
    case = _case(history={}, config={"target_dt": 5, "min_flow": 11})
    _set(case, "thermal_power_live", state="unknown", input_flow_lmin=flow, input_dt_k=1.91,
         input_rps=0 if compressor_state == "off" else 32)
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


def test_compressor_off_does_not_hide_reported_heat_or_explain_conflicting_speed():
    # Synthetic open session with water-side heat; the card cannot tell
    # whether the heat came from a boiler. Do not silently hide that input.
    gas_heat = _set(
        _live(12, "off"), "thermal_power_live", state="3.21", input_dt_k=6,
        lwt_c=34, return_c=28, calculation_source="flow_dt",
    )
    out = _run({
        "gas_heat": gas_heat,
        "conflicting_speed": _set(_live(0, "off"), "thermal_power_live", input_rps=24),
        "unavailable": _set(_live(0, "off"), "thermal_power_live", state="unavailable"),
    })["cases"]
    gas = out["gas_heat"]
    assert gas["v"]["compressor"] == ["info", "c_off"]
    assert gas["v"]["water"] == ["info", "w_dt_observed"]
    assert gas["v"]["cop"] == ["info", "cop_idle"]
    assert "3.21 kW" in _text(gas["html"]["live"])
    assert "Running · Heating" not in _text(gas["html"]["live"])
    assert out["conflicting_speed"]["v"]["compressor"] == ["info", "c_unconfirmed"]
    assert out["conflicting_speed"]["v"]["hydraulics"] == ["info", "h_observed"]
    assert out["unavailable"]["v"]["hydraulics"] == ["info", "h_no_sensor"]


def test_curve_withholds_old_heat_pump_cop_after_stop_but_keeps_open_cycle_water_heat():
    def case(*, frozen: bool, active: bool = False) -> dict:
        sample = _live(12, "on" if frozen or active else "off")
        _set(sample, "thermal_power_live", state="3.21", input_dt_k=6,
             input_rps=24 if active else 0, lwt_c=34, return_c=28, outdoor_c=5,
             input_power_w=800 if frozen or active else None,
             input_cop=4 if frozen or active else None,
             hydraulics_frozen_stop_observed=frozen)
        entity = next(key for key, entry in sample["entities"].items()
                      if entry["translation_key"] == "thermal_power_live")
        now = int(datetime.fromisoformat(sample["now"]).timestamp())
        sample["history"][entity] = [{"s": "4", "lu": now - 300, "a": {"input_cop": 4}}]
        return sample

    out = _run({
        "open_without_compressor": case(frozen=False),
        "frozen_stop_with_stale_values": case(frozen=True),
        "running": case(frozen=False, active=True),
    })["cases"]
    for name in ("open_without_compressor", "frozen_stop_with_stale_values"):
        row = out[name]
        assert row["live"]["cop10"] == 4
        assert row["v"]["carnot"] == ["info", "ca_none"]
        curve = _text(row["html"]["curve"])
        assert "Carnot efficiency —" in curve
        assert "produced — kW" in curve
    assert "in the water 5.02" in _text(out["open_without_compressor"]["html"]["curve"])
    active = _text(out["running"]["html"]["curve"])
    assert "Carnot efficiency 48 %" in active
    assert "produced 3.20 kW" in active
