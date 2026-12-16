"""Pure native-control binding, observation, and capability consistency."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .native_control_shapes import (
    _MAX_HEADER_IDENTIFIER,
    EndpointRef,
    Fence,
    MonotonicStamp,
    Quantity,
    QuantityLimits,
    ResourceKey,
    Role,
    _bounded_scalar,
    _exact,
    _header_counter,
    _header_seconds,
    _scalar_limit_shape,
    _stamp_for_epoch,
    _valid_endpoint,
    _valid_resource,
    sample_fresh,
    valid_fence,
    valid_quantity,
)

_DIGEST_DIGITS = frozenset("0123456789abcdef")


@dataclass(frozen=True, slots=True)
class BindingSnapshot:
    """Declared route and revisions; equality is not proof of physical binding."""

    resource: ResourceKey
    endpoint: EndpointRef
    fence: Fence
    capability_fingerprint: str
    source_revision: int


@dataclass(frozen=True, slots=True)
class EndpointObservationHeader:
    """Declared identity and timing of one observation, with no telemetry payload."""

    binding: BindingSnapshot
    sequence: int
    observed_at: MonotonicStamp


@dataclass(frozen=True, slots=True)
class SelectedEndpointObservation:
    """Independently selected reference expected by the fixture or caller."""

    binding: BindingSnapshot
    sequence: int
    observed_at: MonotonicStamp
    max_age_s: int | float


@dataclass(frozen=True, slots=True)
class EndpointScalarObservation:
    """Declared header and scalar quantity for one endpoint observation."""

    header: EndpointObservationHeader
    value: Quantity


@dataclass(frozen=True, slots=True)
class SelectedEndpointScalarObservation:
    """Independently selected whole observation and its caller-provided limits."""

    header: SelectedEndpointObservation
    value: Quantity
    limits: QuantityLimits


class ScalarSupport(Enum):
    """The selected reference's declared support, not an execution capability."""

    EXPECTED = "expected"
    UNSUPPORTED = "unsupported"


class ScalarObservationStatus(Enum):
    """Closed diagnostic result; none implies trusted measurement or permission."""

    INVALID_OR_UNSELECTED = "invalid_or_unselected"
    UNSUPPORTED = "unsupported"
    UNAVAILABLE = "unavailable"
    DECLARED_SUPPLIED = "declared_supplied"


@dataclass(frozen=True, slots=True)
class SelectedScalarCapability:
    """Independently selected binding and scalar shape limits."""

    binding: BindingSnapshot
    support: ScalarSupport
    limits: QuantityLimits | None


@dataclass(frozen=True, slots=True)
class VersionedScalarCapability:
    """Versioned wrapper for comparing two independently supplied shapes."""

    schema_version: int
    capability: SelectedScalarCapability


class ScalarCapabilityStatus(Enum):
    """Consistency status only; expected does not mean available or executable."""

    INVALID_OR_UNSELECTED = "invalid_or_unselected"
    UNSUPPORTED = "unsupported"
    DECLARED_EXPECTED = "declared_expected"


@dataclass(frozen=True, slots=True)
class SelectedUnavailableObservation:
    """An independently selected observation header with explicitly no value."""

    header: SelectedEndpointObservation


@dataclass(frozen=True, slots=True)
class EndpointUnavailableObservation:
    """A declared observation header with explicitly no value."""

    header: EndpointObservationHeader


