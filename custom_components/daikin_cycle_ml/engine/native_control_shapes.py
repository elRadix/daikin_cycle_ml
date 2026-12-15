"""Pure native-control names, scalar shapes, and monotonic validators."""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from fractions import Fraction

_MAX_HEADER_IDENTIFIER = 128


_MAX_HEADER_COUNTER = 2**63 - 1


class Role(Enum):
    """Distinguish control surfaces even when their numeric values coincide."""

    HVAC_MODE = "hvac_mode"
    LWT_ABSOLUTE = "lwt_absolute"
    LWT_OFFSET = "lwt_offset"
    CURVE_POINT = "curve_point"
    DHW_TARGET = "dhw_target"
    DHW_BOOST = "dhw_boost"
    DHW_SCHEDULE = "dhw_schedule"
    CAP_VALUE = "cap_value"
    CAP_ENABLE = "cap_enable"
    RELAY_DEMAND = "relay_demand"


class Unit(Enum):
    """Physical quantity types; no unit conversion or inference."""

    CELSIUS = "celsius"
    KELVIN_DELTA = "kelvin_delta"
    WATT = "watt"
    PERCENT = "percent"


@dataclass(frozen=True, slots=True)
class ResourceKey:
    """Opaque proposed physical mutex identity, independent of HA aliases."""

    installation_id: str
    component_id: str
    mutex_group: str


@dataclass(frozen=True, slots=True)
class EndpointRef:
    """Exact route descriptor, not evidence that a physical pairing is valid."""

    backend: str
    registry_id: str
    config_entry_id: str
    device_id: str
    channel: str
    role: Role


@dataclass(frozen=True, slots=True)
class Fence:
    """Snapshot of an epoch, generation, and owner revision; no authority."""

    epoch: str
    generation: int
    owner_revision: int


@dataclass(frozen=True, slots=True)
class Quantity:
    """A raw numeric value explicitly tagged with its unit."""

    magnitude: int | float
    unit: Unit


@dataclass(frozen=True, slots=True)
class QuantityLimits:
    """Caller-supplied bounds and step in the same unit, anchored at minimum."""

    unit: Unit
    minimum: int | float
    maximum: int | float
    step: int | float


@dataclass(frozen=True, slots=True)
class MonotonicStamp:
    """Caller-supplied monotonic seconds in an explicit process epoch."""

    epoch: str
    seconds: int | float


def _identifier(value: object, max_length: int | None = None) -> bool:
    return (
        type(value) is str
        and bool(value)
        and (max_length is None or len(value) <= max_length)
        and all(ch.isprintable() and not ch.isspace() for ch in value)
    )


def _valid_resource(value: object, max_length: int | None = None) -> bool:
    return type(value) is ResourceKey and all(
        _identifier(part, max_length) for part in (value.installation_id, value.component_id, value.mutex_group)
    )


def _valid_endpoint(value: object, max_length: int | None = None) -> bool:
    return type(value) is EndpointRef and type(value.role) is Role and all(
        _identifier(part, max_length) for part in (
            value.backend, value.registry_id, value.config_entry_id, value.device_id, value.channel,
        )
    )


def identity_matches(
    expected_resource: ResourceKey,
    expected_endpoint: EndpointRef,
    resource: ResourceKey,
    endpoint: EndpointRef,
) -> bool:
    """Check well-formed structural equality only; never infer or prove a pairing."""
    return (
        _valid_resource(expected_resource)
        and _valid_endpoint(expected_endpoint)
        and _valid_resource(resource)
        and _valid_endpoint(endpoint)
        and expected_resource == resource
        and expected_endpoint == endpoint
    )


def _exact(value: object) -> Fraction | None:
    if type(value) is int:
        return Fraction(value)
    if type(value) is float and math.isfinite(value):
        return Fraction(Decimal(str(value)))
    return None


