"""Pure native-control proposal and Ask acknowledgement consistency."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .native_control_observation import (
    BindingSnapshot,
    EndpointScalarObservation,
    ScalarCapabilityStatus,
    ScalarObservationStatus,
    SelectedEndpointScalarObservation,
    VersionedScalarCapability,
    binding_matches,
    classify_scalar_observation,
    scalar_capability_shape,
)
from .native_control_shapes import (
    _MAX_HEADER_IDENTIFIER,
    MonotonicStamp,
    Quantity,
    _age,
    _bounded_scalar,
    _exact,
    _header_seconds,
    _identifier,
    _stamp_for_epoch,
    valid_quantity,
    within_window,
)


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
