"""#1173: an in-band ΔT must never corroborate water flow by itself."""

from __future__ import annotations

import shutil

import pytest

from tests.test_efficiency_min_flow_dt import _live
from tests.test_efficiency_native_card import _run, _text

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


@pytest.mark.parametrize(("lang", "band_text"), [
    ("en", "within the comparison band"),
    ("nl", "binnen het vergelijkingsbereik"),
    ("fr", "dans la plage de comparaison"),
    ("it", "nella fascia di confronto"),
])
def test_in_band_temperature_is_informational_and_flow_warnings_are_independent(lang, band_text):
    result = _run({
        "observed": _live(6, 25, 3.44, None, lang),
        "unknown": _live("unknown", None, 3.44, None, lang),
        "zero": _live(0, 0, 3.44, 7, lang),
        "below_min": _live(1.49, 6.5, 3.28, 7, lang),
    })["cases"]
    for name, flow_verdict in {
        "observed": ["info", "h_observed"],
        "unknown": ["info", "h_no_sensor"],
        "zero": ["bad", "h_no_flow"],
        "below_min": ["bad", "h_below_min"],
    }.items():
        row = result[name]
        assert row["v"]["water"] == ["info", "w_dt_in_band"], name
        assert row["v"]["hydraulics"] == flow_verdict, name
        assert band_text in _text(row["html"]["live"]), name
        assert row["html"]["advice"].count('data-dx="no_flow"') == int(flow_verdict[0] == "bad"), name
