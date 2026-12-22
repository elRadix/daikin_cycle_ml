"""Conservative stopped-water-loop evidence for daily backup runtime only."""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from ..const import (
    ATTR_3WAY_VALVE,
    ATTR_BOILER_DHW_DEMAND,
    ATTR_BOILER_OPERATION_DEMAND,
    ATTR_BUH_STEP1,
    ATTR_BUH_STEP2,
    ATTR_DEFROST_OPERATION,
    ATTR_FLOW_SENSOR,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    ATTR_WATER_PUMP_OPERATION,
)

# Scope is the exact indoor nameplate/telemetry contract exercised in HA.
# Do not generalize from related indoor families, outdoor models, or R2T aliases.
_INLINE_MODEL = "ETVX12S23EJ6V"
_NAMEPLATES = ("Unit model", "Unit Model", "Indoor Unit Model", "Indoor unit model")
_PROTECTION = (
    ATTR_3WAY_VALVE,
    ATTR_BOILER_DHW_DEMAND,
    ATTR_BOILER_OPERATION_DEMAND,
    ATTR_DEFROST_OPERATION,
    "BSH",
    "Freeze Protection",
    "Freeze Protection for water piping",
    "Powerful DHW Operation. ON/OFF",
)


def _off(value: object) -> bool:
    return value is False or isinstance(value, str) and value.strip().casefold() == "off"


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _identified(raw: Mapping[str, object]) -> bool:
    nameplates = [raw[key] for key in _NAMEPLATES if key in raw]
    return bool(nameplates) and all(
        isinstance(value, str) and value.strip().upper() == _INLINE_MODEL for value in nameplates
    ) and not any("HPSU" in key.upper() or "AFTER BUFFER" in key.upper() for key in raw)


@dataclass
class StoppedLoop:
    """Track only contiguous selected composite reports; no control inference."""

    source: str = ""
    previous_report: float = 0.0
    circulated: bool = False
    previous_stopped: bool = False
    previous_may_have_heated: bool = False
    skip_runtime: bool = False

    def reset(self) -> None:
        self.source = ""
        self.previous_report = 0.0
        self.circulated = False
        self.previous_stopped = False
        self.previous_may_have_heated = False
        self.skip_runtime = False

    def observe(
        self, source: str, raw: Mapping[str, object], *, reported: float, now: float, ttl: float,
    ) -> bool:
        """Return True when the configured sample describes a stopped loop."""
        if not (0 < reported and 0 <= now - reported <= ttl and _identified(raw)):
            self.reset()
            return False
        flow = _number(raw.get(ATTR_FLOW_SENSOR))
        before = _number(raw.get(ATTR_LEAVING_WATER_BEFORE_BUH))
        after = _number(raw.get(ATTR_LEAVING_WATER_AFTER_BUH))
        rps = _number(raw.get(ATTR_INV_FREQUENCY_RPS))
        if (flow is None or flow < 0 or before is None or after is None
                or rps is None or not all(_off(raw.get(key)) for key in _PROTECTION)):
            self.reset()
            return False
        if self.source != source or not 0 <= reported - self.previous_report <= ttl:
            self.reset()
        if reported == self.previous_report:
            return self.skip_runtime
        self.source = source
        self.previous_report = reported
        self.circulated |= flow > 1.0 and str(raw.get(ATTR_WATER_PUMP_OPERATION)).strip().casefold() == "on"
        mode = raw.get("I/U operation mode")
        stopped = (self.circulated and isinstance(mode, str) and mode.strip().casefold() == "heating"
                   and rps == 0 and flow == 0 and abs(after - before) <= 0.2
                   and _off(raw.get(ATTR_WATER_PUMP_OPERATION)) and _off(raw.get("I/U Thermostat ON/OFF")))
        # Don't erase the interval immediately following a circulating frame
        # that could have energized the heater. Repeated polls aren't new evidence.
        self.skip_runtime = stopped and (self.previous_stopped or not self.previous_may_have_heated)
        self.previous_stopped = stopped
        self.previous_may_have_heated = not all(_off(raw.get(key)) for key in (ATTR_BUH_STEP1, ATTR_BUH_STEP2))
        return self.skip_runtime
