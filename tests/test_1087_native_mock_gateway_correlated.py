"""One real fake endpoint for causal Ask admission and separately permitted restore."""

from dataclasses import replace

import pytest
from tests.test_1087_native_mock_gateway_integration import (
    ACTION,
    BACKEND,
    BINDING,
    CONTEXT,
    EMPTY,
    LIMITS,
    NOW,
    ORIGINAL,
    REQUEST,
    WANTED,
)

from custom_components.daikin_cycle_ml.engine.native_backend_contract import Writers
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import (
    GatewayStatus,
    MockEnvelope,
    MockRestoreContext,
    run_integrated_mock_gateway,
    run_integrated_mock_restore,
)
from tests.native_mock_journal import (
    FakeReservationStore,
    Fault,
    FixtureAuthority,
    Phase,
    RestorePhase,
    RestoreRequest,
    Result,
    SelectedMockScope,
    SelectedRestore,
)


def _scope(seconds):
    return SelectedMockScope(BINDING, LIMITS, replace(NOW, seconds=seconds))


RESTORE = RestoreRequest(ACTION, "restore-A", "separate-restore-nonce", ORIGINAL)
PERMIT = SelectedRestore(RESTORE, _scope(13), 4, 19, "independent-restore-permit")


def _scenario(*, lost_transport=False):
    clock = [NOW]
    source = EndpointJournalSource(IndependentMockEndpoint(
        BINDING, "correlated-source-A", lambda: clock[0], lose_transport_ack=lost_transport,
    ))
    authority = FixtureAuthority(scopes=tuple(_scope(seconds) for seconds in range(10, 18)), restore_permits=(PERMIT,))
    journal = FakeReservationStore(EMPTY, authority=authority, source=source)
    return clock, source, authority, journal


def _admit(journal, source, **fault):
    return run_integrated_mock_gateway(REQUEST, journal, lambda: CONTEXT,
                                       lambda *_: pytest.fail("separate callback bypass"),
                                       correlation=source, **fault)


def _reading(clock, source, admitted, seconds, value):
    clock[0] = replace(NOW, seconds=seconds)
    envelope = MockEnvelope(admitted.action, admitted.binding, admitted.marker_revision)
    event = source.endpoint.select_admission(envelope)
    assert event is not None
    observed = source.endpoint.observe(event, value)
    assert observed is not None
    selected = source.select_readback(admitted, observed.sequence)
    assert selected is not None
    return selected


def _confirmed():
    clock, source, authority, journal = _scenario()
    assert _admit(journal, source) is GatewayStatus.MOCK_ADMISSION_RECORDED
    admitted = journal.read_exact(ACTION)
    assert admitted is not None and admitted.phase is Phase.ADMITTED and admitted.admission is not None
    confirmation = _reading(clock, source, admitted.admission, 11, WANTED)
    status, confirmed = journal.record_correlated_outcome(ACTION, 3, _scope(12), confirmation)
    assert status is Result.CONFIRMED and confirmed is not None and confirmed.confirmed_at == confirmation.observed
    return clock, source, authority, journal, admitted.admission


def _restore_contexts(clock, source, admission, **changes):
    for seconds in (13, 14, 15):
        reading = _reading(clock, source, admission, seconds, WANTED)
        context = MockRestoreContext(PERMIT, _scope(seconds), reading, BACKEND, 20)
        yield changes.get(str(seconds), lambda value: value)(context)
    yield changes.get("final", lambda value: value)(context)


def test_dynamic_ask_ack_lost_can_only_settle_against_separate_source_readback():
    clock, source, authority, journal = _scenario(lost_transport=True)
    assert _admit(journal, source) is GatewayStatus.MOCK_ADMISSION_RECORDED
    assert source.endpoint.invocations == 1
    row = journal.read_exact(ACTION)
    assert row is not None and row.phase is Phase.ADMITTED and row.admission is not None
    assert source.select_readback(row.admission, 2) is None
    recovered = FakeReservationStore(journal.snapshot, authority=authority, source=source)
    assert _admit(recovered, source) is GatewayStatus.EXISTING and source.endpoint.invocations == 1
    selected = _reading(clock, source, row.admission, 11, WANTED)
    assert recovered.record_correlated_outcome(ACTION, 3, _scope(12), selected)[0] is Result.CONFIRMED


