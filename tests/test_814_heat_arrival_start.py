"""Validate the starting heat state independently of any HVAC actions."""
from __future__ import annotations

import math

import pytest

from custom_components.daikin_cycle_ml.engine.heat_arrival_evidence import Trace
from custom_components.daikin_cycle_ml.engine.heat_arrival_start import arriving_heat_bounds

NOW = 100000.0


def _fit(history: Trace, **changes: float) -> tuple[float, float] | None:
    return arriving_heat_bounds(history, **{
        "at": NOW, "delay_h": 1.0, "max_output_kw": 8.0, "capacity_kwh_k": 8.0, **changes,
    })


@pytest.mark.parametrize("kw", [0.0, 5.0, 8.0])
def test_constant_history_contains_equilibrium(kw: float) -> None:
    result = _fit(Trace.from_rows([(ts, kw) for ts in range(78400, 100001, 120)]))
    assert result is not None
    lo, hi = result
    assert lo == pytest.approx(kw * -math.expm1(-6))
    assert hi == pytest.approx(lo + 8 * math.exp(-6))
    assert lo <= kw <= hi


def test_heat_keeps_arriving_after_shutdown() -> None:
    result = _fit(Trace.from_rows([(ts, 5.0 if ts < 96400 else 0.0)
                                   for ts in range(78400, 100001, 120)]))
    assert result is not None
    assert result[0] == pytest.approx(5 * math.exp(-1) * -math.expm1(-5))


@pytest.mark.parametrize("bad", [None, float("nan"), -1.0, 9.0])
def test_bad_recent_measurement_does_not_count_as_zero(bad: float | None) -> None:
    rows = [(ts, 0.0) for ts in range(78400, 99999, 120)]
    assert _fit(Trace.from_rows([*rows, (NOW, bad)])) is None


def test_stale_gap_and_insufficient_history() -> None:
    assert _fit(Trace.from_rows([])) is None
    assert _fit(Trace.from_rows([(NOW - 601, 0.0)])) is None
    assert _fit(Trace.from_rows([(NOW - 100, 0.0)])) is None
    # A bad observation before a sufficient clean suffix is irrelevant.
    assert _fit(Trace.from_rows([(0.0, None), *[(t, 0.0) for t in range(78400, 100001, 120)]])) is not None


@pytest.mark.parametrize("changes", [
    {"at": float("inf")}, {"delay_h": 0.0}, {"max_output_kw": 0.0}, {"capacity_kwh_k": 0.0},
])
def test_invalid_inputs(changes: dict[str, float]) -> None:
    assert _fit(Trace.from_rows([(NOW, 0.0)]), **changes) is None


def test_old_history_cannot_remove_uncertainty_beyond_cap() -> None:
    rows = [(t, 4.0) for t in range(0, 100001, 100)]
    assert _fit(Trace.from_rows(rows), delay_h=8.0, capacity_kwh_k=1.0) is None


def test_successive_replans_cannot_add_the_same_heat_pulse_twice():
    # One measured hour of 6 kW, then no delivery. Future reports must not
    # affect earlier replans. The residual follows a single exponential.
    samples = [(t, 6 if NOW-3600 <= t < NOW else 0)
               for t in range(int(NOW)-7*3600, int(NOW)+3601, 120)]
    full = Trace.from_rows(samples)
    for elapsed in (0, 120, 600, 1800, 3600):
        at = NOW + elapsed
        prefix = Trace.from_rows([(t, kw) for t, kw in samples if t <= at])
        expected = 6 * -math.expm1(-1) * math.exp(-elapsed / 3600)
        assert _fit(full, at=at) == _fit(prefix, at=at)
        assert _fit(prefix, at=at)[0] == pytest.approx(expected)
