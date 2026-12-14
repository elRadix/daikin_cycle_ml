"""#696: anchor confidence and the weather-span gates of the two-point curve
count only the days that enter the fit. Base: prod-1's real heating days
below 9 °C (the warm anchor +15 °C is extrapolated); the added days are the
issue's synthetic cases."""
from __future__ import annotations

from typing import Any

from custom_components.daikin_cycle_ml import curve_advice as ca
from custom_components.daikin_cycle_ml.engine import curve_2pt as c2
from tests.test_660_curve_2pt import _rows

KW = {"house": None, "target_c": 21.9, "heating_system": "fan_coils"}


def _base() -> list[dict[str, float]]:
    return [p for p in ca.points(_rows()) if p["t_out"] < 9]


def _day(t_out: float, q_meas: float | None) -> dict[str, float]:
    """A day like prod-1's (21.9 °C inside, 30 °C water, ΔT 3 K)."""
    p = {"t_out": t_out, "t_in": 21.9, "lwt": 30.0, "dt": 3.0}
    if q_meas is not None:
        p["q_meas"] = q_meas
    return p


def _same(a: dict[str, Any], b: dict[str, Any]) -> None:
    for k in ("fit", "table", "low_lwt_c", "high_lwt_c", "confidence", "delta_per_5k"):
        assert a[k] == b[k], k


def test_zero_output_days_do_not_make_the_warm_anchor_measured() -> None:
    base = c2.advise(_base(), **KW)
    assert base["reason_unknown"] is None and base["confidence"]["high"] == "extrapolated"
    noisy = c2.advise(_base() + [_day(t, None) for t in (14.0, 15.0, 16.0)], **KW)
    _same(noisy, base)                                   # was "measured" before #696
    assert noisy["days"] == base["days"] + 3 and noisy["fit_days"] == base["fit_days"]


def test_eligible_near_anchor_days_can_make_it_measured() -> None:
    r = c2.advise(_base() + [_day(t, 1.0) for t in (13.5, 15.0, 16.0)], **KW)
    assert r["reason_unknown"] is None and r["confidence"]["high"] == "measured"
    assert r["fit_days"] == r["days"] - 1                # the one real day without heat output stays out


def test_excluded_extremes_neither_widen_the_span_nor_change_confidence() -> None:
    extremes = [_day(t, None) for t in (-15.0, -14.0, -13.0, 20.0, 21.0, 22.0)]
    base = c2.advise(_base(), **KW)
    _same(c2.advise(_base() + extremes, **KW), base)     # -10 °C stays extrapolated too
    narrow = [p for p in _base() if 3.0 <= p["t_out"] < 8.0]
    assert max(p["t_out"] for p in narrow) - min(p["t_out"] for p in narrow) < c2.MIN_SPAN
    r = c2.advise(narrow + extremes, **KW)
    assert r["days"] == len(narrow) + 6 and r["reason_unknown"] == "few_days" and "fit" not in r
