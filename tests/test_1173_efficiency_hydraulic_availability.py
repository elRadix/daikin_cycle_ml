"""#1173: do not infer hydraulic warnings from cached unavailable readings."""

from __future__ import annotations

import shutil

import pytest

from tests.test_efficiency_native_card import _case, _run, _set

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _live(state: str, flow: float, stale: str = "off") -> dict:
    case = _case(history={}, config={"target_dt": 5, "min_flow": 11})
    _set(case, "thermal_power_live", state=state, input_flow_lmin=flow, input_dt_k=1.9)
    return _set(case, "source_stale", state=stale)


def test_confirmed_unavailable_or_stale_hydraulics_do_not_warn():
    out = _run({
        "entity_unavailable": _live("unavailable", 0),
        "entity_unavailable_positive": _live("unavailable", 10),
        "stale_zero": _live("2", 0, "on"),
        "stale_positive": _live("2", 15, "on"),
        "unknown_heat_positive": _live("unknown", 10),
        "zero_available": _live("2", 0),
        "health_unavailable": _live("2", 0, "unavailable"),
    })["cases"]
    for name in ("entity_unavailable", "entity_unavailable_positive", "stale_zero", "stale_positive"):
        v = out[name]["v"]
        assert v["water"] == ["info", "w_no_data"]
        assert v["hydraulics"] == ["info", "h_no_sensor"]
        assert all('data-dx="no_flow"' not in tab for tab in out[name]["html"].values())
    assert out["unknown_heat_positive"]["v"]["hydraulics"] == ["bad", "h_below_min"]
    assert out["zero_available"]["v"]["hydraulics"] == ["bad", "h_no_flow"]
    assert out["health_unavailable"]["v"]["hydraulics"] == ["bad", "h_no_flow"]


def test_only_the_selected_installations_stale_binary_can_veto_hydraulics():
    base = _live("2", 0, "off")
    for entity in base["entities"].values():
        entity["device_id"] = "install-a"
    src_id = next(eid for eid, data in base["entities"].items() if data["translation_key"] == "source_stale")
    other_id = "binary_sensor.other_heat_pump_source_stale"
    base["states"][other_id] = {**base["states"][src_id], "entity_id": other_id, "state": "on"}
    base["entities"][other_id] = {**base["entities"][src_id], "device_id": "install-b"}
    del base["states"][src_id]
    out = _run({"other_install_stale": base})["cases"]["other_install_stale"]
    assert out["ids"]["source_stale"] is None
    assert out["v"]["hydraulics"] == ["bad", "h_no_flow"]
