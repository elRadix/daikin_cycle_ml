"""Instantaneous split-meter evidence for display, not energy or control."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial
import math
from typing import Any

from homeassistant.const import UnitOfPower
from homeassistant.core import State
from homeassistant.util.unit_conversion import PowerConverter

from .const import UPDATE_INTERVAL_SECONDS

_TTL = 4 * UPDATE_INTERVAL_SECONDS
IDLE_OFFSET_W = 10.0


def idle_zero(watts: float) -> float:
    """#1568: a power meter without load often reads a little below zero."""
    return 0.0 if -IDLE_OFFSET_W <= watts < 0 else watts


def backup_zero(watts: float, *, off: bool = False) -> float:
    """#1570: any value below zero is no load while the heat pump reports the
    backup heater off. Otherwise only the idle offset is: a larger one can be
    a clamp mounted the wrong way round."""
    return 0.0 if off and math.isfinite(watts) and watts < 0 else idle_zero(watts)


@dataclass(frozen=True)
class SplitPowerDisplay:
    """A missing leg is distinct from a measured zero."""

    primary_w: float | None
    backup_w: float | None
    total_w: float | None
    total_until: float | None
    cop: float | None
    cop_until: float | None
    cop_scope: str | None

    def payload(self) -> dict[str, Any]:
        scope = (
            "split_complete" if self.total_w is not None
            else "primary_only" if self.primary_w is not None
            else "backup_only" if self.backup_w is not None else "unknown"
        )
        return {
            "scope": scope, "primary_w": self.primary_w, "backup_w": self.backup_w,
            "total_w": self.total_w, "total_until": self.total_until,
            "cop": self.cop, "cop_until": self.cop_until, "cop_scope": self.cop_scope,
        }


def _reported_at(state: State | None, now: float) -> float | None:
    report = getattr(state, "last_reported", None)
    if not isinstance(report, datetime):
        return None
    ts = report.timestamp()
    return ts if ts > 0 and 0 <= now - ts <= _TTL else None


def _meter(state: State | None, now: float, zero: Callable[[float], float] = idle_zero) -> tuple[float, float] | None:
    ts = _reported_at(state, now)
    if state is None or ts is None:
        return None
    unit = state.attributes.get("unit_of_measurement")
    if state.attributes.get("device_class") not in (None, "power") or (
        not isinstance(unit, str) or unit not in PowerConverter.VALID_UNITS
    ):
        return None
    try:
        watts = zero(PowerConverter.convert(float(state.state), unit, UnitOfPower.WATT))
    except (ValueError, TypeError, OverflowError):
        return None
    return (watts, ts) if math.isfinite(watts) and watts >= 0 else None


def _matches(state: State, value: float) -> bool:
    try:
        return float(state.state) == value
    except (ValueError, TypeError, OverflowError):
        return False


def observe(
    *, now: float, primary: State | None, backup: State | None,
    external: State | None = None, external_report: float = 0,
    cop: float | None = None, cop_source: str = "none",
    computed_watts: float | None = None, computed_source: str = "none",
    source_report: float = 0, same_tick: bool = False, backup_off: bool = False,
) -> SplitPowerDisplay:
    """Qualify two exact distinct State receipts and any synchronous live COP."""
    p = _meter(primary, now)
    b = None if primary is not None and backup is not None and primary.entity_id == backup.entity_id else _meter(
        backup, now, partial(backup_zero, off=backup_off))
    total: float | None = None
    total_until: float | None = None
    if p is not None and b is not None and math.isfinite(p[0] + b[0]):
        total, total_until = p[0] + b[0], min(p[1], b[1]) + _TTL
    qualified_cop: float | None = None
    cop_until: float | None = None
    cop_scope: str | None = None
    if cop is not None and math.isfinite(cop) and cop > 0:
        if cop_source == "cop_sensor" and external is not None:
            ts = _reported_at(external, now)
            if ts is not None and ts == external_report and _matches(external, cop):
                qualified_cop, cop_until, cop_scope = cop, ts + _TTL, "external"
        elif (same_tick and total is not None and total > 0 and total_until is not None
                and computed_watts == total and computed_source == "power_meter"
                and cop_source in ("computed_power_meter", "espaltherma_heat_output")
                and source_report > 0 and 0 <= now - source_report <= _TTL):
            qualified_cop, cop_until, cop_scope = cop, min(total_until, source_report + _TTL), "paired_total"
    return SplitPowerDisplay(p[0] if p is not None else None, b[0] if b is not None else None,
                             total, total_until, qualified_cop, cop_until, cop_scope)
