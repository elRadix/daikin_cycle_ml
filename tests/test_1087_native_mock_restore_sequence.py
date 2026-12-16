"""Verify the distinct synthetic restore uses the actual shared sequencer."""


from tests import native_mock_gateway as fixture
from tests.native_mock_journal import RestorePhase, Result
from tests.test_1087_native_mock_gateway_correlated import (
    RESTORE,
    _confirmed,
    _reading,
    _restore_contexts,
    _scope,
)
from tests.test_1087_native_mock_gateway_integration import ACTION, ORIGINAL


def test_restore_delegates_to_shared_sequencer_and_awaits_its_own_readback(monkeypatch):
    clock, source, _, journal, original_admission = _confirmed()
    contexts = iter(_restore_contexts(clock, source, original_admission))
    called = []
    actual = fixture.run_mock_gateway

    def trace(request, ports):
        called.append(request)
        return actual(request, ports)

    monkeypatch.setattr(fixture, "run_mock_gateway", trace)
    assert fixture.run_integrated_mock_restore(RESTORE, journal, lambda: next(contexts), source) is (
        fixture.GatewayStatus.MOCK_ADMISSION_RECORDED
    )
    assert called == [RESTORE]
    assert source.endpoint.invocations == 2  # one original, one separately permitted restore
    row = journal.read_exact(ACTION)
    assert row is not None and row.restore is not None and row.restore.event is not None
    assert row.restore.phase is RestorePhase.ADMITTED
    assert journal.snapshot.in_flight == {ACTION.owner.resource}
    selected = _reading(clock, source, row.restore.event, 16, ORIGINAL)
    assert journal.settle_restore(ACTION, 7, _scope(17), selected)[0] is Result.RELEASED
    assert not journal.snapshot.in_flight and source.endpoint.invocations == 2


def test_final_restore_selector_exception_is_unknown_without_retry_or_release():
    clock, source, _, journal, original_admission = _confirmed()
    stages = _restore_contexts(clock, source, original_admission)
    start = next(stages)
    calls = 0

    def select():
        nonlocal calls
        calls += 1
        if calls == 1:
            return start
        if calls == 2:
            return next(stages)
        raise ValueError("synthetic post-marker failure")

    assert fixture.run_integrated_mock_restore(RESTORE, journal, select, source) is (
        fixture.GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    )
    saved = journal.read_exact(ACTION)
    assert saved is not None and saved.restore is not None and saved.restore.phase is RestorePhase.RISK
    assert source.endpoint.invocations == 1
    assert journal.snapshot.in_flight == {ACTION.owner.resource}

    called = []

    def forbidden(*args):
        called.append(args)

    # Check the capability under the authoritative journal guard, not just
    # the public duplicate return: an armed marker would run forbidden.
    exact_current = next(stages)
    result, _ = journal.with_current_restore_risk(
        ACTION, journal.snapshot.revision, exact_current.scope, exact_current.held_reading, forbidden,
    )
    assert result is Result.DENIED and called == []
    assert fixture.run_integrated_mock_restore(RESTORE, journal, lambda: start, source) is (
        fixture.GatewayStatus.EXISTING
    )
    assert source.endpoint.invocations == 1




def test_wrong_marker_revision_cannot_retire_the_only_current_restore_permit():
    clock, source, _, journal, original_admission = _confirmed()
    contexts = _restore_contexts(clock, source, original_admission)
    start = next(contexts)
    assert journal.prepare_typed_restore(RESTORE, start.permit, start.held_reading)[0] is Result.RESTORE_PREPARED
    mark = next(contexts)
    status, marked = journal.mark_restore_risk(ACTION, 5, mark.scope, mark.held_reading)
    assert status is Result.RESTORE_RISK and marked is not None
    journal.retire_restore_handoff(ACTION, 7, marked)
    journal.retire_restore_handoff(ACTION, 6.0, marked)
    calls = []

    def sentinel(*args):
        calls.append(args)

    current = next(contexts)
    assert journal.with_current_restore_risk(ACTION, 6, current.scope, current.held_reading, sentinel)[0] is (
        Result.UNKNOWN
    )
    assert len(calls) == 1
