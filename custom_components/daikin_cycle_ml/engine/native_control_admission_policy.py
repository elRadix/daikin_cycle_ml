"""Pure native-control eligibility and exact scoped-grant consistency."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .native_control_contracts import (
    BindingSnapshot,
    MonotonicStamp,
    RequestedProposalMode,
    ScalarAskConsent,
    ScalarCapabilityStatus,
    SelectedEndpointScalarObservation,
    VersionedScalarCapability,
    VersionedScalarProposal,
    binding_matches,
    sample_fresh,
    scalar_capability_shape,
    scalar_proposal_matches,
    within_window,
)

_MAX = 2**63 - 1


class ConfiguredMode(Enum):
    OFF = "off"
    ADVISE = "advise"
    ASK = "ask"
    ACT = "act"


class GuardKind(Enum):
    PAIRING = "pairing"
    EXCLUSIVITY = "exclusivity"
    READINESS = "readiness"
    COMFORT = "comfort"
    OEM_SAFETY = "oem_safety"
    DWELL = "dwell"
    BUDGET = "budget"


class GuardState(Enum):
    PASS = "pass"
    BLOCK = "block"
    UNKNOWN = "unknown"


class DecisionStatus(Enum):
    OFF = "off"
    ADVICE_ONLY = "advice_only"
    ASK_ELIGIBLE = "ask_eligible"
    ACT_ELIGIBLE = "act_eligible"
    DENIED = "denied"


class DecisionReason(Enum):
    NONE = "none"
    INVALID_CONTEXT = "invalid_context"
    MODE_MISMATCH = "mode_mismatch"
    INVALID_GUARDS = "invalid_guards"
    STALE_GUARD = "stale_guard"
    BLOCKED_GUARD = "blocked_guard"
    UNKNOWN_GUARD = "unknown_guard"


@dataclass(frozen=True, slots=True)
class SelectedGuard:
    kind: GuardKind
    state: GuardState
    binding: BindingSnapshot
    policy_revision: int
    observed_at: MonotonicStamp
    max_age_s: int | float


@dataclass(frozen=True, slots=True)
class SelectedDecisionFacts:
    capability: VersionedScalarCapability
    current_prior: SelectedEndpointScalarObservation
    configured_mode: ConfiguredMode
    policy_revision: int
    feature: str
    principal_scope: str
    guards: tuple[SelectedGuard, ...]


@dataclass(frozen=True, slots=True)
class EffectiveDecision:
    status: DecisionStatus
    reason: DecisionReason
    guard: GuardKind | None = None


@dataclass(frozen=True, slots=True)
class ScopedAskGrant:
    feature: str
    policy_revision: int
    consent: ScalarAskConsent


class ActOptIn(Enum):
    EXPLICIT = "explicit"


@dataclass(frozen=True, slots=True)
class ScopedActGrant:
    feature: str
    policy_revision: int
    principal_scope: str
    capability: VersionedScalarCapability
    opt_in: ActOptIn
    issued: MonotonicStamp
    ttl_s: int | float


class AuthorityMatch(Enum):
    INVALID_OR_UNSELECTED = "invalid_or_unselected"
    EXACT_SCOPE_MATCH = "exact_scope_match"


def _identifier(value: object) -> bool:
    return (
        type(value) is str
        and 0 < len(value) <= 128
        and all(ch.isprintable() and not ch.isspace() for ch in value)
    )


def _revision(value: object) -> bool:
    return type(value) is int and 0 <= value <= _MAX


def _seconds(value: object) -> bool:
    return (type(value) is int or type(value) is float) and 0 <= value <= _MAX


def _stamp(value: MonotonicStamp, epoch: str) -> bool:
    return (
        type(value) is MonotonicStamp
        and type(value.epoch) is str
        and len(value.epoch) == len(epoch)
        and value.epoch == epoch
        and _seconds(value.seconds)
    )


def _denied(reason: DecisionReason, guard: GuardKind | None = None) -> EffectiveDecision:
    return EffectiveDecision(DecisionStatus.DENIED, reason, guard)


_MODE_LABEL = {
    ConfiguredMode.ADVISE: RequestedProposalMode.ADVISE,
    ConfiguredMode.ASK: RequestedProposalMode.ASK,
    ConfiguredMode.ACT: RequestedProposalMode.ACT,
}


def _guard_result(
    guard: SelectedGuard, binding: BindingSnapshot, revision: int, now: MonotonicStamp
) -> DecisionReason:
    if (
        type(guard.state) is not GuardState
        or not binding_matches(binding, guard.binding)
        or not _revision(guard.policy_revision)
        or guard.policy_revision != revision
    ):
        return DecisionReason.INVALID_GUARDS
    if (
        not _stamp(guard.observed_at, binding.fence.epoch)
        or not _seconds(guard.max_age_s)
        or not sample_fresh(guard.observed_at, guard.max_age_s, now)
    ):
        return DecisionReason.STALE_GUARD
    if guard.state is GuardState.UNKNOWN:
        return DecisionReason.UNKNOWN_GUARD
    if guard.state is GuardState.BLOCK:
        return DecisionReason.BLOCKED_GUARD
    return DecisionReason.NONE


def evaluate_effective_decision(
    facts: SelectedDecisionFacts,
    selected: VersionedScalarProposal,
    declared: VersionedScalarProposal,
    now: MonotonicStamp,
) -> EffectiveDecision:
    """Evaluate independently selected facts; eligibility is not authority."""
    if (
        type(facts) is not SelectedDecisionFacts
        or type(facts.configured_mode) is not ConfiguredMode
        or not _revision(facts.policy_revision)
        or not _identifier(facts.feature)
        or not _identifier(facts.principal_scope)
    ):
        return _denied(DecisionReason.INVALID_CONTEXT)
    if facts.configured_mode is ConfiguredMode.OFF:
        return EffectiveDecision(DecisionStatus.OFF, DecisionReason.NONE)
    if not scalar_proposal_matches(selected, declared, facts.capability, facts.current_prior, now):
        return _denied(DecisionReason.INVALID_CONTEXT)
    if selected.mode is not _MODE_LABEL[facts.configured_mode]:
        return _denied(DecisionReason.MODE_MISMATCH)
    if facts.configured_mode is ConfiguredMode.ADVISE:
        return EffectiveDecision(DecisionStatus.ADVICE_ONLY, DecisionReason.NONE)
    if type(facts.guards) is not tuple or len(facts.guards) != len(GuardKind):
        return _denied(DecisionReason.INVALID_GUARDS)
    guards: dict[GuardKind, SelectedGuard] = {}
    for guard in facts.guards:
        if (
            type(guard) is not SelectedGuard
            or type(guard.kind) is not GuardKind
            or guard.kind in guards
        ):
            return _denied(DecisionReason.INVALID_GUARDS)
        guards[guard.kind] = guard
    for kind in GuardKind:
        reason = _guard_result(
            guards[kind], facts.capability.capability.binding, facts.policy_revision, now
        )
        if reason is not DecisionReason.NONE:
            return _denied(reason, kind)
    status = (
        DecisionStatus.ASK_ELIGIBLE
        if facts.configured_mode is ConfiguredMode.ASK
        else DecisionStatus.ACT_ELIGIBLE
    )
    return EffectiveDecision(status, DecisionReason.NONE)


def _ask_valid(
    grant: ScopedAskGrant,
    facts: SelectedDecisionFacts,
    selected: VersionedScalarProposal,
    now: MonotonicStamp,
) -> bool:
    consent = grant.consent
    return (
        type(consent) is ScalarAskConsent
        and type(consent.schema_version) is int
        and consent.schema_version == 1
        and _identifier(consent.consent_id)
        and _identifier(consent.principal_scope)
        and consent.principal_scope == facts.principal_scope
        and scalar_proposal_matches(
            selected, consent.proposal, facts.capability, facts.current_prior, now
        )
        and _stamp(consent.approved_at, selected.issued.epoch)
        and _seconds(consent.ttl_s)
        and selected.issued.seconds <= consent.approved_at.seconds
        and within_window(consent.approved_at, consent.ttl_s, now)
    )


def _act_valid(
    grant: ScopedActGrant,
    facts: SelectedDecisionFacts,
    selected: VersionedScalarProposal,
    now: MonotonicStamp,
) -> bool:
    return (
        grant.opt_in is ActOptIn.EXPLICIT
        and _identifier(grant.principal_scope)
        and grant.principal_scope == facts.principal_scope
        and scalar_capability_shape(facts.capability, grant.capability)
        is ScalarCapabilityStatus.DECLARED_EXPECTED
        and _stamp(grant.issued, selected.issued.epoch)
        and _seconds(grant.ttl_s)
        and grant.issued.seconds <= selected.issued.seconds
        and within_window(grant.issued, grant.ttl_s, now)
    )


def _feature_scope(grant: ScopedAskGrant | ScopedActGrant, facts: SelectedDecisionFacts) -> bool:
    return (
        _identifier(grant.feature)
        and grant.feature == facts.feature
        and _revision(grant.policy_revision)
        and grant.policy_revision == facts.policy_revision
    )


def match_scoped_authority(
    facts: SelectedDecisionFacts,
    selected: VersionedScalarProposal,
    declared: VersionedScalarProposal,
    selected_grant: ScopedAskGrant | ScopedActGrant | None,
    declared_grant: ScopedAskGrant | ScopedActGrant | None,
    now: MonotonicStamp,
) -> AuthorityMatch:
    """Compare independently selected scope, not actor identity or replay state."""
    status = evaluate_effective_decision(facts, selected, declared, now).status
    if (
        status is DecisionStatus.ASK_ELIGIBLE
        and type(selected_grant) is ScopedAskGrant
        and type(declared_grant) is ScopedAskGrant
        and _feature_scope(selected_grant, facts)
        and _feature_scope(declared_grant, facts)
        and _ask_valid(selected_grant, facts, selected, now)
        and _ask_valid(declared_grant, facts, selected, now)
    ):
        left, right = selected_grant.consent, declared_grant.consent
        if (
            left.consent_id == right.consent_id
            and left.approved_at == right.approved_at
            and left.ttl_s == right.ttl_s
        ):
            return AuthorityMatch.EXACT_SCOPE_MATCH
    if (
        status is DecisionStatus.ACT_ELIGIBLE
        and type(selected_grant) is ScopedActGrant
        and type(declared_grant) is ScopedActGrant
        and _feature_scope(selected_grant, facts)
        and _feature_scope(declared_grant, facts)
        and _act_valid(selected_grant, facts, selected, now)
        and _act_valid(declared_grant, facts, selected, now)
        and selected_grant.issued == declared_grant.issued
        and selected_grant.ttl_s == declared_grant.ttl_s
    ):
        return AuthorityMatch.EXACT_SCOPE_MATCH
    return AuthorityMatch.INVALID_OR_UNSELECTED
