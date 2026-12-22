"""Hybrid cost advice may only use observed outdoor temperatures."""
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import hybrid_cost_tracker as ht
from custom_components.daikin_cycle_ml.boiler_meter import BoilerMeter


def _live(bands, outdoor, setting=4):
    c = SimpleNamespace(
        data=SimpleNamespace(is_hybrid=True),
        energy_setup={"lines": {"import_price": {"number": .30}}},
        options={"gas_price_kwh": .10},
        _expect_models={"cop": bands}, _p1p2_fields={"C-03": {"value": setting}},
        _outdoor_now=lambda: outdoor,
    )
    c.boiler_meter = BoilerMeter.__new__(BoilerMeter)
    c.boiler_meter.coordinator = c
    # These synthetic prices test the raw weather-support calculation, not
    # published monetary proof. Model HA's configuration without inventing
    # denomination evidence for either unconfirmed fixed rate.
    hass = SimpleNamespace(states={}, config=SimpleNamespace(currency="EUR"))
    result = ht.live(hass, c)
    assert result is not None
    assert result["currency"] is None and result["advice"]["currency"] is None
    return result


@pytest.mark.parametrize(("bands", "outdoor"), [
    ({"10": {"cop": 4}}, -10),
    ({"-10": {"cop": 2}, "10": {"cop": 4}}, 0),
    ({"0": {"cop": 2, "src": "rated"}, "2": {"cop": 4, "src": "rated"}}, 2),
    ({}, 2), ({"0": {"cop": 2}, "2": {"cop": 4}}, None),
])
def test_unobserved_weather_cannot_give_a_switch_action(bands, outdoor):
    result = _live(bands, outdoor)
    assert result["cop"] is None
    assert result["advice"]["reason"] is not None
    assert all(result["advice"][key] is None for key in ("always", "action", "t_switch"))


def test_adjacent_measured_bands_allow_a_supported_crossing():
    result = _live({"0": {"cop": 2, "src": "meter"}, "2": {"cop": 4, "src": "hourly"}}, 2)
    assert result["cop"] == 3.0
    assert result["advice"]["t_switch"] == 2.0
    assert result["advice"]["action"] == "lower"
    assert result["advice"]["support_c"] == [1, 3]


@pytest.mark.parametrize("cop", [2, 4])
def test_local_cost_is_useful_without_an_all_weather_decision(cop):
    single = _live({"0": {"cop": cop}}, 0.5)
    assert single["cop"] == cop
    out = _live({"0": {"cop": cop}, "2": {"cop": cop}}, 2)
    assert out["cheaper"] is not None
    assert out["advice"]["always"] is None and out["advice"]["action"] is None


def test_full_scan_measurements_can_still_support_an_always_verdict():
    result = _live({str(t): {"cop": 4} for t in range(-26, 22, 2)}, 2)
    assert result["advice"]["always"] == "heat_pump"
    assert result["advice"]["action"] == "lowest"


def test_invalid_bands_and_outer_bin_edge_do_not_expand_switch_support():
    result = _live({"0": {"cop": 2}, "2": {"cop": 4}, "4": {"cop": 99},
                    "nan": {"cop": 4}, "8": False, "x": {"cop": 3}}, 3.5)
    assert result["cop"] == 4
    assert result["advice"]["action"] is None


def test_reversing_cost_curve_does_not_offer_one_switch_over():
    # COP in adjacent bands centred at 1, 3, 5 and 7 °C; break-even is 2.7.
    # A cold win at 1 °C followed by a loss at 3 °C cannot be a threshold.
    result = _live({str(t): {"cop": cop, "src": "meter"} for t, cop in
                    zip((0, 2, 4, 6), (3.4, 2.2, 3.6, 4.0), strict=True)}, 3.0, setting=6)
    assert result["cheaper"] == "boiler"
    assert result["advice"]["support_c"] == [1, 7]
    assert result["advice"]["reason"] == "non_monotonic_cost"
    assert all(result["advice"][key] is None for key in ("always", "action", "t_switch"))