@pytest.mark.parametrize("event_fault,phase", [(Fault.BEFORE_COMMIT, Phase.DISPATCH_RISK), (Fault.LOSE_ACK, Phase.ADMITTED)])
def test_dynamic_ask_unknown_event_save_recovery_is_exact_and_never_reinvokes(event_fault, phase):
    clock, source, authority, journal = _scenario()
    assert _admit(journal, source, admission_fault=event_fault) is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    assert source.endpoint.invocations == 1
    recovered = FakeReservationStore(journal.snapshot, authority=authority, source=source)
    row = recovered.read_exact(ACTION)
    assert row is not None and row.phase is phase
    actual = source.select_admission(ACTION, BINDING, 2)
    assert actual is not None
    selected = _reading(clock, source, actual, 11, WANTED)
    result, _ = recovered.record_correlated_outcome(ACTION, recovered.snapshot.revision, _scope(12), selected)
    assert result is (Result.UNRESOLVED if phase is Phase.DISPATCH_RISK else Result.CONFIRMED)
    assert _admit(recovered, source) is GatewayStatus.EXISTING
    assert source.endpoint.invocations == 1


@pytest.mark.parametrize("change", ["causal_id", "sequence", "clock", "route"])
def test_dynamic_lone_readback_declaration_cannot_rewrite_source_evidence(change):
    clock, source, _, journal = _scenario()
    assert _admit(journal, source) is GatewayStatus.MOCK_ADMISSION_RECORDED
    row = journal.read_exact(ACTION)
    assert row is not None and row.admission is not None
    reading = _reading(clock, source, row.admission, 11, WANTED)
    if change == "causal_id":
        reading = replace(reading, admission_id="other")
    elif change == "sequence":
        reading = replace(reading, sequence=99)
    elif change == "clock":
        reading = replace(reading, observed=replace(NOW, seconds=12))
    else:
        reading = replace(reading, binding=replace(BINDING, source_revision=8))
    assert journal.record_correlated_outcome(ACTION, 3, _scope(12), reading)[0] is Result.UNRESOLVED
    assert source.endpoint.invocations == 1 and journal.snapshot.in_flight == {ACTION.owner.resource}


def test_dynamic_preexisting_event_is_not_newly_admitted_by_gateway():
    _, source, _, journal = _scenario()
    assert source.endpoint.invoke(MockEnvelope(ACTION, BINDING, 2)).name == "ACK"
    assert _admit(journal, source) is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    assert source.endpoint.invocations == 1
    row = journal.read_exact(ACTION)
    assert row is not None and row.phase is Phase.DISPATCH_RISK and row.admission is None


def test_dynamic_restore_uses_same_endpoint_and_releases_only_after_its_own_causal_readback():
    clock, source, _, journal, admitted = _confirmed()
    contexts = iter(_restore_contexts(clock, source, admitted))
    assert run_integrated_mock_restore(RESTORE, journal, lambda: next(contexts), source) is (
        GatewayStatus.MOCK_ADMISSION_RECORDED
    )
    row = journal.read_exact(ACTION)
    assert row is not None and row.restore is not None and row.restore.event is not None
    restored = row.restore
    assert restored.phase is RestorePhase.ADMITTED and source.endpoint.invocations == 2
    assert restored.event.action.action_id == RESTORE.restore_action_id
    assert restored.event.action.nonce == RESTORE.nonce
    assert restored.event.action.original == WANTED and restored.event.action.wanted == ORIGINAL
    assert restored.event.admission_id != admitted.admission_id and restored.event.sequence > admitted.sequence
    assert journal.snapshot.in_flight == {ACTION.owner.resource}
    selected = _reading(clock, source, restored.event, 16, ORIGINAL)
    assert journal.settle_restore(ACTION, 7, _scope(17), selected)[0] is Result.RELEASED
    assert not journal.snapshot.in_flight
    assert journal.snapshot.claims == {ACTION.nonce, RESTORE.nonce}
    assert source.endpoint.invocations == 2


@pytest.mark.parametrize("fault", [Fault.BEFORE_COMMIT, Fault.LOSE_ACK])
def test_dynamic_restore_marker_failure_never_invokes_and_retains_hold(fault):
    clock, source, _, journal, admitted = _confirmed()
    contexts = iter(_restore_contexts(clock, source, admitted))
    expected = GatewayStatus.DENIED if fault is Fault.BEFORE_COMMIT else GatewayStatus.MARKER_UNKNOWN
    assert run_integrated_mock_restore(RESTORE, journal, lambda: next(contexts), source, mark_fault=fault) is expected
    assert source.endpoint.invocations == 1
    assert journal.snapshot.in_flight == {ACTION.owner.resource}


