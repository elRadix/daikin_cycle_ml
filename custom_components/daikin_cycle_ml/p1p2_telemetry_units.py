"""HA display-unit normalization for read-only P1/P2 telemetry."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.util.unit_conversion import (
    PowerConverter,
    TemperatureConverter,
    VolumeFlowRateConverter,
)

from .engine.p1p2 import ROLE_BY_KEY

_CONVERTERS = {"°C": TemperatureConverter, "W": PowerConverter, "L/min": VolumeFlowRateConverter}


def targets(mapping: Mapping[str, str]) -> dict[str, set[str]]:
    """Canonical measured quantities for each mapped telemetry entity."""
    out: dict[str, set[str]] = {}
    for key, eid in mapping.items():
        role = ROLE_BY_KEY.get(key)
        if role is not None and role.unit in _CONVERTERS:
            out.setdefault(eid, set()).add(role.unit)
    return out


def value(state: Any, expected: set[str]) -> Any:
    """Use the units from the same HA State; keep legacy unitless telemetry."""
    if state is None:
        return None
    raw = state.state
    unit = state.attributes.get("unit_of_measurement")
    if not expected or not unit or raw in (None, "unknown", "unavailable", ""):
        return raw
    if len(expected) != 1 or not isinstance(unit, str):
        return "invalid unit"
    want = next(iter(expected))
    unit = unit.strip()
    if want == "L/min" and unit == "l/min":
        unit = want
    converter = _CONVERTERS[want]
    if unit not in converter.VALID_UNITS:
        return "invalid unit"
    if unit == want:
        return raw
    try:
        return converter.convert(float(raw), unit, want)
    except (ValueError, TypeError, OverflowError):
        return raw
