"""Experimental, bounded continuous COP predictor; not wired into runtime."""
from __future__ import annotations

import math
from dataclasses import dataclass
from collections.abc import Sequence

Context = tuple[float, float, float]  # outdoor °C, lagged leaving-water °C, lagged electric kW
Observation = tuple[Context, float]
MIN_TRAIN = 24
MAX_TRAIN = 512
SCALE = (5.0, 5.0, 1.0)
BOUNDS = ((-35.0, 45.0), (12.0, 80.0), (0.05, 12.0))


def valid(x: Context, cop: float | None = None) -> bool:
    return all(lo <= v <= hi for v, (lo, hi) in zip(x, BOUNDS, strict=True)) and (
        cop is None or 1.0 <= cop <= 8.0)


@dataclass(frozen=True)
class ContextCOP:
    centre: Context
    ranges: tuple[tuple[float, float], ...]
    offset: float
    slopes: tuple[float, ...]

    def predict(self, x: Context | None) -> float | None:
        if x is None or not valid(x) or not all(lo <= v <= hi for v, (lo, hi) in zip(x, self.ranges, strict=True)):
            return None
        return min(8.0, max(1.0, self.offset + sum(
            b * (v - c) / s for b, v, c, s in zip(self.slopes, x, self.centre, SCALE, strict=True))))


def fit(rows: Sequence[Observation]) -> ContextCOP | None:
    data = [(x, y) for x, y in rows[-MAX_TRAIN:] if valid(x, y)]
    n = len(data)
    if n < MIN_TRAIN:
        return None
    cols = list(zip(*(x for x, _ in data), strict=True))
    centre = tuple(sum(col) / n for col in cols)
    ranges = tuple((min(col), max(col)) for col in cols)
    if ranges[0][1] - ranges[0][0] < 2:
        return None
    vectors = [[(v - c) / s for v, c, s in zip(x, centre, SCALE, strict=True)] for x, _ in data]
    offset = sum(y for _, y in data) / n
    residual = [y - offset for _, y in data]
    slopes = [0.0] * 3
    # Fixed-pass ridge coordinate descent; no data-selected settings.
    for _ in range(40):
        for j in range(3):
            col = [x[j] for x in vectors]
            den = sum(v * v for v in col)
            change = (sum(r * v for r, v in zip(residual, col, strict=True)) - slopes[j]) / (den + 1)
            slopes[j] += change
            residual = [r - change * v for r, v in zip(residual, col, strict=True)]
    return ContextCOP((centre[0], centre[1], centre[2]), ranges, offset, tuple(slopes))


def interval_radius(errors: Sequence[float]) -> float | None:
    """Conservative split-calibration absolute radius, nominal 90%."""
    n = len(errors)
    rank = math.ceil((n + 1) * 0.9)
    return sorted(abs(error) for error in errors)[rank - 1] if n >= 12 else None


@dataclass(frozen=True)
class WeatherCOP:
    """Fixed 3 K triangular smoother; no extrapolation or context fallback."""

    rows: tuple[tuple[float, float], ...]

    def predict(self, outdoor: float | None) -> float | None:
        if outdoor is None or not self.rows[0][0] <= outdoor <= self.rows[-1][0]:
            return None
        neighbors = [(1 - abs(t - outdoor) / 3, y) for t, y in self.rows if abs(t - outdoor) < 3]
        if len(neighbors) < 8:
            return None
        return sum(w * y for w, y in neighbors) / sum(w for w, _ in neighbors)


def fit_weather(rows: Sequence[tuple[float, float]]) -> WeatherCOP | None:
    data = tuple(sorted((t, y) for t, y in rows[-MAX_TRAIN:] if -35 <= t <= 45 and 1 <= y <= 8))
    if len(data) < MIN_TRAIN or data[-1][0] - data[0][0] < 2:
        return None
    return WeatherCOP(data)
