"""Diagnostic-only comparisons do not extend mode, role or writer authority."""

from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import ConfiguredMode
from custom_components.daikin_cycle_ml.engine.native_control_intent import (
    RequestedProposalMode,
    VersionedScalarProposal,
)
from custom_components.daikin_cycle_ml.engine.native_control_lifecycle_contract import (
    LifecycleEvidenceStatus as Status,
)
from custom_components.daikin_cycle_ml.engine.native_control_lifecycle_contract import (
    LiveAuthorityRef,
    LiveLifecycleEvidenceV1,
    compare_lifecycle_evidence,
    compare_live_mock_lifecycle,
)
from custom_components.daikin_cycle_ml.engine.native_control_lifecycle_contract import (
    LiveLifecycleReason as Reason,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    EndpointObservationHeader,
    EndpointOperatingMode,
    EndpointScalarObservation,
    OperatingModeSource,
    OperatingModeStatus,
    ReportedOperatingMode,
    ScalarSupport,
    SelectedEndpointObservation,
    SelectedEndpointScalarObservation,
    SelectedOperatingMode,
    SelectedScalarCapability,
    VersionedScalarCapability,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import MonotonicStamp, Role
from tests.test_1087_native_control_lifecycle_contract import _COMPLETE, _NOW


def _live(configured: ConfiguredMode, requested: RequestedProposalMode, role: Role) -> LiveLifecycleEvidenceV1:
    command, readback = _COMPLETE.command, _COMPLETE.readback
    assert command is not None and readback is not None
    old = _COMPLETE.journal.binding
    binding = replace(old, endpoint=replace(old.endpoint, role=role))
    journal = replace(_COMPLETE.journal, binding=binding)
    lifecycle = replace(_COMPLETE, journal=journal, readback=replace(readback, reading=replace(readback.reading, binding=binding)))
    epoch = binding.fence.epoch
    received, issued = MonotonicStamp(epoch, 9), MonotonicStamp(epoch, 10)
    capability = VersionedScalarCapability(1, SelectedScalarCapability(binding, ScalarSupport.EXPECTED, command.limits))
    prior = SelectedEndpointScalarObservation(SelectedEndpointObservation(binding, 1, received, 5), command.original, command.limits)
    proposal = VersionedScalarProposal(
        1, journal.action_id, capability,
        EndpointScalarObservation(EndpointObservationHeader(binding, 1, received), command.original),
        command.wanted, requested, issued, 3,
    )
    return LiveLifecycleEvidenceV1(1, lifecycle, capability, prior, proposal,
        LiveAuthorityRef(configured, "fixture-principal", "fixture-feature", 4, issued, MonotonicStamp(epoch, 13)))


@pytest.mark.parametrize(("configured", "requested", "role"), [
    (ConfiguredMode.ASK, RequestedProposalMode.ASK, Role.DHW_TARGET),
    (ConfiguredMode.ACT, RequestedProposalMode.ACT, Role.LWT_ABSOLUTE),
])
def test_exact_live_context_only_compares_diagnostic(
    configured: ConfiguredMode, requested: RequestedProposalMode, role: Role,
) -> None:
    good = _live(configured, requested, role)
    authority, command = good.authority, good.lifecycle.command
    assert authority is not None and command is not None
    exact = compare_live_mock_lifecycle(good, good, _NOW)
    assert (exact.status, exact.reason, exact.operating_mode) == (
        Status.EXACT_CORROBORATED, Reason.CORROBORATED, OperatingModeStatus.UNAVAILABLE,
    )
    mismatch = replace(good, authority=replace(authority, principal_scope="other-principal"))
    assert compare_live_mock_lifecycle(good, mismatch, _NOW).status is Status.DIFFERENT
    expired = replace(good, authority=replace(authority, expires_at=MonotonicStamp(authority.checked_at.epoch, 11)))
    assert compare_live_mock_lifecycle(good, expired, _NOW).reason is Reason.OUTSIDE_RECORDED_WINDOW
    assert compare_live_mock_lifecycle(good, replace(good, authority=None), _NOW).status is Status.INCOMPLETE
    recorded = replace(good, lifecycle=replace(good.lifecycle, readback=None))
    assert compare_live_mock_lifecycle(recorded, recorded, _NOW).reason is Reason.RECORDED_ONLY
    if role is Role.DHW_TARGET:
        assert compare_lifecycle_evidence(good.lifecycle, good.lifecycle, _NOW) is Status.INVALID
    assert compare_live_mock_lifecycle(good, None, _NOW).status is Status.INCOMPLETE
    ack_only = replace(good, lifecycle=replace(good.lifecycle, admission=None, readback=None))
    assert compare_live_mock_lifecycle(good, ack_only, _NOW).status is Status.INCOMPLETE
    for malformed in (
        replace(good, schema_version=True),
        replace(good, authority=replace(authority, policy_revision=True)),
        replace(good, proposal=replace(good.proposal, requested=command.original)),
        replace(good, lifecycle=replace(good.lifecycle, command=replace(command, original=command.wanted))),
    ):
        assert compare_live_mock_lifecycle(good, malformed, _NOW).reason is Reason.INVALID_CONTEXT
    elapsed = replace(good, proposal=replace(good.proposal, ttl_s=1))
    assert compare_live_mock_lifecycle(good, elapsed, _NOW).reason is Reason.OUTSIDE_RECORDED_WINDOW


@pytest.mark.parametrize(("configured", "requested", "role"), [
    (ConfiguredMode.ASK, RequestedProposalMode.ASK, Role.LWT_ABSOLUTE),
    (ConfiguredMode.ACT, RequestedProposalMode.ACT, Role.DHW_TARGET),
    (ConfiguredMode.OFF, RequestedProposalMode.ASK, Role.DHW_TARGET),
    (ConfiguredMode.ASK, RequestedProposalMode.ASK, Role.CAP_VALUE),
])
def test_other_modes_and_roles_remain_unsupported(
    configured: ConfiguredMode, requested: RequestedProposalMode, role: Role,
) -> None:
    candidate = _live(configured, requested, role)
    assert compare_live_mock_lifecycle(candidate, candidate, _NOW).reason is Reason.UNSUPPORTED_MODE_ROLE


@pytest.mark.parametrize("cut", ["exact", "unknown", "missing", "foreign"])
def test_optional_indoor_report_stays_separate(cut: str) -> None:
    good = _live(ConfiguredMode.ACT, RequestedProposalMode.ACT, Role.LWT_ABSOLUTE)
    observed = MonotonicStamp(_NOW.epoch, _NOW.seconds - 1)
    original = good.lifecycle.journal.binding
    resource = replace(original.resource, component_id="indoor-report")
    if cut == "foreign":
        resource = replace(resource, installation_id="foreign-site")
    binding = replace(original, resource=resource, endpoint=replace(
        original.endpoint, backend="espaltherma", channel="reported_indoor_mode", role=Role.HVAC_MODE,
    ))
    source = OperatingModeSource.ESPALTHERMA_INDOOR
    mode = ReportedOperatingMode.UNKNOWN if cut == "unknown" else ReportedOperatingMode.DHW
    selected = SelectedOperatingMode(
        SelectedEndpointObservation(binding, 1, observed, 5), source, ScalarSupport.EXPECTED, mode,
    )
    report = EndpointOperatingMode(EndpointObservationHeader(binding, 1, observed), source, mode)
    candidate = replace(good, selected_report=selected, reported=None if cut == "missing" else report)
    result = compare_live_mock_lifecycle(candidate, candidate, _NOW)
    if cut in {"exact", "unknown"}:
        assert result.status is Status.EXACT_CORROBORATED
        assert result.operating_mode is (
            OperatingModeStatus.UNKNOWN if cut == "unknown" else OperatingModeStatus.DECLARED_SUPPLIED
        )
    else:
        assert result.reason is Reason.INVALID_CONTEXT


def test_pre_marker_check_cannot_impersonate_final() -> None:
    good = _live(ConfiguredMode.ACT, RequestedProposalMode.ACT, Role.LWT_ABSOLUTE)
    authority, marker = good.authority, good.lifecycle.journal.marker
    assert authority is not None and marker is not None
    earlier = MonotonicStamp(marker.stamped.epoch, marker.stamped.seconds - 1)
    assert good.prior.header.observed_at == earlier
    early = replace(good, authority=replace(authority, checked_at=earlier),
                    proposal=replace(good.proposal, issued=earlier))
    assert compare_live_mock_lifecycle(early, early, _NOW).reason is Reason.OUTSIDE_RECORDED_WINDOW
