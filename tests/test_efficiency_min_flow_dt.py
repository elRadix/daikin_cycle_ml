"""#1173: a ΔT observation is neither a hydraulic fault nor a pump instruction."""

from __future__ import annotations

import shutil

import pytest

from tests.test_efficiency_native_card import _case, _run, _set, _text

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _live(
    kw: float | str, flow: float | None, dt: float | None, min_flow: float | None, lang: str = "en",
) -> dict:
    case = _set(
        _case(lang, history={}),
        "thermal_power_live",
        input_dt_k=dt,
        input_flow_lmin=flow,
        state=str(kw),
    )
    case["config"] = {"target_dt": 5, **({"min_flow": min_flow} if min_flow is not None else {})}
    return case


def test_delta_t_is_neutral_without_independent_flow_evidence():
    out = _run({
        "2kw_unknown_min": _live(2, 15, 1.91, None),
        "2kw_configured_min": _live(2, 15, 1.91, 11),
        "665_at_min_flow": _live(2.96, 15, 2.9, 11),
        "665_no_min_flow": _live(2.96, 15, 2.9, None),
        "665_target_above_min": _live(6, 25, 2.9, 11),
        "target_at_min": _live(4.186 * 5 * 11 / 60, 35, 1.57, 11),
        "unknown_power": _live("unknown", 15, 1.91, 11),
        "unknown_flow": _live(2, None, 1.91, 11),
        "unusable_dt": _live(2, 15, None, None),
        "high_delta_t": _live(6, 8, 10.75, None),
    })["cases"]
    for name in ("2kw_configured_min", "665_at_min_flow", "target_at_min"):
        assert out[name]["v"]["water"] == ["info", "w_dt_flow_limit"]
    for name in ("2kw_unknown_min", "665_no_min_flow", "665_target_above_min", "unknown_power", "unknown_flow"):
        assert out[name]["v"]["water"] == ["info", "w_dt_low"]
    assert out["unusable_dt"]["v"]["water"] == ["info", "w_no_dt"]
    assert out["high_delta_t"]["v"]["water"] == ["info", "w_dt_high"]
    for name, result in out.items():
        expected = "h_no_sensor" if name == "unknown_flow" else "h_observed"
        assert result["v"]["hydraulics"] == ["info", expected]
        for tab in result["html"].values():
            assert 'data-dx="flow_high"' not in tab
            assert 'data-dx="flow_low"' not in tab


def test_independent_zero_and_below_minimum_warnings_remain():
    out = _run({
        "zero": _live(2, 0, 1.91, 11),
        "negative": _live(2, -1, 1.91, 11),
        "below_min": _live(2, 10, 1.91, 11),
        "dhw": _set(_live(2, 10, 1.91, 11), "current_cycle", state="dhw"),
        "defrost": _set(_live(2, 10, 1.91, 11), "defrost_active", state="on"),
        "cooling": _set(_live(2, 10, 1.91, 11), "current_cycle", state="cooling"),
    })["cases"]
    assert out["zero"]["v"]["hydraulics"] == ["bad", "h_no_flow"]
    assert out["below_min"]["v"]["hydraulics"] == ["bad", "h_below_min"]
    assert out["negative"]["v"]["hydraulics"] == ["info", "h_no_sensor"]
    # A hot-water run says so (#1564). It is still not judged against the heating minimum.
    assert out["dhw"]["v"]["hydraulics"] == ["info", "h_dhw"]
    for name in ("defrost", "cooling"):
        assert out[name]["v"]["hydraulics"] == ["info", "h_observed"]
    for name in ("zero", "below_min"):
        assert any('data-dx="no_flow"' in tab for tab in out[name]["html"].values())


@pytest.mark.parametrize(("lang", "low_load", "configured_min"), [
    ("en", "normal at low heating output", "configured minimum"),
    ("nl", "laag verwarmingsvermogen", "ingestelde minimum"),
    ("fr", "normal à faible puissance", "minimum configuré"),
    ("it", "normale a bassa potenza", "minimo impostato"),
])
def test_localized_read_only_guidance(lang, low_load, configured_min):
    out = _run({
        "unknown": _live(2, 15, 1.91, None, lang),
        "known": _live(2, 15, 1.91, 11, lang),
    })["cases"]
    assert low_load in _text(out["unknown"]["html"]["live"])
    assert configured_min in _text(out["known"]["html"]["live"])


@pytest.mark.parametrize("pump", ["automatic", "fixed", "maximum_only", None])
def test_control_capability_never_follows_from_an_isolated_sample(pump):
    cases = {}
    for name, kw, flow, dt, minimum in [
        ("modulation", 2, 15, 1.91, None), ("equal", 4.186 * 5 * 11 / 60, 35, 1.57, 11),
        ("below", 2.96, 15, 2.9, 11), ("above", 6, 25, 2.9, 11),
        ("sensor_noise", "unknown", 15, None, 11), ("direct", 2, 6.5, 1.6, 7),
    ]:
        cases[name] = _set(_live(kw, flow, dt, minimum), "hp_specs", pump_control=pump)
    for name, case in _run(cases)["cases"].items():
        assert case["v"]["water"][0] == "info"
        assert case["v"]["hydraulics"][1] == ("h_below_min" if name == "direct" else "h_observed")
        assert case["html"]["advice"].count('data-dx="no_flow"') == int(name == "direct")
        for tab in case["html"].values():
            assert 'data-dx="flow_high"' not in tab
            copy = _text(tab).lower()
            assert not any(action in copy for action in ("lower the pump speed", "raise the pump speed",
                                                         "reduce pump speed", "increase pump speed"))
