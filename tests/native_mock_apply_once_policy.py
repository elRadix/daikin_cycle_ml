"""Pure mock-only Apply Once scope matching; no permission or consumption."""

from dataclasses import dataclass

from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    AuthorityMatch,
    DecisionStatus,
    SelectedDecisionFacts,
    _identifier,
    _revision,
    _seconds,
    _stamp,
    evaluate_effective_decision,
)
from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    MonotonicStamp,
    Role,
    ScalarCapabilityStatus,
    VersionedScalarCapability,
    VersionedScalarProposal,
    scalar_capability_shape,
    scalar_proposal_matches,
    within_window,
)


@dataclass(frozen=True, slots=True)
class ApplyOnceKey:
    issuer_scope: str
    grant_id: str


@dataclass(frozen=True, slots=True)
class ApplyOnceRequest:
    intent: VersionedScalarProposal
    manual_request_id: str


@dataclass(frozen=True, slots=True)
class SelectedApplyOnceGrant:
    schema_version: int
    request: ApplyOnceRequest
    key: ApplyOnceKey
    capability: VersionedScalarCapability
    principal_scope: str
    feature: str
    policy_revision: int
    approved_at: MonotonicStamp
    ttl_s: int | float


def match_apply_once_authority(
    facts: SelectedDecisionFacts,
    selected_proposal: VersionedScalarProposal,
    declared_request: ApplyOnceRequest,
    selected_grant: SelectedApplyOnceGrant | None,
    declared_grant: SelectedApplyOnceGrant | None,
    now: MonotonicStamp,
) -> AuthorityMatch:
    """Match selected live facts; the shared mock journal owns consumption."""
    invalid = AuthorityMatch.INVALID_OR_UNSELECTED
    if (
        type(declared_request) is not ApplyOnceRequest
        or not _identifier(declared_request.manual_request_id)
        or evaluate_effective_decision(facts, selected_proposal, declared_request.intent, now).status
        is not DecisionStatus.ASK_ELIGIBLE
        or facts.capability.capability.binding.endpoint.role is not Role.DHW_TARGET
    ):
        return invalid
    epoch = selected_proposal.issued.epoch

    def valid(grant: SelectedApplyOnceGrant | None) -> bool:
        return (
            type(grant) is SelectedApplyOnceGrant
            and type(grant.schema_version) is int and grant.schema_version == 1
            and type(grant.key) is ApplyOnceKey
            and _identifier(grant.key.issuer_scope) and _identifier(grant.key.grant_id)
            and type(grant.request) is ApplyOnceRequest
            and _identifier(grant.request.manual_request_id)
            and grant.request.manual_request_id == declared_request.manual_request_id
            and scalar_proposal_matches(selected_proposal, grant.request.intent, facts.capability, facts.current_prior, now)
            and _identifier(grant.principal_scope) and grant.principal_scope == facts.principal_scope
            and _identifier(grant.feature) and grant.feature == facts.feature
            and _revision(grant.policy_revision) and grant.policy_revision == facts.policy_revision
            and scalar_capability_shape(facts.capability, grant.capability) is ScalarCapabilityStatus.DECLARED_EXPECTED
            and _stamp(grant.approved_at, epoch) and _seconds(grant.ttl_s)
            and selected_proposal.issued.seconds <= grant.approved_at.seconds
            and within_window(grant.approved_at, grant.ttl_s, now)
        )

    if not valid(selected_grant) or not valid(declared_grant) or selected_grant != declared_grant:
        return invalid
    return AuthorityMatch.EXACT_SCOPE_MATCH
