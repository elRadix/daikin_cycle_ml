"""Inactive evidence boundary for prospective daily-energy shadow scoring.

Inputs must come from an authoritative upstream verifier, never from defaults
or absence of report flags. This module neither estimates energy nor scores.
"""

from dataclasses import dataclass
import math
from typing import TypeAlias

Window: TypeAlias = tuple[float, float]
Windows: TypeAlias = tuple[Window, ...]


@dataclass(frozen=True)
class DayEvidence:
    bounds: Window | None = None
    finalised: bool | None = None
    classification: Windows | None = None  # all fully classified wall time
    heating: Windows | None = None         # complete subset; includes starts/tails
    electricity: Windows | None = None     # dedicated meter, matched to heating
    thermal: Windows | None = None         # independently measured attributable heat
    gas_absent: bool | None = None
    buh_absent: bool | None = None
    confounders_absent: bool | None = None
    continuous_configuration: bool | None = None
    configuration_epoch: str | None = None  # opaque revision, no entity identifier


def _valid(a: float, b: float) -> bool:
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
               for v in (a, b)) and a < b


def _canonical(windows: Windows | None, bounds: Window) -> Windows | None:
    if windows is None:
        return None
    merged: list[Window] = []
    lo, hi = bounds
    for a, b in windows:
        if not _valid(a, b) or a < lo or b > hi or (merged and a < merged[-1][1]):
            return None
        if merged and a == merged[-1][1]:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return tuple(merged)


def abstention(evidence: DayEvidence, *, local_bounds: Window,
               reference_epoch: str | None) -> str | None:
    """Return one deterministic reason, or None if safe to run existing checks.

    Calendar bounds are authoritative half-open UTC instants for the HA-local
    day; an exact match is required, not the same count of hours on another day.
    Accepted proof is necessary but does not publish or validate a weather fit.
    """
    if evidence.finalised is not True:
        return "day_not_verified_final"
    if (not _valid(*local_bounds) or evidence.bounds is None
            or not _valid(*evidence.bounds) or evidence.bounds != local_bounds):
        return "day_bounds_unverified"
    if evidence.gas_absent is not True:
        return "gas_absence_unverified"
    if evidence.buh_absent is not True:
        return "backup_heat_absence_unverified"
    if evidence.confounders_absent is not True:
        return "confounding_heat_unverified"
    if (evidence.continuous_configuration is not True
            or not isinstance(reference_epoch, str) or not reference_epoch.strip()
            or evidence.configuration_epoch != reference_epoch):
        return "configuration_continuity_unverified"
    if _canonical(evidence.classification, local_bounds) != (local_bounds,):
        return "incomplete_operating_coverage"
    heating = _canonical(evidence.heating, local_bounds)
    if heating is None:
        return "unverified_heating_windows"
    if not heating:
        return "no_observed_space_heating"
    if _canonical(evidence.electricity, local_bounds) != heating:
        return "incomplete_matched_meter_coverage"
    if _canonical(evidence.thermal, local_bounds) != heating:
        return "incomplete_matched_thermal_coverage"
    return None
