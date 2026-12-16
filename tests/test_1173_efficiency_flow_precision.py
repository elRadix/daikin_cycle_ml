"""#1173: showing rounded flow must not contradict the exact threshold."""

from __future__ import annotations

import shutil

import pytest

from tests.test_efficiency_min_flow_dt import _live
from tests.test_efficiency_native_card import _run, _text

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


@pytest.mark.parametrize(("language", "visible_flow", "rounding_text"), [
    ("en", "6.98 l/min", "The values look equal when rounded."),
    ("nl", "6,98 l/min", "Afgerond lijken de waarden gelijk."),
    ("fr", "6,98 l/min", "Les valeurs paraissent égales après arrondi."),
    ("it", "6,98 l/min", "I valori sembrano uguali dopo l’arrotondamento."),
])
def test_below_configured_minimum_copy_distinguishes_close_readings(
    language, visible_flow, rounding_text,
):
    def sample(flow):
        return _live(4.186 * flow * 1.6 / 60, flow, 1.6, 7, language)

    cases = _run({
        "below": sample(6.98),
        "too_close_to_print": sample(6.998),
        "equal": sample(7),
        "above": sample(7.02),
    })["cases"]
    for name in ("below", "too_close_to_print"):
        assert cases[name]["v"]["hydraulics"] == ["bad", "h_below_min"]
        assert cases[name]["html"]["advice"].count('data-dx="no_flow"') == 1
    for tab in ("live", "advice"):
        assert visible_flow in _text(cases["below"]["html"][tab])
        assert rounding_text in _text(cases["too_close_to_print"]["html"][tab])
    for name in ("equal", "above"):
        assert cases[name]["v"]["hydraulics"] == ["info", "h_observed"]
        assert 'data-dx="no_flow"' not in cases[name]["html"]["advice"]
