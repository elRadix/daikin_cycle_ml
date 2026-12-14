"""Synthetic independently labeled active-heat outcomes; no HA or live effects."""

import math
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.planner_active_evidence import (
    Delivery,
    Endpoint,
    Origin,
    Result,
    compare,
)

T = 100_000.0
END = T + 1800


@pytest.fixture
def origin():
    return Origin(T, "underfloor", 20, T - 10, 4, T - 60, (-5, 10), .2, 4, .4, 2, (0, .1))


@pytest.fixture
def delivered():
    return tuple(Delivery(T + i * 300, T + (i + 1) * 300, 10, "measured_water_side", "clean_space_heat")
                 for i in range(6))


@pytest.fixture
def outcome():
    return Endpoint(END, 20, END + 10, 20.02)


@pytest.mark.parametrize("emitter,tau", [("underfloor", 2), ("radiators", 1), ("fan_coils", .5)])
def test_positive_heat_compares_same_trace_against_analytic_outcome(origin, delivered, emitter, tau):
    origin = replace(origin, emitter=emitter, tau_h=tau)
    # Independent constant-input Laplace solution with equilibrium and two exponential modes.
    a, b = .2 / 4, 1 / tau
    envelope_coeff = (10 - .05) / (4 * (b - a))
    equilibrium = 4 + (10 + .4) / .2
    measured = (equilibrium + (20 - equilibrium - envelope_coeff) * math.exp(-a / 2)
                + envelope_coeff * math.exp(-b / 2))
    score = compare(origin, delivered, Endpoint(END, measured, END + 10, measured))
    assert score.status == "scored"
    assert score.delayed_abs_k == pytest.approx(0, abs=1e-12)
    assert score.covered is True
    assert score.immediate_abs_k > .5


def test_partial_active_window_and_noncovering_bands(origin, delivered, outcome):
    idle = replace(delivered[0], kw=0, mode="verified_idle")
    score = compare(origin, (idle, *delivered[1:]), replace(outcome, c=30))
    assert score.status == "scored"
    assert score.covered is False
    assert compare(origin, tuple(replace(d, kw=0, mode="verified_idle") for d in delivered), outcome) == Result(
        "no_active_heat"
    )


@pytest.mark.parametrize("changes", [
    {"emitter": "unknown"}, {"emitter": "mixed"}, {"at": math.nan}, {"room_c": 0.0},
    {"room_at": T + 1}, {"room_at": T - 181}, {"weather_at": T + 1},
    {"weather_at": T - 10801}, {"weather_fit_c": (-70, 10)}, {"weather_fit_c": (10, 0)},
    {"outside_c": 11.0}, {"loss_kw_k": 0.0}, {"capacity_kwh_k": math.inf},
    {"gains_kw": -1.0}, {"tau_h": .4}, {"arriving_kw": (-1, 0)}, {"arriving_kw": (2, 1)},
])
def test_bad_issue_time_origins_abstain(origin, delivered, outcome, changes):
    assert compare(replace(origin, **changes), delivered, outcome) == Result("invalid_origin")


@pytest.mark.parametrize("changes", [
    {"source": "scheduled"}, {"source": "stale"}, {"source": "inferred"}, {"mode": "gas"},
    {"mode": "cofire"}, {"mode": "dhw"}, {"mode": "defrost"}, {"mode": "unknown"},
    {"mode": "verified_idle"}, {"start": T + 1}, {"start": T - 1}, {"end": T + 301}, {"end": T},
    {"kw": 0}, {"kw": -1}, {"kw": math.nan}, {"kw": True},
])
def test_no_assumption_about_delivery(origin, delivered, outcome, changes):
    assert compare(origin, (replace(delivered[0], **changes), *delivered[1:]), outcome) == Result(
        "no_verified_delivery"
    )


def test_truncated_overbound_or_missing_endpoints(origin, delivered, outcome):
    for series in ((), delivered[:-1], delivered * 11):
        assert compare(origin, series, outcome) == Result("no_verified_delivery")
    for reading in (None, replace(outcome, at=END - 181), replace(outcome, next_at=END + 181),
                    replace(outcome, next_at=END), replace(outcome, c=99), replace(outcome, next_c=math.nan)):
        assert compare(origin, delivered, reading) == Result("no_room_endpoint")
