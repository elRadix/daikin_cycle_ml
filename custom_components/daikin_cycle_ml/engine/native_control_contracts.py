"""Pure shape validation for proposed native control; no binding or authority."""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from fractions import Fraction

_MAX_HEADER_IDENTIFIER = 128
_MAX_HEADER_COUNTER = 2**63 - 1
_DIGEST_DIGITS = frozenset("0123456789abcdef")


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


class RequestedProposalMode(Enum):
    """Intent label only; never an effective control mode or permission."""

    ADVISE = "advise"
    ASK = "ask"
    ACT = "act"


@dataclass(frozen=True, slots=True)
class VersionedScalarProposal:
    """Immutable proposal shape with the complete original prior scalar."""

    schema_version: int
    proposal_id: str
    capability: VersionedScalarCapability
    prior: EndpointScalarObservation
    requested: Quantity
    mode: RequestedProposalMode
    issued: MonotonicStamp
    ttl_s: int | float


@dataclass(frozen=True, slots=True)
class ScalarAskConsent:
    """Versioned declared consent shape, not proof of permission."""

    schema_version: int
    consent_id: str
    proposal: VersionedScalarProposal
    principal_scope: str
    approved_at: MonotonicStamp
    ttl_s: int | float


class ConsentReplayState(Enum):
    """State supplied independently of the declaration, never mutated here."""

    UNCONSUMED = "unconsumed"
    CONSUMED = "consumed"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class SelectedAskReplaySnapshot:
    """Separately selected replay snapshot; does not reserve or consume anything."""

    consent_id: str
    proposal_id: str
    binding: BindingSnapshot
    principal_scope: str
    state: ConsentReplayState


class AskConsentPreflight(Enum):
    """Exact preflight match is neither authorization nor one-use admission."""

    INVALID_OR_UNSELECTED = "invalid_or_unselected"
    EXACT_PREFLIGHT_MATCH = "exact_preflight_match"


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



def _bounded_scalar(value: object) -> bool:
    return (type(value) is int or type(value) is float) and -_MAX_HEADER_COUNTER <= value <= _MAX_HEADER_COUNTER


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



def _proposal_matches_current(
    proposal: VersionedScalarProposal,
    current_capability: VersionedScalarCapability,
    current_prior: SelectedEndpointScalarObservation,
    now: MonotonicStamp,
) -> bool:
    if (
        type(proposal) is not VersionedScalarProposal
        or type(proposal.schema_version) is not int
        or proposal.schema_version != 1
        or not _identifier(proposal.proposal_id, _MAX_HEADER_IDENTIFIER)
        or type(proposal.mode) is not RequestedProposalMode
        or scalar_capability_shape(current_capability, proposal.capability)
        is not ScalarCapabilityStatus.DECLARED_EXPECTED
        or classify_scalar_observation(current_capability.capability, current_prior, proposal.prior, now)
        is not ScalarObservationStatus.DECLARED_SUPPLIED
    ):
        return False

    current = current_capability.capability
    if (
        type(proposal.requested) is not Quantity
        or not _bounded_scalar(proposal.requested.magnitude)
        or current.limits is None
        or not valid_quantity(current.binding.endpoint.role, proposal.requested, current.limits)
    ):
        return False

    return (
        _stamp_for_epoch(proposal.issued, current.binding.fence.epoch)
        and _header_seconds(proposal.ttl_s)
        and _age(current_prior.header.observed_at, proposal.issued) is not None
        and within_window(proposal.issued, proposal.ttl_s, now)
    )


def scalar_proposal_matches(
    selected: VersionedScalarProposal,
    declared: VersionedScalarProposal,
    current_capability: VersionedScalarCapability,
    current_prior: SelectedEndpointScalarObservation,
    now: MonotonicStamp,
) -> bool:
    """Check exact proposal equality against selected context; does not authorize or consume it."""

    return (
        _proposal_matches_current(selected, current_capability, current_prior, now)
        and _proposal_matches_current(declared, current_capability, current_prior, now)
        and selected.proposal_id == declared.proposal_id
        and selected.mode is declared.mode
        and _exact(selected.requested.magnitude) == _exact(declared.requested.magnitude)
        and _exact(selected.issued.seconds) == _exact(declared.issued.seconds)
        and _exact(selected.ttl_s) == _exact(declared.ttl_s)
    )



def _scalar_ask_consent_v1(consent: ScalarAskConsent) -> bool:
    return (
        type(consent) is ScalarAskConsent
        and type(consent.schema_version) is int
        and consent.schema_version == 1
        and _identifier(consent.consent_id, _MAX_HEADER_IDENTIFIER)
        and _identifier(consent.principal_scope, _MAX_HEADER_IDENTIFIER)
    )


def _ask_replay_matches(replay: SelectedAskReplaySnapshot | None, selected: ScalarAskConsent) -> bool:
    return (
        type(replay) is SelectedAskReplaySnapshot
        and replay.state is ConsentReplayState.UNCONSUMED
        and _identifier(replay.consent_id, _MAX_HEADER_IDENTIFIER)
        and replay.consent_id == selected.consent_id
        and _identifier(replay.proposal_id, _MAX_HEADER_IDENTIFIER)
        and replay.proposal_id == selected.proposal.proposal_id
        and _identifier(replay.principal_scope, _MAX_HEADER_IDENTIFIER)
        and replay.principal_scope == selected.principal_scope
        and binding_matches(selected.proposal.capability.capability.binding, replay.binding)
    )


def _ask_consent_time_valid(consent: ScalarAskConsent, now: MonotonicStamp, epoch: str) -> bool:
    return (
        _stamp_for_epoch(consent.approved_at, epoch)
        and _header_seconds(consent.ttl_s)
        and _age(consent.proposal.issued, consent.approved_at) is not None
        and within_window(consent.approved_at, consent.ttl_s, now)
    )


def scalar_ask_consent_preflight(
    selected: ScalarAskConsent,
    declared: ScalarAskConsent,
    replay: SelectedAskReplaySnapshot | None,
    current_capability: VersionedScalarCapability,
    current_prior: SelectedEndpointScalarObservation,
    now: MonotonicStamp,
) -> AskConsentPreflight:
    """Match Ask consent against independent snapshots; no authorization or consumption."""

    invalid = AskConsentPreflight.INVALID_OR_UNSELECTED
    if (
        not _scalar_ask_consent_v1(selected)
        or not _scalar_ask_consent_v1(declared)
        or selected.consent_id != declared.consent_id
        or selected.principal_scope != declared.principal_scope
        or not scalar_proposal_matches(selected.proposal, declared.proposal, current_capability, current_prior, now)
        or selected.proposal.mode is not RequestedProposalMode.ASK
        or not _ask_replay_matches(replay, selected)
    ):
        return invalid

    epoch = current_capability.capability.binding.fence.epoch
    if (
        _ask_consent_time_valid(selected, now, epoch)
        and _ask_consent_time_valid(declared, now, epoch)
        and _exact(selected.approved_at.seconds) == _exact(declared.approved_at.seconds)
        and _exact(selected.ttl_s) == _exact(declared.ttl_s)
    ):
        return AskConsentPreflight.EXACT_PREFLIGHT_MATCH
    return invalid
