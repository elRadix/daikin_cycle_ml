"""Read-only, source-timed heating observations for the Efficiency card (#1173)."""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, TypeGuard

from ..const import (
    ATTR_3WAY_VALVE, ATTR_BOILER_DHW_DEMAND, ATTR_BOILER_OPERATION_DEMAND,
    ATTR_BUH_STEP1, ATTR_BUH_STEP2, ATTR_DEFROST_OPERATION, ATTR_FLOW_SENSOR,
    ATTR_INLET_WATER_R4T, ATTR_INV_FREQUENCY_RPS, ATTR_IU_OPERATION_MODE,
    ATTR_OPERATION_MODE, ATTR_WATER_PUMP_OPERATION, OP_MODE_HEATING,
)
from .thermal import dt_signed_from_attrs, dt_supply_input

if TYPE_CHECKING:
    from ..coordinator import DataSnapshot

KEY = "hydraulic_observations_v1"
MAX_AGE = 90
MAX_SKEW = 10
SETTLE = 1200
COMPARE = 600
ROLES = ("flow", "supply", "return", "operation", "meter")


def _number(value: Any, low: float, high: float) -> TypeGuard[float | int]:
    return type(value) in (float, int) and low < value <= high


def _heating(snap: DataSnapshot, acquired: float) -> bool:
    """Require positive operation evidence, including explicit inactive auxiliaries."""
    a = snap.attrs
    inactive = (ATTR_DEFROST_OPERATION, ATTR_BUH_STEP1, ATTR_BUH_STEP2,
                ATTR_BOILER_OPERATION_DEMAND, ATTR_BOILER_DHW_DEMAND)
    return (
        not snap.hydraulics_source_unavailable and not snap.unavailable_hydraulic_inputs
        and snap.state == "running" and snap.mode == "heating" and 0 < snap.cycle_start_ts <= acquired
        and not (snap.is_hybrid or snap.is_bivalent or snap.boiler_active)
        and a.get(ATTR_IU_OPERATION_MODE) == OP_MODE_HEATING
        and a.get(ATTR_OPERATION_MODE, OP_MODE_HEATING) == OP_MODE_HEATING
        and a.get(ATTR_WATER_PUMP_OPERATION) is True
        and (a.get(ATTR_3WAY_VALVE) is False or a.get(ATTR_3WAY_VALVE) == "Off:Space")
        and all(a.get(k) is False for k in inactive)
    )


class InputWatermarks:
    """Reject changed flow and temperatures at reused acquisition timestamps."""

    def __init__(self) -> None:
        self.last: dict[str, tuple[tuple[str, str], float, tuple[str, float] | None]] = {}

    @property
    def has_timed_inputs(self) -> bool:
        """Whether the current selected scope has any upstream role receipts."""
        return bool(self.last)

    def qualify(self, snap: DataSnapshot, source: str, raw: Any) -> Any:
        if not isinstance(raw, Mapping) or raw.get("source") != source:
            return raw
        epoch = raw.get("epoch")
        if not isinstance(epoch, str) or not epoch.strip():
            return {**raw, "flow_ts": None, "supply_ts": None, "return_ts": None}

        a = snap.attrs
        supply = dt_supply_input(a)
        flow, ret = a.get(ATTR_FLOW_SENSOR), a.get(ATTR_INLET_WATER_R4T)
        values = (
            ("flow", (ATTR_FLOW_SENSOR, float(flow)) if _number(flow, -1, 1000) and flow >= 0 else None),
            ("supply", supply),
            ("return", (ATTR_INLET_WATER_R4T, float(ret)) if _number(ret, -1000, 1000) else None),
        )
        now, identity = snap.last_sample_ts, (source, epoch)
        invalid: dict[str, None] = {}
        for role, value in values:
            key = role + "_ts"
            stamp = raw.get(key)
            if value is not None and _number(stamp, now - MAX_AGE, now):
                if not self._matches(role, identity, stamp, value):
                    invalid[key] = None
        return {**raw, **invalid} if invalid else raw

    def _matches(
        self, role: str, identity: tuple[str, str], stamp: float, value: tuple[str, float],
    ) -> bool:
        previous = self.last.get(role)
        if previous is None or previous[0][0] != identity[0] or stamp > previous[1]:
            self.last[role] = (identity, stamp, value)
            return True
        if identity != previous[0]:
            return False
        if stamp == previous[1]:
            if value == previous[2]:
                return True
            self.last[role] = (identity, stamp, None)
        return False