def _scalar_role_accepts_unit(role: Role, unit: Unit) -> bool:
    if role in (Role.LWT_ABSOLUTE, Role.DHW_TARGET):
        return unit is Unit.CELSIUS
    if role is Role.LWT_OFFSET:
        return unit is Unit.KELVIN_DELTA
    return role is Role.CAP_VALUE and unit in (Unit.WATT, Unit.PERCENT)


def valid_quantity(role: Role, value: Quantity, limits: QuantityLimits) -> bool:
    """Check numeric shape and the caller's exact grid, not execution eligibility."""
    if (
        type(role) is not Role
        or type(value) is not Quantity
        or type(limits) is not QuantityLimits
        or type(value.unit) is not Unit
        or value.unit is not limits.unit
        or not _scalar_role_accepts_unit(role, value.unit)
    ):
        return False

    magnitude = _exact(value.magnitude)
    minimum, maximum, step = _exact(limits.minimum), _exact(limits.maximum), _exact(limits.step)
    return (
        magnitude is not None
        and minimum is not None
        and maximum is not None
        and step is not None
        and step > 0
        and minimum <= magnitude <= maximum
        and (magnitude - minimum) % step == 0
    )


def _age(earlier: MonotonicStamp, now: MonotonicStamp) -> Fraction | None:
    if (
        type(earlier) is not MonotonicStamp
        or type(now) is not MonotonicStamp
        or not _identifier(earlier.epoch)
        or not _identifier(now.epoch)
        or earlier.epoch != now.epoch
    ):
        return None

    earliest, latest = _exact(earlier.seconds), _exact(now.seconds)
    if earliest is None or latest is None or not 0 <= earliest <= latest:
        return None
    return latest - earliest


def within_window(issued: MonotonicStamp, ttl: int | float, now: MonotonicStamp) -> bool:
    """Check a positive TTL with an exclusive expiry in the same epoch."""
    age, limit = _age(issued, now), _exact(ttl)
    return age is not None and limit is not None and age < limit


def sample_fresh(observed: MonotonicStamp, max_age: int | float, now: MonotonicStamp) -> bool:
    """Check a nonnegative freshness limit with an inclusive end."""
    age, limit = _age(observed, now), _exact(max_age)
    return age is not None and limit is not None and age <= limit


def _header_counter(value: object) -> bool:
    return type(value) is int and 0 <= value <= _MAX_HEADER_COUNTER


def valid_fence(fence: Fence) -> bool:
    """Check bounded revision fields; no renewal, authorization, or ordering."""

    return (
        type(fence) is Fence
        and _identifier(fence.epoch, _MAX_HEADER_IDENTIFIER)
        and _header_counter(fence.generation)
        and _header_counter(fence.owner_revision)
    )


def _header_seconds(value: object) -> bool:
    return (type(value) is int or type(value) is float) and 0 <= value <= _MAX_HEADER_COUNTER


def _stamp_for_epoch(stamp: MonotonicStamp, epoch: str) -> bool:
    return (
        type(stamp) is MonotonicStamp
        and type(stamp.epoch) is str
        and len(stamp.epoch) == len(epoch)
        and stamp.epoch == epoch
        and _header_seconds(stamp.seconds)
    )


def _bounded_scalar(value: object) -> bool:
    return (type(value) is int or type(value) is float) and -_MAX_HEADER_COUNTER <= value <= _MAX_HEADER_COUNTER


def _scalar_limit_shape(role: Role, limits: QuantityLimits | None) -> tuple[Fraction, Fraction, Fraction] | None:
    if (
        type(limits) is not QuantityLimits
        or type(limits.unit) is not Unit
        or not _scalar_role_accepts_unit(role, limits.unit)
        or not _bounded_scalar(limits.minimum)
        or not _bounded_scalar(limits.maximum)
        or not _bounded_scalar(limits.step)
    ):
        return None

    minimum, maximum, step = _exact(limits.minimum), _exact(limits.maximum), _exact(limits.step)
    if minimum is None or maximum is None or step is None or minimum > maximum or step <= 0:
        return None
    return minimum, maximum, step
