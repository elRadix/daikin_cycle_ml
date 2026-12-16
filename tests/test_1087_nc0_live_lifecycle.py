"""Joined offline gateway, durable bytes and independent causal source."""

from dataclasses import replace
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    Readback,
    ReadbackOrigin,
)
from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    ConfiguredMode,
    ScopedActGrant,
    ScopedAskGrant,
)
from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    JOURNAL_SCHEMA_VERSION,
    JournalMarker,
    JournalSnapshot,
)
from custom_components.daikin_cycle_ml.engine.native_control_lifecycle_contract import (
    AdmissionRef,
    CausalReadbackRef,
    CommandRef,
    LifecycleEvidenceStatus,
    LifecycleEvidenceV1,
    LiveAuthorityRef,
    LiveLifecycleEvidenceV1,
    TransportFact,
    compare_live_mock_lifecycle,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    OperatingModeStatus,
    SelectedEndpointObservation,
    SelectedEndpointScalarObservation,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import MonotonicStamp, Role
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import HomeAssistant
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import (
    FakeReceipt,
    GatewayStatus,
    MockEnvelope,
    MockSelectedContext,
    _mock_scope,
)
from tests.native_mock_gateway_async import run_detached_mock_act, run_detached_mock_gateway
from tests.native_mock_journal import (
    Fault,
    FixtureEligibility,
    PersistStatus,
    Phase,
    Result,
    SelectedMockScope,
    Snapshot,
)
from tests.native_mock_journal_file import SnapshotFile, _unpack_record
from tests.native_mock_prepared_async import DetachedActObservation, DetachedPrepared
from tests.test_1087_native_mock_gateway_act import ACT_CONTEXT, ACT_EMPTY, ACT_REQUEST
from tests.test_1087_native_mock_gateway_integration import CONTEXT, EMPTY, REQUEST


def _metadata(mode: ConfiguredMode, grant: ScopedAskGrant | ScopedActGrant | None,
              checked_at: MonotonicStamp) -> LiveAuthorityRef:
    """Nonredeemable metadata only; the journal keeps the original typed claim."""
    if type(grant) is ScopedAskGrant:
        issued = grant.consent.approved_at
        ttl, scope = grant.consent.ttl_s, grant.consent.principal_scope
    else:
        assert type(grant) is ScopedActGrant
        issued = grant.issued
        ttl, scope = grant.ttl_s, grant.principal_scope
    return LiveAuthorityRef(
        mode, scope, grant.feature, grant.policy_revision, checked_at, MonotonicStamp(issued.epoch, issued.seconds + ttl),
    )


@pytest.mark.parametrize("mode", [ConfiguredMode.ASK, ConfiguredMode.ACT])
async def test_live_causal_lifecycle_keeps_the_exact_original_scope(
    hass: HomeAssistant, tmp_path: Path, mode: ConfiguredMode,
) -> None:
    is_act = mode is ConfiguredMode.ACT
    chosen, request, empty = (ACT_CONTEXT, ACT_REQUEST, ACT_EMPTY) if is_act else (CONTEXT, REQUEST, EMPTY)
    action = request.action
    clock = chosen.now
    binding = chosen.backend.binding
    latest_choice: MockSelectedContext | None = None
    final_witness: list[tuple[MockSelectedContext, MockEnvelope, FakeReceipt]] = []
    actual_commits: list[Snapshot] = []

    class WitnessedBytes(SnapshotFile):
        def _replace(self, blob: bytes, fault: Fault) -> PersistStatus:
            status = super()._replace(blob, fault)
            if status is PersistStatus.COMMITTED:
                _, persisted = _unpack_record(blob)
                if persisted.rows:
                    actual_commits.append(persisted)
            return status

    class WitnessedEndpoint(IndependentMockEndpoint):
        def invoke(self, envelope: MockEnvelope) -> FakeReceipt:
            assert latest_choice is not None
            assert [snapshot.rows[0].phase for snapshot in actual_commits] == [Phase.PREPARED, Phase.DISPATCH_RISK]
            assert not final_witness
            receipt = super().invoke(envelope)
            final_witness.append((latest_choice, envelope, receipt))
            return receipt

    def select_current() -> MockSelectedContext:
        nonlocal latest_choice
        latest_choice = replace(chosen, now=clock)
        return latest_choice

    def scope() -> SelectedMockScope:
        return replace(_mock_scope(chosen), now=clock)

    def gate() -> FixtureEligibility:
        state = driver.snapshot()
        assert state is not None and type(clock.seconds) is int
        return FixtureEligibility(action, action.owner, state.revision, clock.seconds, chosen.expires_at)

    def select_act() -> DetachedActSelection:
        state = driver.snapshot()
        assert state is not None
        return DetachedActSelection(request, replace(chosen, now=clock), state.revision)

    observed_act: DetachedActObservation | None = None
    lease, enrollment = await hass.async_add_executor_job(WitnessedBytes.enroll_scoped_pristine, tmp_path, empty)
    endpoint = WitnessedEndpoint(binding, "live-scope-witness", lambda: clock, lose_transport_ack=True)
    source = EndpointJournalSource(endpoint)
    driver = DetachedPrepared(
        lease, empty, hass.async_add_executor_job, gate, scope, source=source,
        select_act=select_act if is_act else None,
        select_act_observation=(lambda: observed_act) if is_act else None,
    )
    service_calls: list[object] = []
    unlisten = hass.bus.async_listen(EVENT_CALL_SERVICE, service_calls.append)
    try:
        if is_act:
            result = await run_detached_mock_act(request, driver, select_current, source)
        else:
            result = await run_detached_mock_gateway(request, driver, scope(), select_current, source, collect_admission=True)
        assert result is GatewayStatus.MOCK_ADMISSION_RECORDED
        before = driver.snapshot()
        assert before is not None
        row, = before.rows
        assert row.phase is Phase.ADMITTED and row.admission is not None
        (captured, envelope, transport), = final_witness
        assert captured.facts.configured_mode is mode and transport is FakeReceipt.UNKNOWN
        assert captured.action == envelope.action == row.action == action
        assert row.marker_scope is not None and envelope.binding == row.marker_scope.binding == binding
        assert envelope.marker_revision == row.marker_revision
        assert actual_commits[-1] == before and before.in_flight == {action.owner.resource}
        if is_act:
            assert action.act_key is not None and before.act_claims == {action.act_key} and not before.claims
        else:
            assert action.nonce is not None and before.claims == {action.nonce} and not before.act_claims
        assert source.select_latest_readback(row.admission) is None
        issued = endpoint.select_admission(envelope)
        assert issued is not None and source.select_admission(action, binding, envelope.marker_revision) == row.admission

        clock = replace(clock, seconds=clock.seconds + 2)
        received = endpoint.observe(issued, action.wanted)
        independent = source.select_latest_readback(row.admission)
        assert received is not None and independent is not None and independent.sequence == received.sequence
        if is_act:
            observed_act = DetachedActObservation(
                action, action.owner, scope(), before.revision, replace(chosen.backend, observed=clock), 3, independent,
            )
            outcome, confirmed = await driver.confirm_detached_act(row, independent)
        else:
            outcome, confirmed = await driver.confirm_detached(row, independent)
        assert outcome is Result.CONFIRMED and confirmed is not None and confirmed.phase is Phase.CONFIRMED
        assert confirmed.admission == row.admission and confirmed.restore_original == action.original
        assert confirmed.confirmed_sequence == received.sequence and confirmed.confirmed_at == received.observed
        after = driver.snapshot()
        assert after is not None and actual_commits[-1] == after
        lineage, persisted = _unpack_record(await hass.async_add_executor_job(lease.path.read_bytes))
        assert lineage == enrollment.lineage and persisted == after
        assert [snapshot.rows[0].phase for snapshot in actual_commits] == [
            Phase.PREPARED, Phase.DISPATCH_RISK, Phase.ADMITTED, Phase.CONFIRMED,
        ]
        assert after.in_flight == before.in_flight and after.claims == before.claims and after.act_claims == before.act_claims

        # Independently selected FINAL context + durable bytes + selected latest.
        # The declaration is separately projected from the request and actual source observation.
        assert binding.endpoint.role is (Role.LWT_ABSOLUTE if is_act else Role.DHW_TARGET)
        selected_latest = source.select_latest_readback(row.admission)
        assert selected_latest is not None and selected_latest == independent
        stored, = persisted.rows
        assert stored.admission is not None and stored.marker_scope is not None and stored.marker_revision is not None
        prepared, marked = actual_commits[:2]
        prepared_row, = prepared.rows
        marked_row, = marked.rows
        assert marked_row.marker_scope is not None and marked_row.marker_revision == marked.revision
        assert prepared_row.action == marked_row.action == stored.action == action
        assert prepared_row.restore_original == captured.facts.current_prior.value == action.original
        selected_snapshot = JournalSnapshot(
            JOURNAL_SCHEMA_VERSION, lineage, persisted.revision, stored.marker_scope.binding,
            stored.action.action_id, JournalMarker(stored.marker_revision, stored.marker_scope.now),
        )
        declared_snapshot = JournalSnapshot(
            JOURNAL_SCHEMA_VERSION, enrollment.lineage, after.revision, envelope.binding,
            envelope.action.action_id, JournalMarker(envelope.marker_revision, marked_row.marker_scope.now),
        )
        selected_ref = LifecycleEvidenceV1(
            1, selected_snapshot, CommandRef(
                prepared_row.action.fingerprint, prepared_row.restore_original, stored.action.wanted, stored.marker_scope.limits,
            ),
            AdmissionRef(stored.admission.admission_id, stored.marker_revision, stored.admission.sequence, stored.admission.observed),
            CausalReadbackRef(selected_latest.admission_id, selected_latest.admitted_sequence, Readback(
                selected_latest.binding, selected_latest.action.action_id, selected_latest.observed,
                selected_latest.value, ReadbackOrigin.MOCK_INDEPENDENT, selected_latest.sequence,
            )),
            TransportFact.UNKNOWN, clock, 30, 0,
        )
        requested_limits = request.proposal.capability.capability.limits
        assert requested_limits is not None
        declared_ref = LifecycleEvidenceV1(
            1, declared_snapshot, CommandRef(
                envelope.action.fingerprint, request.proposal.prior.value, request.proposal.requested, requested_limits,
            ),
            AdmissionRef(issued.admission_id, issued.marker_revision, issued.sequence, issued.observed),
            CausalReadbackRef(issued.admission_id, issued.sequence, Readback(
                issued.binding, issued.action.action_id, received.observed, received.value, received.origin, received.sequence,
            )),
            TransportFact.UNKNOWN, clock, 30, 0,
        )
        prior = request.proposal.prior
        declared_prior = SelectedEndpointScalarObservation(SelectedEndpointObservation(
            prior.header.binding, prior.header.sequence, prior.header.observed_at, chosen.facts.current_prior.header.max_age_s,
        ), prior.value, requested_limits)
        retained = LiveLifecycleEvidenceV1(
            1, selected_ref, captured.facts.capability, captured.facts.current_prior, captured.proposal,
            _metadata(captured.facts.configured_mode, captured.grant, captured.now),
        )
        proposed = LiveLifecycleEvidenceV1(
            1, declared_ref, request.proposal.capability, declared_prior, request.proposal,
            _metadata(mode, request.grant, marked_row.marker_scope.now),
        )
        assert retained is not proposed
        verdict = compare_live_mock_lifecycle(retained, proposed, clock)
        assert verdict.status is LifecycleEvidenceStatus.EXACT_CORROBORATED
        assert verdict.operating_mode is OperatingModeStatus.UNAVAILABLE
        assert compare_live_mock_lifecycle(retained, replace(proposed, authority=None), clock).status is LifecycleEvidenceStatus.INCOMPLETE
        authority = proposed.authority
        assert authority is not None
        wrong_mode = ConfiguredMode.ASK if is_act else ConfiguredMode.ACT
        wrong = replace(proposed, authority=replace(authority, mode=wrong_mode))
        assert compare_live_mock_lifecycle(wrong, wrong, clock).status is LifecycleEvidenceStatus.INVALID
        wrong_principal = replace(proposed, authority=replace(authority, principal_scope="sibling-principal"))
        assert compare_live_mock_lifecycle(retained, wrong_principal, clock).status is LifecycleEvidenceStatus.DIFFERENT
        proof = declared_ref.readback
        assert proof is not None
        optimistic = replace(proposed, lifecycle=replace(declared_ref, readback=replace(
            proof, reading=replace(proof.reading, origin=ReadbackOrigin.OPTIMISTIC),
        )))
        assert compare_live_mock_lifecycle(retained, optimistic, clock).status is LifecycleEvidenceStatus.INVALID
        assert len(final_witness) == endpoint.invocations == 1 and not service_calls
    finally:
        unlisten()
        await driver.close()
