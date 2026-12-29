"""Experimental curve-residual correlation. Never native control evidence."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from math import isfinite
from statistics import median

AGE = 120.0
WINDOW = 300.0
SKEW = 30.0
TOLERANCE = 0.3
COUNT = 3


@dataclass(frozen=True, slots=True)
class Curve:
    cold_out: float
    mild_out: float
    cold_water: float
    mild_water: float
    minimum_water: float
    maximum_water: float

    def valid(self) -> bool:
        return (all(isfinite(v) for v in (self.cold_out, self.mild_out, self.cold_water, self.mild_water,
                                        self.minimum_water, self.maximum_water))
                and -40 <= self.cold_out < self.mild_out <= 40
                and 10 <= self.minimum_water < self.maximum_water <= 80
                and self.minimum_water <= self.mild_water < self.cold_water <= self.maximum_water)

    def residual(self, outdoor: float, water: float) -> float | None:
        if (not self.valid() or not all(isfinite(v) for v in (outdoor, water))
                or not self.cold_out + 1 < outdoor < self.mild_out - 1
                or not self.minimum_water + 1 < water < self.maximum_water - 1):
            return None
        base = self.cold_water + ((self.mild_water - self.cold_water)
                                 * (outdoor - self.cold_out) / (self.mild_out - self.cold_out))
        if not self.minimum_water + 1 < base < self.maximum_water - 1:
            return None
        return water - base


@dataclass(frozen=True, slots=True)
class Sample:
    """The two local source reports, not the age of an unrelated MQTT peer."""

    at: float
    outdoor_at: float
    water_at: float
    outdoor: float
    water: float
    offset: float
    curve: Curve
    clear: bool = True

    def residual(self) -> float | None:
        if (not self.clear or not all(isfinite(v) for v in (self.at, self.outdoor_at, self.water_at, self.offset))
                or not 0 <= self.at - self.outdoor_at <= AGE or not 0 <= self.at - self.water_at <= AGE
                or abs(self.outdoor_at - self.water_at) > SKEW):
            return None
        return self.curve.residual(self.outdoor, self.water)


def evaluate(before: tuple[Sample, ...], after: tuple[Sample, ...], changed: float) -> str:
    """Three distinct reports either side of one visible ±1 K offset transition.

    A correlated result is explicitly NOT causal evidence, including when a
    user-entered curve was stable: a physical curve change may be unobserved.
    No result here may qualify, acknowledge or restore an actuator.
    """
    if len(before) != COUNT or len(after) != COUNT or not isfinite(changed):
        return "unconfirmed"
    first, last = before[0], after[0]
    chain = (*before, *after)
    if (abs(last.offset - first.offset) != 1 or any(s.curve != first.curve for s in chain)
            or any(s.offset != first.offset for s in before) or any(s.offset != last.offset for s in after)
            or any(not changed - WINDOW <= min(s.outdoor_at, s.water_at) <= max(s.outdoor_at, s.water_at) <= changed
                   or s.at > changed for s in before)
            or any(not changed < min(s.outdoor_at, s.water_at) <= max(s.outdoor_at, s.water_at) <= changed + WINDOW
                   or s.at > changed + WINDOW for s in after)
            or any(a.outdoor_at >= b.outdoor_at or a.water_at >= b.water_at for a, b in pairwise(chain))):
        return "unconfirmed"
    residuals: list[float] = []
    for sample in chain:
        value = sample.residual()
        if value is None:
            return "unconfirmed"
        residuals.append(value)
    old, new = residuals[:COUNT], residuals[COUNT:]
    # Compare each report as well as medians and the step. Never let a noisy
    # average, nonzero baseline or wrong final value pass a tolerance test.
    if (any(abs(value - first.offset) > TOLERANCE + 1e-9 for value in old)
            or any(abs(value - last.offset) > TOLERANCE + 1e-9 for value in new)
            or max(old) - min(old) > TOLERANCE + 1e-9 or max(new) - min(new) > TOLERANCE + 1e-9
            or abs(median(new) - median(old) - (last.offset - first.offset)) > TOLERANCE + 1e-9):
        return "unconfirmed"
    return "correlated"


class Monitor:
    """Bounded in-memory passive observer; restart and missing reports break windows."""

    def __init__(self) -> None:
        self.before: tuple[Sample, ...] = ()
        self.after: tuple[Sample, ...] = ()
        self.changed: float | None = None
        self.offset: float | None = None
        self.correlated = 0
        self.unconfirmed = 0
        self.status = "waiting"

    def reset(self) -> None:
        if self.changed is not None:
            self.unconfirmed += 1
        self.before = self.after = ()
        self.changed = self.offset = None
        self.status = "unconfirmed"

    def feed(self, sample: Sample | str, changed_at: float) -> None:
        """A text instead of a sample is the reason why this moment does not count."""
        reading = None if isinstance(sample, str) else sample.residual()
        if isinstance(sample, str) or reading is None:
            self.reset()
            self.status = sample if isinstance(sample, str) else "limits"
            return
        if self.offset is None:
            self.status = "waiting"
        if self.offset is not None and sample.offset != self.offset:
            if self.changed is not None:
                self.reset()  # a second transition cannot finish the first
            self.after = ()
            self.changed = changed_at
            self.status = "waiting"
        self.offset = sample.offset
        change = self.changed
        if change is not None:
            if sample.at > change + WINDOW or not isfinite(change):
                self.reset()
                return
            if min(sample.outdoor_at, sample.water_at) <= change:
                return  # still waiting for the first genuinely subsequent report
            if not self.after and self.before and abs(reading - self.before[-1].offset) <= TOLERANCE + 1e-9:
                return  # the unit still shows the old setpoint; the window above bounds this wait
            if self.after and (sample.outdoor_at <= self.after[-1].outdoor_at or sample.water_at <= self.after[-1].water_at):
                return
            self.after = (*self.after, sample)
            if len(self.after) == COUNT:
                self.status = evaluate(self.before, self.after, change)
                self.correlated += int(self.status == "correlated")
                self.unconfirmed += int(self.status != "correlated")
                self.before, self.after, self.changed = self.after, (), None
            return
        if self.before and (sample.outdoor_at <= self.before[-1].outdoor_at or sample.water_at <= self.before[-1].water_at):
            return
        self.before = (*self.before[-COUNT + 1:], sample)