def _fingerprint(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(digit in _DIGEST_DIGITS for digit in value)


def _valid_binding(binding: BindingSnapshot) -> bool:
    return (
        type(binding) is BindingSnapshot
        and _valid_resource(binding.resource, _MAX_HEADER_IDENTIFIER)
        and _valid_endpoint(binding.endpoint, _MAX_HEADER_IDENTIFIER)
        and valid_fence(binding.fence)
        and _fingerprint(binding.capability_fingerprint)
        and _header_counter(binding.source_revision)
    )


def binding_matches(selected: BindingSnapshot, declared: BindingSnapshot) -> bool:
    """Compare exact bounded shapes only, not provenance or permission."""

    return _valid_binding(selected) and _valid_binding(declared) and selected == declared


def observation_header_matches(
    selected: SelectedEndpointObservation,
    declared: EndpointObservationHeader,
    now: MonotonicStamp,
) -> bool:
    """Confirm an exact independently selected header, not a measured value."""

    if (
        type(selected) is not SelectedEndpointObservation
        or type(declared) is not EndpointObservationHeader
        or not binding_matches(selected.binding, declared.binding)
        or not _header_counter(selected.sequence)
        or not _header_counter(declared.sequence)
        or selected.sequence != declared.sequence
        or not _header_seconds(selected.max_age_s)
    ):
        return False

    epoch = selected.binding.fence.epoch
    return (
        _stamp_for_epoch(selected.observed_at, epoch)
        and _stamp_for_epoch(declared.observed_at, epoch)
        and _stamp_for_epoch(now, epoch)
        and _exact(selected.observed_at.seconds) == _exact(declared.observed_at.seconds)
        and sample_fresh(selected.observed_at, selected.max_age_s, now)
    )


def scalar_observation_matches(
    selected: SelectedEndpointScalarObservation,
    declared: EndpointScalarObservation,
    now: MonotonicStamp,
) -> bool:
    """Match one independently selected scalar record; this does not prove its origin."""

    if (
        type(selected) is not SelectedEndpointScalarObservation
        or type(declared) is not EndpointScalarObservation
        or not observation_header_matches(selected.header, declared.header, now)
        or type(selected.value) is not Quantity
        or type(declared.value) is not Quantity
        or type(selected.limits) is not QuantityLimits
        or not _bounded_scalar(selected.value.magnitude)
        or not _bounded_scalar(declared.value.magnitude)
        or not _bounded_scalar(selected.limits.minimum)
        or not _bounded_scalar(selected.limits.maximum)
        or not _bounded_scalar(selected.limits.step)
    ):
        return False

    role = selected.header.binding.endpoint.role
    return (
        valid_quantity(role, selected.value, selected.limits)
        and valid_quantity(role, declared.value, selected.limits)
        and _exact(selected.value.magnitude) == _exact(declared.value.magnitude)
    )


def classify_scalar_observation(
    capability: SelectedScalarCapability,
    selected: SelectedEndpointScalarObservation | SelectedUnavailableObservation | None,
    declared: EndpointScalarObservation | EndpointUnavailableObservation | None,
    now: MonotonicStamp,
) -> ScalarObservationStatus:
    """Classify a selected single-endpoint shape without inventing a missing value."""

    invalid = ScalarObservationStatus.INVALID_OR_UNSELECTED
    if type(capability) is not SelectedScalarCapability or not _valid_binding(capability.binding):
        return invalid
    if capability.support is ScalarSupport.UNSUPPORTED:
        if capability.limits is None and selected is None and declared is None:
            return ScalarObservationStatus.UNSUPPORTED
        return invalid
    if capability.support is not ScalarSupport.EXPECTED:
        return invalid

    role = capability.binding.endpoint.role
    limit_shape = _scalar_limit_shape(role, capability.limits)
    if limit_shape is None:
        return invalid
    if type(selected) is SelectedUnavailableObservation and type(declared) is EndpointUnavailableObservation:
        if observation_header_matches(selected.header, declared.header, now) and binding_matches(
            capability.binding, selected.header.binding,
        ):
            return ScalarObservationStatus.UNAVAILABLE
    elif type(selected) is SelectedEndpointScalarObservation and type(declared) is EndpointScalarObservation:
        if (
            scalar_observation_matches(selected, declared, now)
            and binding_matches(capability.binding, selected.header.binding)
            and capability.limits is not None
            and capability.limits.unit is selected.limits.unit
            and limit_shape == _scalar_limit_shape(role, selected.limits)
        ):
            return ScalarObservationStatus.DECLARED_SUPPLIED

    return invalid


def _scalar_capability_v1(record: VersionedScalarCapability) -> bool:
    return (
        type(record) is VersionedScalarCapability
        and type(record.schema_version) is int
        and record.schema_version == 1
        and type(record.capability) is SelectedScalarCapability
    )


def scalar_capability_shape(
    selected: VersionedScalarCapability,
    declared: VersionedScalarCapability,
) -> ScalarCapabilityStatus:
    """Compare complete capability shapes, including limits, not just their fingerprint."""

    invalid = ScalarCapabilityStatus.INVALID_OR_UNSELECTED
    if not _scalar_capability_v1(selected) or not _scalar_capability_v1(declared):
        return invalid
    expected, candidate = selected.capability, declared.capability
    if not binding_matches(expected.binding, candidate.binding) or expected.support is not candidate.support:
        return invalid
    if expected.support is ScalarSupport.UNSUPPORTED:
        if expected.limits is None and candidate.limits is None:
            return ScalarCapabilityStatus.UNSUPPORTED
        return invalid
    if expected.support is not ScalarSupport.EXPECTED:
        return invalid

    role = expected.binding.endpoint.role
    selected_shape = _scalar_limit_shape(role, expected.limits)
    candidate_shape = _scalar_limit_shape(role, candidate.limits)
    if (
        expected.limits is not None
        and candidate.limits is not None
        and selected_shape is not None
        and candidate_shape is not None
        and expected.limits.unit is candidate.limits.unit
        and selected_shape == candidate_shape
    ):
        return ScalarCapabilityStatus.DECLARED_EXPECTED
    return invalid


class OperatingModeSource(Enum):
    """An independently selected telemetry field, not a control surface."""

    ESPALTHERMA_INDOOR = "espaltherma_indoor"


class ReportedOperatingMode(Enum):
    """Reported controller mode, not proof of compressor run/delivered heat."""

    HEATING = "heating"
    COOLING = "cooling"
    DHW = "dhw"
    UNKNOWN = "unknown"


class OperatingModeStatus(Enum):
    INVALID_OR_UNSELECTED = "invalid_or_unselected"
    UNSUPPORTED = "unsupported"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"
    DECLARED_SUPPLIED = "declared_supplied"


@dataclass(frozen=True, slots=True)
class SelectedOperatingMode:
    header: SelectedEndpointObservation
    source: OperatingModeSource
    support: ScalarSupport
    mode: ReportedOperatingMode | None


@dataclass(frozen=True, slots=True)
class EndpointOperatingMode:
    header: EndpointObservationHeader
    source: OperatingModeSource
    mode: ReportedOperatingMode | None


def classify_operating_mode(
    selected: SelectedOperatingMode | None,
    declared: EndpointOperatingMode | None,
    now: MonotonicStamp,
) -> OperatingModeStatus:
    """Compare a selected mode and context; never infer or authorize it."""
    invalid = OperatingModeStatus.INVALID_OR_UNSELECTED
    if (
        type(selected) is not SelectedOperatingMode or type(declared) is not EndpointOperatingMode
        or selected.source is not OperatingModeSource.ESPALTHERMA_INDOOR
        or declared.source is not selected.source
        or type(selected.support) is not ScalarSupport
        or not observation_header_matches(selected.header, declared.header, now)
        or (selected.mode is not None and type(selected.mode) is not ReportedOperatingMode)
        or declared.mode is not selected.mode
    ):
        return invalid
    endpoint = selected.header.binding.endpoint
    # This is the synthetic telemetry namespace, not HA discovery or a
    # guarantee about any deployed backend, role, or writable endpoint.
    if (
        endpoint.backend != "espaltherma"
        or endpoint.channel != "reported_indoor_mode"
        or endpoint.role is not Role.HVAC_MODE
    ):
        return invalid
    if selected.support is ScalarSupport.UNSUPPORTED:
        return OperatingModeStatus.UNSUPPORTED if selected.mode is None else invalid
    if selected.mode is None:
        return OperatingModeStatus.UNAVAILABLE
    if selected.mode is ReportedOperatingMode.UNKNOWN:
        return OperatingModeStatus.UNKNOWN
    return OperatingModeStatus.DECLARED_SUPPLIED