@pytest.mark.parametrize("change", ["writer", "permit", "stopped"])
def test_dynamic_same_value_restore_denied_after_marker_when_authority_changes(change):
    clock, source, _, journal, admitted = _confirmed()
    def final(context):
        if change == "writer":
            return replace(context, backend=replace(BACKEND, writers=Writers.EXTERNAL_OWNER))
        if change == "permit":
            return replace(context, permit=None)
        return replace(context, stopped=True)

    stages = _restore_contexts(clock, source, admitted, final=final)
    outcome = run_integrated_mock_restore(RESTORE, journal, lambda: next(stages), source)
    assert outcome is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    assert source.endpoint.invocations == 1
    row = journal.read_exact(ACTION)
    assert row is not None and row.restore is not None and row.restore.phase is RestorePhase.RISK
    assert journal.snapshot.in_flight == {ACTION.owner.resource}
    assert journal.snapshot.claims == {ACTION.nonce, RESTORE.nonce}


def test_dynamic_ask_final_current_recheck_denies_same_value_external_writer():
    _, source, _, journal = _scenario()
    external = replace(CONTEXT, backend=replace(BACKEND, writers=Writers.EXTERNAL_OWNER))
    stages = iter([CONTEXT, CONTEXT, CONTEXT, external])
    result = run_integrated_mock_gateway(REQUEST, journal, lambda: next(stages),
                                         lambda *_: pytest.fail("separate callback bypass"), correlation=source)
    assert result is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN and source.endpoint.invocations == 0
    assert journal.read_exact(ACTION).phase is Phase.DISPATCH_RISK


def test_dynamic_ask_final_clock_rollback_leaves_marker_without_new_invocation():
    _, source, _, journal = _scenario()
    marker = replace(CONTEXT, now=replace(NOW, seconds=12))
    earlier = replace(CONTEXT, now=replace(NOW, seconds=11))
    stages = iter([CONTEXT, marker, earlier])
    assert run_integrated_mock_gateway(REQUEST, journal, lambda: next(stages),
                                       lambda *_: pytest.fail("separate route"), correlation=source) is GatewayStatus.DENIED
    assert journal.read_exact(ACTION).phase is Phase.DISPATCH_RISK and source.endpoint.invocations == 0


def test_dynamic_ask_malformed_marker_response_never_reaches_source():
    _, source, _, journal = _scenario()
    mark = journal.mark_correlated_dispatch_risk

    def incomplete(*args):
        result, row = mark(*args)
        return result, replace(row, marker_scope=None)

    journal.mark_correlated_dispatch_risk = incomplete
    stages = iter([CONTEXT, CONTEXT, replace(CONTEXT, stopped=True)])
    assert run_integrated_mock_gateway(REQUEST, journal, lambda: next(stages),
                                       lambda *_: pytest.fail("separate route"), correlation=source) is GatewayStatus.DENIED
    assert source.endpoint.invocations == 0


def test_dynamic_fake_callback_error_cannot_promote_matching_or_reinvoke():
    class FailingEndpoint(IndependentMockEndpoint):
        def invoke(self, envelope):
            super().invoke(envelope)
            raise ValueError("synthetic transport exception after possible send")

    endpoint = FailingEndpoint(BINDING, "error-fixture", lambda: NOW)
    source = EndpointJournalSource(endpoint)
    journal = FakeReservationStore(EMPTY, authority=FixtureAuthority(scopes=(_scope(10),)), source=source)
    assert _admit(journal, source) is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    assert endpoint.invocations == 1
    assert journal.read_exact(ACTION).phase is Phase.DISPATCH_RISK
    assert _admit(journal, source) is GatewayStatus.EXISTING and endpoint.invocations == 1


@pytest.mark.parametrize("reason", ["no-permit", "wrong-held-proof", "stopped-before-marker"])
def test_dynamic_restore_withholds_before_risk_without_exact_live_permit_or_held_value(reason):
    clock, source, _, journal, admitted = _confirmed()
    if reason == "no-permit":
        changes = {"13": lambda context: replace(context, permit=None)}
    elif reason == "wrong-held-proof":
        changes = {"13": lambda context: replace(context, held_reading=replace(context.held_reading, value=ORIGINAL))}
    else:
        changes = {"14": lambda context: replace(context, stopped=True)}
    stages = _restore_contexts(clock, source, admitted, **changes)
    assert run_integrated_mock_restore(RESTORE, journal, lambda: next(stages), source) is GatewayStatus.DENIED
    assert source.endpoint.invocations == 1 and journal.snapshot.in_flight == {ACTION.owner.resource}