class Window:
    """One selected composite per coordinator. No recorder or HA receipt timestamps."""

    def __init__(self) -> None:
        self.identity: tuple[Any, ...] = ()
        self.first = 0.0
        self.last: tuple[float, ...] = ()
        self.values: tuple[float, ...] = ()
        self.samples: deque[tuple[float, float, float, float]] = deque(maxlen=64)

    def update(self, snap: DataSnapshot, source: str, raw: Any) -> dict[str, Any]:
        """Only explicit upstream timestamps can qualify a role. Never invent them."""
        if not isinstance(raw, Mapping) or raw.get("source") != source:
            self.identity = ()
            return {}
        now = snap.last_sample_ts
        times = tuple(raw.get(role + "_ts", 0.0) for role in ROLES)
        valid = {role: t + MAX_AGE for role, t in zip(ROLES, times, strict=True)
                 if _number(t, now - MAX_AGE, now)}
        # A stale return must not hide a fresh independent zero-flow warning.
        result: dict[str, Any] = {"valid_until": valid}
        a = snap.attrs
        supply = dt_supply_input(a)
        epoch, meter = raw.get("epoch"), raw.get("meter")
        kw, error = raw.get("meter_kw", 0.0), raw.get("dt_error_k", 0.0)
        flow, rps = a.get(ATTR_FLOW_SENSOR, 0.0), a.get(ATTR_INV_FREQUENCY_RPS, 0.0)
        dt = dt_signed_from_attrs(a)
        if (len(valid) != len(ROLES) or max(times) - min(times) > MAX_SKEW
                or not all(isinstance(s, str) and s.strip() and len(s) <= 128 for s in (epoch, meter))
                or raw.get("origin") != "independent_heat_meter"
                or not _number(kw, 0, 1000) or not _number(error, 0, 5)
                or not _heating(snap, min(times))
                or not _number(rps, 0, 300) or not _number(flow, 0, 1000)
                or supply is None or raw.get("supply_key") != supply[0]
                or not _number(supply[1], 0, 100) or not _number(a.get(ATTR_INLET_WATER_R4T), 0, 100)
                or dt is None or dt <= error or abs(4.186 * flow * dt / 60 - kw) > 0.3 * kw):
            self.identity = ()
            return result
        identity = (source, epoch, meter, supply[0], snap.cycle_start_ts, error)
        stamp = min(times)
        point = (stamp, dt, kw, rps)
        values = (flow, supply[1], a[ATTR_INLET_WATER_R4T], kw, rps)
        if identity != self.identity or any(
                t - old > MAX_AGE or t < old for t, old in zip(times, self.last)
        ):
            self.samples.clear()
            self.first = stamp
            self.identity = identity
        elif times == self.last and self.values == values:
            return self._summary(result, error)
        elif any(t <= old for t, old in zip(times, self.last)):
            self.identity = ()
            return result
        self.last, self.values = times, values
        self.samples.append(point)
        while len(self.samples) > 1 and self.samples[1][0] <= stamp - COMPARE:
            self.samples.popleft()
        return self._summary(result, error)

    def _summary(self, result: dict[str, Any], error: float) -> dict[str, Any]:
        start, end = self.samples[0][0], self.samples[-1][0]
        if start - self.first < SETTLE or end - start < COMPARE:
            return result
        _, delta, power, speed = zip(*self.samples, strict=True)
        if max(power) > 1.15 * min(power) or max(speed) > 1.15 * min(speed):
            return result
        margin = max(0.6, error)
        result["steady"] = {
            "low_k": min(delta) - margin, "high_k": max(delta) + margin,
            "max_kw": max(power), "kw": power[-1], "minutes": int((end - start) // 60),
        }
        return result
