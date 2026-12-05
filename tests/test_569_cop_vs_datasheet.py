"""#569: COP "well below the datasheet" (20-50 %) on a sound ERGA08EVH7.

Replay of the reporter's diagnostics (corpus file
erga08evh7_1_36_1_00d1db6c66_202611301149.json):
- no power meter: the COP divides by ESPAltherma's electrical estimate,
  INV primary current x 230 V x power factor 1 + 100 W, which is the
  apparent power; at 1.3 A the real draw is 10-40 % lower;
- the unit made 1.5 kW (16 rps) against 8 kW rated;
- the water ran at 26.6 C; the reference was carried with Carnot from
  A7/W35 down to W26.6: 5.29, while the card held W35 (4.4-4.5);
- every heating day at -2 to +3 C defrosted; A7 is rated without defrost.

The fixed reference holds the lowest published LWT and drops by the
defrost dip without an A2 point; a COP on an estimate or at low output is
shown but never judged, so the alert stays quiet.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.engine.attribute_compat import build_compat_view
from custom_components.daikin_cycle_ml.engine.model_datasheets import load_bundled
from custom_components.daikin_cycle_ml.engine.physics import (
    DEFROST_DIP,
    datasheet_cop_at,
    datasheet_not_judged,
    defrost_dip_factor,
)
from custom_components.daikin_cycle_ml.sensor import _attrs_cop_vs_datasheet_pct
from tests.test_v12211_cop_normalized_fallbacks import _coord

FIX = Path(__file__).parent / "fixtures" / "diagnostics" / "erga08evh7_1_36_1_00d1db6c66_202611301149.json"
DIAG = json.loads(FIX.read_text())
BUNDLED = load_bundled()
POINTS = BUNDLED["erga08evh7"]["points"]


def _live() -> dict:
    a = DIAG["coordinator"]["attrs_sample"]
    return {"t_out": a["Outdoor air temp.(R1T)"], "lwt": a["Leaving water temp. before BUH (R1T)"],
            "attrs": a, "cop": DIAG["coordinator"]["cop_cross_check"]["cop_used"]}


def test_the_reporters_file_is_what_the_issue_describes():
    live = _live()
    assert DIAG["entry"]["data"]["model"] == "erga08evh7"
    assert DIAG["coordinator"]["power_meter"]["reason"] == "not_configured"
    assert (live["t_out"], live["lwt"]) == (6.5, 26.6)
    ent = {k.split(":", 1)[1]: v for k, v in DIAG["entities"].items()}
    old = ent["cop_vs_datasheet_pct"]["attributes"]
    # what v1.36.1 showed: carried to W26.6 with Carnot, "critical"
    assert old["cop_datasheet_live"] == 5.29 and old["band"] == "critical"
    assert ent["electrical_power_estimated"]["attributes"]["source"] == "espaltherma_v2_stats"


def test_the_reference_holds_the_lowest_published_lwt():
    live = _live()
    ref = datasheet_cop_at(POINTS, live["t_out"], live["lwt"])
    assert ref["lwt_ref"] == 35.0
    # A-7/W35 2.8 and A7/W35 4.6: about 4.5 at 6.5 C, not 5.29
    assert ref["cop"] == pytest.approx(4.5, abs=0.05)
    assert (live["cop"] - ref["cop"]) / ref["cop"] * 100 > -35   # was -42.9
    # above the published range Carnot still carries it down
    assert datasheet_cop_at(POINTS, 7.0, 60.0)["cop"] < datasheet_cop_at(POINTS, 7.0, 55.0)["cop"]


def test_the_defrost_dip_comes_from_the_daikin_a2_points():
    with_a2 = [p for m, v in BUNDLED.items() if m.startswith(("epra", "erla", "erra", "ebla"))
               for p in v.get("points") or [] if p["t_out"] == 2]
    assert with_a2                                       # the calibration set exists
    assert defrost_dip_factor(2.0, POINTS) == pytest.approx(1 - DEFROST_DIP)
    assert defrost_dip_factor(-7.0, POINTS) == defrost_dip_factor(7.0, POINTS) == 1.0
    assert defrost_dip_factor(-2.5, POINTS) == pytest.approx(1 - DEFROST_DIP * 0.5)
    assert defrost_dip_factor(4.5, POINTS) == pytest.approx(1 - DEFROST_DIP * 0.5)
    # a datasheet with A2 already carries the dip
    assert defrost_dip_factor(2.0, BUNDLED["epra12eav3"]["points"]) == 1.0
    assert defrost_dip_factor(2.0, [{"t_out": "x"}, {}]) == pytest.approx(1 - DEFROST_DIP)


def test_why_a_cop_is_not_judged():
    assert datasheet_not_judged("espaltherma_heat_output", "espaltherma_v2_stats", 1.54, 8.0) == "power_estimated"
    assert datasheet_not_judged("computed_inverter_estimated_v1", "inverter_estimated_v1", 5.0, 8.0) == "power_estimated"
    assert datasheet_not_judged("computed_power_meter", "power_meter", 1.54, 8.0) == "low_output"
    assert datasheet_not_judged("cop_sensor", "none", 1.54, 8.0) == "low_output"
    assert datasheet_not_judged("computed_power_meter", "power_meter", 3.0, 8.0) is None
    assert datasheet_not_judged("computed_power_meter", "power_meter", None, 8.0) is None
    assert datasheet_not_judged("computed_power_meter", "power_meter", 1.0, None) is None


async def test_the_reporters_tick_is_shown_but_never_alerts():
    live = _live()
    c = _coord()
    c.entry.data = {"model": "erga08evh7"}
    c._datasheet_merged = BUNDLED
    await c._refresh_datasheet_state(now=1000.0, lwt_now=live["lwt"], t_out=live["t_out"], cop_meas=live["cop"])
    out = c._datasheet_cache
    snap = SimpleNamespace(
        attrs=live["attrs"], cop=live["cop"], cop_source="espaltherma_heat_output",
        electrical_power_source="espaltherma_v2_stats", datasheet=out["datasheet"],
        cop_vs_datasheet_pct=out["cop_vs_datasheet_pct"], state="running", mode="heating",
        datasheet_model="erga08evh7", cop_normalized_a7w35=out["cop_normalized_a7w35"],
        cop_datasheet_ref={"cop_datasheet_live": out["cop_datasheet_live"], "lwt_ref": out["lwt_ref"],
                           "defrost_dip": out["defrost_dip"]},
    )
    flow = build_compat_view(live["attrs"]).get("Flow sensor (l/min)")
    assert flow == 6.5
    reason = c._datasheet_not_judged(snap)
    assert reason == "power_estimated"
    snap.cop_datasheet_ref["not_judged"] = reason
    attrs = _attrs_cop_vs_datasheet_pct(snap, c)
    assert attrs["band"] == "power_estimated" and attrs["not_judged"] == "power_estimated"
    assert attrs["reference_lwt_c"] == 35.0 and attrs["cop_datasheet_live"] == pytest.approx(4.5, abs=0.05)
    # with a meter it is the unit's low output that keeps it unjudged
    snap.electrical_power_source, snap.cop_source = "power_meter", "computed_power_meter"
    assert c._datasheet_not_judged(snap) == "low_output"
    # no value: nothing to judge
    snap.cop_vs_datasheet_pct = None
    assert c._datasheet_not_judged(snap) is None
    # above the datasheet is never hidden
    snap.cop_vs_datasheet_pct = 5.0
    snap.cop_datasheet_ref["not_judged"] = "power_estimated"
    assert _attrs_cop_vs_datasheet_pct(snap, c)["band"] == "on_spec"
