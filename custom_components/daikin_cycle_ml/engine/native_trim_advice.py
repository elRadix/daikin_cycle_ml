"""Read-only Comfort Trim policy for one verified weather-dependent offset.

A candidate is never authority to run. The caller must collect one coherent
sample, including the last manual or automatic change, on each evaluation.
"""

from dataclasses import dataclass

from .native_control_contracts import BindingSnapshot, MonotonicStamp, Quantity, QuantityLimits, Role, Unit, binding_matches, sample_fresh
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


def offset_advice(plan: TrimPreview, sample: TrimSample, now: MonotonicStamp) -> Quantity | None:
    """Fixed room target, manual limits, one K at most. Abstain on unsupported options."""
    selected = plan.selection
    values = {p.spec.name: p.value for p in plan.preferences}
    if (plan.previously_enabled is not True or plan.version != "1.9.3"
            or selected.binding.endpoint.backend != "onecta"
            or selected.binding.endpoint.role is not Role.LWT_OFFSET
            or selected.binding.endpoint.channel != selected.target
            or not binding_matches(selected.binding, sample.binding)
            or values["offset_entity"] != selected.target or selected.verified_references
            or values["follow_room_setpoint"] or values["house_settings"] or values["follow_advice"]
            or not sample_fresh(sample.observed, 120, now)
            or not sample_fresh(sample.changed, 2**63 - 1, sample.observed)
            or sample.steady_heating is not True or sample.defrost is not False or sample.dhw is not False
            or sample.reverse_blocked is not False or (values["pause_while_learning"] and sample.learning is not False)
            or not _bounded_scalar(sample.room_c) or not 5 <= sample.room_c <= 40
            or not _bounded_scalar(sample.water_c)
            or not valid_quantity(Role.LWT_OFFSET, sample.offset, sample.limits)):
        return None
    limits = {limit.name: limit.value for limit in plan.limits}
    if sample.observed.seconds - sample.changed.seconds < limits["cooldown_hours"] * 3600:
        return None
    error = round(float(values["target_temp"]) - sample.room_c, 2)
    if abs(error) <= limits["deadband"]:
        return None
    step = 1 if error > 0 else -1
    current = sample.offset.magnitude
    next_value = Quantity(current + step, Unit.KELVIN_DELTA)
    if (not limits["min_offset"] <= current <= limits["max_offset"]
            or not limits["min_offset"] <= next_value.magnitude <= limits["max_offset"]
            or not limits["min_lwt"] <= sample.water_c + step <= limits["max_lwt"]
            or not valid_quantity(Role.LWT_OFFSET, next_value, sample.limits)):
        return None
    return next_value
