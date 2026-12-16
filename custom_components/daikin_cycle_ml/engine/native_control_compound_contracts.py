"""Pure compound NC0 consistency; no execution, authority, or hardware limits."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from .native_control_shapes import (
    _MAX_HEADER_IDENTIFIER,
    EndpointRef,
    Fence,
    MonotonicStamp,
    Quantity,
    ResourceKey,
    Role,
    Unit,
    _bounded_scalar,
    _exact,
    _header_counter,
    _header_seconds,
    _identifier,
    _stamp_for_epoch,
    _valid_endpoint,
    _valid_resource,
    sample_fresh,
    valid_fence,
    within_window,
)

_DIGEST_DIGITS = frozenset("0123456789abcdef")


@dataclass(frozen=True, slots=True)
class CurvePoint:
    """One exact absolute Celsius outdoor/leaving-water pair, not a curve command."""

    outdoor: Quantity
    leaving_water: Quantity


@dataclass(frozen=True, slots=True)
class CurvePoints:
    points: tuple[CurvePoint, ...]


@dataclass(frozen=True, slots=True)
class PowerCap:
    """Keep the original numeric cap and switch state even when disabled."""

    value: Quantity
    enabled: bool


@dataclass(frozen=True, slots=True)
class DhwSlot:
    """Local half-open minutes within one day, on 15-minute boundaries."""

    start_minute: int
    end_minute: int


@dataclass(frozen=True, slots=True)
class DhwSchedule:
    """Local Mon–Sun representation only; never resolve or execute a dated slot."""

    zone_id: str
    days: tuple[tuple[DhwSlot, ...], ...]


@dataclass(frozen=True, slots=True)
class RelayDemand:
    """Declared demand only; no relationship to measured compressor operation."""

    enabled: bool


type CompoundValue = CurvePoints | PowerCap | DhwSchedule | RelayDemand


@dataclass(frozen=True, slots=True)
class CompoundBinding:
    selection_id: str
    resource: ResourceKey
    fence: Fence
    profile_revision: int
    capability_fingerprint: str
    ordered_role_endpoints: tuple[EndpointRef, ...]


@dataclass(frozen=True, slots=True)
class CompoundEvidence:
    """The independently selected or declared v1 whole before/after record."""

    schema_version: int
    binding: CompoundBinding
    revision: int
    prior: CompoundValue | None
    requested: CompoundValue | None
    observed_at: MonotonicStamp
    max_age_s: int | float
    issued: MonotonicStamp
    ttl_s: int | float


class CompoundDisposition(Enum):
    INCOMPLETE = auto()
    INVALID = auto()
    DIFFERENT = auto()
    EXACT_CONTEXT_MATCH = auto()


def _quantity_shape(quantity: Quantity, unit: Unit) -> bool:
    return type(quantity) is Quantity and quantity.unit is unit and _bounded_scalar(quantity.magnitude)


def _valid_curve(value: CurvePoints) -> bool:
    if type(value.points) is not tuple or not 2 <= len(value.points) <= 16:
        return False
    last = None
    for point in value.points:
        if (
            type(point) is not CurvePoint
            or not _quantity_shape(point.outdoor, Unit.CELSIUS)
            or not _quantity_shape(point.leaving_water, Unit.CELSIUS)
        ):
            return False
        key = _exact(point.outdoor.magnitude)
        if key is None or (last is not None and key <= last):
            return False
        last = key
    return True


def _valid_cap(value: PowerCap) -> bool:
    amount = value.value
    if type(value.enabled) is not bool or not (
        _quantity_shape(amount, Unit.WATT) or _quantity_shape(amount, Unit.PERCENT)
    ):
        return False
    return amount.magnitude >= 0 and (amount.unit is Unit.WATT or amount.magnitude <= 100)


def _valid_schedule(value: DhwSchedule) -> bool:
    if (
        not _identifier(value.zone_id, _MAX_HEADER_IDENTIFIER)
        or type(value.days) is not tuple
        or len(value.days) != 7
    ):
        return False
    total = 0
    for day in value.days:
        if type(day) is not tuple or len(day) > 56 - total:
            return False
        total += len(day)
        previous_end = 0
        for slot in day:
            if (
                type(slot) is not DhwSlot
                or type(slot.start_minute) is not int
                or type(slot.end_minute) is not int
                or not previous_end <= slot.start_minute < slot.end_minute <= 1440
                or slot.start_minute % 15 != 0
                or slot.end_minute % 15 != 0
            ):
                return False
            previous_end = slot.end_minute
    return True


def _binding_roles(binding: CompoundBinding) -> tuple[Role, ...] | None:
    if (
        type(binding) is not CompoundBinding
        or not _identifier(binding.selection_id, _MAX_HEADER_IDENTIFIER)
        or not _valid_resource(binding.resource, _MAX_HEADER_IDENTIFIER)
        or not valid_fence(binding.fence)
        or not _header_counter(binding.profile_revision)
        or type(binding.capability_fingerprint) is not str
        or len(binding.capability_fingerprint) != 64
        or not all(char in _DIGEST_DIGITS for char in binding.capability_fingerprint)
        or type(binding.ordered_role_endpoints) is not tuple
        or not 1 <= len(binding.ordered_role_endpoints) <= 2
        or not all(_valid_endpoint(endpoint, _MAX_HEADER_IDENTIFIER) for endpoint in binding.ordered_role_endpoints)
    ):
        return None
    return tuple(endpoint.role for endpoint in binding.ordered_role_endpoints)


def _valid_pair(prior: CompoundValue, requested: CompoundValue, roles: tuple[Role, ...]) -> bool:
    if type(prior) is CurvePoints and type(requested) is CurvePoints:
        return roles == (Role.CURVE_POINT,) and _valid_curve(prior) and _valid_curve(requested)
    if type(prior) is PowerCap and type(requested) is PowerCap:
        return (
            roles == (Role.CAP_VALUE, Role.CAP_ENABLE)
            and _valid_cap(prior)
            and _valid_cap(requested)
            and prior.value.unit is requested.value.unit
        )
    if type(prior) is DhwSchedule and type(requested) is DhwSchedule:
        return (
            roles == (Role.DHW_SCHEDULE,)
            and _valid_schedule(prior)
            and _valid_schedule(requested)
            and prior.zone_id == requested.zone_id
        )
    return (
        type(prior) is RelayDemand
        and type(requested) is RelayDemand
        and roles == (Role.RELAY_DEMAND,)
        and type(prior.enabled) is bool
        and type(requested.enabled) is bool
    )


def _evidence_disposition(record: CompoundEvidence | None, now: MonotonicStamp) -> CompoundDisposition:
    if record is None:
        return CompoundDisposition.INCOMPLETE
    if (
        type(record) is not CompoundEvidence
        or type(record.schema_version) is not int
        or record.schema_version != 1
        or not _header_counter(record.revision)
    ):
        return CompoundDisposition.INVALID

    roles = _binding_roles(record.binding)
    if roles is None:
        return CompoundDisposition.INVALID

    epoch = record.binding.fence.epoch
    if (
        not _stamp_for_epoch(record.observed_at, epoch)
        or not _stamp_for_epoch(record.issued, epoch)
        or not _stamp_for_epoch(now, epoch)
        or not _header_seconds(record.max_age_s)
        or not _header_seconds(record.ttl_s)
        or not sample_fresh(record.observed_at, record.max_age_s, record.issued)
        or not sample_fresh(record.observed_at, record.max_age_s, now)
        or not within_window(record.issued, record.ttl_s, now)
    ):
        return CompoundDisposition.INVALID
    if record.prior is None or record.requested is None:
        return CompoundDisposition.INCOMPLETE
    return (
        CompoundDisposition.EXACT_CONTEXT_MATCH
        if _valid_pair(record.prior, record.requested, roles) else CompoundDisposition.INVALID
    )


def compound_evidence_matches(
    selected: CompoundEvidence | None, declared: CompoundEvidence | None, now: MonotonicStamp,
) -> CompoundDisposition:
    """Compare separately selected complete evidence; a match grants no permission."""
    selected_status = _evidence_disposition(selected, now)
    declared_status = _evidence_disposition(declared, now)
    if CompoundDisposition.INVALID in (selected_status, declared_status):
        return CompoundDisposition.INVALID
    if CompoundDisposition.INCOMPLETE in (selected_status, declared_status):
        return CompoundDisposition.INCOMPLETE
    return CompoundDisposition.EXACT_CONTEXT_MATCH if selected == declared else CompoundDisposition.DIFFERENT
