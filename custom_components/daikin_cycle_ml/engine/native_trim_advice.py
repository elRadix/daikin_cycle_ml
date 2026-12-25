"""Read-only Comfort Trim policy for a selected offset or RAM-only weather target.

A candidate is never authority to run. The caller must collect one coherent
sample, including the last manual or automatic change, on each evaluation.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from .native_control_contracts import BindingSnapshot, MonotonicStamp, Quantity, QuantityLimits, Role, binding_matches, sample_fresh
from .native_control_shapes import _bounded_scalar, valid_quantity
from .native_trim_preferences import TrimPreview


@dataclass(frozen=True, slots=True)
class TrimSample:
    binding: BindingSnapshot
    observed: MonotonicStamp
    changed: MonotonicStamp
    limits: QuantityLimits
    offset: Quantity
    room_c: float
    water_c: float
    steady_heating: bool
    defrost: bool
    dhw: bool
    learning: bool
    reverse_blocked: bool
    outdoor_c: float | None = None
    bridge_budget: int | None = None
    ram_only: bool = False
    power_step: int | None = None
    room_peak_c: float | None = None
    room_ceiling_c: float | None = None


def preheat(sample: TrimSample, target: float, band: float) -> bool:
    """Only warm the cool half of the band with measured and forecast headroom."""
    peak, ceiling = sample.room_peak_c, sample.room_ceiling_c
    return (sample.power_step == 1 and target - band <= sample.room_c < target
            and peak is not None and ceiling is not None and _bounded_scalar(peak)
            and _bounded_scalar(ceiling) and target - band <= peak
            and max(peak, sample.room_c) <= min(target + band, ceiling) - 0.1)


def room_target(values: Mapping[str, Any], auto: Mapping[str, Any]) -> float | None:
    """The own target, or the main room target while the profile follows it (#1662).

    The home profile's reference temperature is an assumption, never a target."""
    if not values.get("follow_room_setpoint"):
        return float(values["target_temp"])
    chosen = auto.get("room_setpoint_source") in ("entity", "controller") and not auto.get("room_setpoint_lost")
    value = auto.get("room_setpoint_c") if chosen else None
    return float(value) if value is not None and _bounded_scalar(value) and 15 <= value <= 26 else None


def with_target(plan: TrimPreview, target: float) -> TrimPreview:
    """The same plan with the target of this moment. The stored plan keeps the user's choice."""
    now = {"target_temp": target, "follow_room_setpoint": False}
    return replace(plan, preferences=tuple(
        replace(p, value=now[p.spec.name]) if p.spec.name in now else p for p in plan.preferences))


def offset_advice(plan: TrimPreview, sample: TrimSample, now: MonotonicStamp) -> Quantity | None:
    """Fixed room target, manual limits, one K at most. Abstain on unsupported options."""
    selected = plan.selection
    values = {p.spec.name: p.value for p in plan.preferences}
    endpoint = selected.binding.endpoint
    absolute = endpoint.backend == "espaltherma_v2"
    role = Role.LWT_ABSOLUTE if absolute else Role.LWT_OFFSET
    if (plan.previously_enabled is not True or plan.version != "1.9.3"
            or endpoint.backend not in ("onecta", "p1p2", "espaltherma_v2")
            or endpoint.role is not role
            or selected.binding.endpoint.channel != selected.target
            or not binding_matches(selected.binding, sample.binding)
            or values["esp_target_entity" if absolute else "offset_entity"] != selected.target or selected.verified_references
            or values["follow_room_setpoint"] or values["house_settings"] or values["follow_advice"]
            or not sample_fresh(sample.observed, 120, now)
            or not sample_fresh(sample.changed, 2**63 - 1, sample.observed)
            or sample.steady_heating is not True or sample.defrost is not False or sample.dhw is not False
            or sample.reverse_blocked is not False or (values["pause_while_learning"] and sample.learning is not False)
            or not _bounded_scalar(sample.room_c) or not 5 <= sample.room_c <= 40
            or not _bounded_scalar(sample.water_c)
            or not valid_quantity(role, sample.offset, sample.limits)):
        return None
    limits = {limit.name: limit.value for limit in plan.limits}
    if sample.observed.seconds - sample.changed.seconds < limits["cooldown_hours"] * 3600:
        return None
    error = round(float(values["target_temp"]) - sample.room_c, 2)
    if abs(error) <= limits["deadband"] and not preheat(sample, float(values["target_temp"]), limits["deadband"]):
        return None
    # A power request may drive only a step that also corrects the
    # measured comfort error. Zero freezes new writes, None is native-only.
    step = sample.power_step if sample.power_step is not None else (1 if error > 0 else -1)
    if step not in (-1, 1) or step * error <= 0:
        return None
    # The channel reading is an absolute target only for ESP v2. Evaluate
    # its deviation against the installed curve, but retain °C for restore.
    reading = sample.offset.magnitude
    current = reading
    if absolute:
        outdoor = sample.outdoor_c
        if (sample.ram_only is not True or values["esp_working_memory"] is not True
                or outdoor is None or not _bounded_scalar(outdoor) or not -50 <= outdoor <= 60
                or not limits["min_lwt"] <= reading <= limits["max_lwt"]
                or not limits["min_lwt"] <= reading + step <= limits["max_lwt"]):
            return None
        low, high = float(values["curve_low_amb"]), float(values["curve_high_amb"])
        cold, warm = float(values["curve_low_lwt"]), float(values["curve_high_lwt"])
        weight = (min(high, max(low, outdoor)) - low) / (high - low)
        current = round(reading - round(cold + (warm - cold) * weight, 1), 3)
    elif endpoint.backend == "p1p2":
        budget = sample.bridge_budget
        if type(budget) is not int or not float(values["min_write_budget"]) < budget <= 100:
            return None
    next_value = Quantity(reading + step, sample.offset.unit)
    if (not limits["min_offset"] <= current <= limits["max_offset"]
            or not limits["min_offset"] <= current + step <= limits["max_offset"]
            or not limits["min_lwt"] <= sample.water_c + step <= limits["max_lwt"]
            or not valid_quantity(role, next_value, sample.limits)):
        return None
    return next_value
