"""Regression tests for low-load ΔT / flow_high gating against min_flow."""
from __future__ import annotations

import shutil

import pytest

from tests.test_efficiency_native_card import _case, _run, _set

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def test_low_load_dt_not_flagged_below_min_flow():
    def _mk(kw: float, flow: float, min_flow: float | None) -> dict:
        c = _set(
            {**_case("en"), "history": {}},
            "thermal_power_live",
            input_dt_k=2.9,
            input_flow_lmin=flow,
            state=f"{kw}",
        )
        c["config"] = {"target_dt": 5, **({"min_flow": min_flow} if min_flow is not None else {})}
        return c

    out = _run({
        "at_min_flow": _mk(2.96, 15.0, 11.0),   # design 8.5 <= 11 -> no flow_high
        "no_min_flow": _mk(2.96, 15.0, None),   # no min_flow set -> watch as before
        "high_load": _mk(6.0, 25.0, 11.0),      # design 17.2 > 11 -> watch
    })

    assert out["cases"]["at_min_flow"]["v"]["water"] == ["good", "w_ok"]
    assert out["cases"]["at_min_flow"]["v"]["hydraulics"] == ["good", "h_ok"]
    assert out["cases"]["no_min_flow"]["v"]["water"] == ["watch", "w_dt_low"]
    assert out["cases"]["no_min_flow"]["v"]["hydraulics"] == ["watch", "h_high"]
    assert out["cases"]["high_load"]["v"]["water"] == ["watch", "w_dt_low"]
    assert out["cases"]["high_load"]["v"]["hydraulics"] == ["watch", "h_high"]