def test_dynamic_restore_lost_prepare_ack_never_start_marker_and_exact_duplicate_does_not_resume():
    clock, source, _, journal, admitted = _confirmed()
    context = next(_restore_contexts(clock, source, admitted))
    assert run_integrated_mock_restore(RESTORE, journal, lambda: context, source,
                                       prepare_fault=Fault.LOSE_ACK) is GatewayStatus.PREPARE_UNKNOWN
    assert run_integrated_mock_restore(RESTORE, journal, lambda: context, source) is GatewayStatus.EXISTING
    saved = journal.read_exact(ACTION)
    assert saved.restore.phase is RestorePhase.PREPARED
    assert source.endpoint.invocations == 1 and journal.snapshot.claims == {ACTION.nonce, RESTORE.nonce}


def test_dynamic_restore_same_value_with_new_owner_revision_after_marker_does_not_handoff():
    clock, source, _, journal, admitted = _confirmed()
    changed = replace(BINDING, fence=replace(BINDING.fence, owner_revision=6))

    def final(context):
        return replace(context, scope=replace(context.scope, binding=changed),
                       backend=replace(BACKEND, binding=changed))

    stages = _restore_contexts(clock, source, admitted, final=final)
    assert run_integrated_mock_restore(RESTORE, journal, lambda: next(stages), source) is (
        GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    )
    assert journal.read_exact(ACTION).restore.phase is RestorePhase.RISK
    assert journal.snapshot.in_flight == {ACTION.owner.resource}
    assert source.endpoint.invocations == 1


def test_stale_matching_outcome_cannot_confirm_against_newer_contradiction():
    clock, source, _, journal = _scenario()
    assert _admit(journal, source) is GatewayStatus.MOCK_ADMISSION_RECORDED
    event = journal.read_exact(ACTION).admission
    old = _reading(clock, source, event, 11, WANTED)
    latest = _reading(clock, source, event, 12, ORIGINAL)
    assert source.select_latest_readback(event) == latest
    assert journal.record_correlated_outcome(ACTION, 3, _scope(12), old)[0] is Result.UNRESOLVED
    assert journal.snapshot.in_flight == {ACTION.owner.resource}
    assert source.endpoint.invocations == 1


def test_stale_matching_restore_outcome_cannot_release_against_newer_contradiction():
    clock, source, _, journal, admitted = _confirmed()
    stages = _restore_contexts(clock, source, admitted)
    assert run_integrated_mock_restore(RESTORE, journal, lambda: next(stages), source) is GatewayStatus.MOCK_ADMISSION_RECORDED
    event = journal.read_exact(ACTION).restore.event
    old = _reading(clock, source, event, 16, ORIGINAL)
    latest = _reading(clock, source, event, 17, WANTED)
    assert source.select_latest_readback(event) == latest
    assert journal.settle_restore(ACTION, 7, _scope(17), old)[0] is Result.RESTORE_UNRESOLVED
    assert journal.snapshot.in_flight == {ACTION.owner.resource}
    assert journal.snapshot.claims == {ACTION.nonce, RESTORE.nonce}
    assert source.endpoint.invocations == 2


def test_stale_held_reading_cannot_reach_restore_final_callback():
    clock, source, _, journal, admitted = _confirmed()
    prepared = _reading(clock, source, admitted, 13, WANTED)
    assert journal.prepare_typed_restore(RESTORE, PERMIT, prepared)[0] is Result.RESTORE_PREPARED
    marked = _reading(clock, source, admitted, 14, WANTED)
    assert journal.mark_restore_risk(ACTION, 5, _scope(14), marked)[0] is Result.RESTORE_RISK
    old = _reading(clock, source, admitted, 15, WANTED)
    latest = _reading(clock, source, admitted, 16, ORIGINAL)
    assert source.select_latest_readback(admitted) == latest
    def callback(*_):
        pytest.fail("stale held observation must not invoke")

    for reading in (old, latest):
        assert journal.with_current_restore_risk(ACTION, 6, _scope(16), reading, callback)[0] is Result.DENIED
    assert journal.read_exact(ACTION).restore.phase is RestorePhase.RISK
    assert journal.snapshot.in_flight == {ACTION.owner.resource}
    assert journal.snapshot.claims == {ACTION.nonce, RESTORE.nonce}
    assert source.endpoint.invocations == 1
