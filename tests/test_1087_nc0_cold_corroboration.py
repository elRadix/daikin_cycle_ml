"""Diagnostic-only mock cold evidence; no gateway, dispatch, or journal write."""

from dataclasses import replace
from pathlib import Path

import pytest
from tests.native_mock_journal import (
    ActClaimKey,
    FakeReservationStore,
    FixtureAuthority,
    Phase,
    Result,
)
from tests.test_1087_native_mock_journal import LIMITS, MARK, stamp
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE, OWNER

from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    JOURNAL_SCHEMA_VERSION,
    JournalMarker,
    JournalSnapshot,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import Role
from tests import test_1087_native_mock_journal as fixture_data
from tests.native_mock_cold_corroboration import (
    ColdCorroboration,
    MockBootContinuity,
    SelectedColdEvidence,
    corroborate_cold_mock,
)
from tests.native_mock_journal_file import (
    PendingActClaim,
    PendingAdmission,
    PendingAskClaim,
    ScopedPendingRow,
    SnapshotFile,
)

BINDING = replace(fixture_data.BINDING, endpoint=replace(fixture_data.BINDING.endpoint, role=Role.LWT_ABSOLUTE))
MARK_SCOPE = replace(fixture_data.MARK_SCOPE, binding=BINDING)
ACQUISITION = replace(fixture_data.ACQUISITION, binding=BINDING)
SETTLE = replace(fixture_data.SETTLE, binding=BINDING)
EVENT = replace(fixture_data.EVENT, binding=BINDING)
READING = replace(fixture_data.READING, binding=BINDING)
AUTHORITY = FixtureAuthority((MARK_SCOPE, ACQUISITION, SETTLE), (EVENT,), (READING,))

LINEAGE = "offline-test-local-history"
PENDING = ScopedPendingRow(
    JournalSnapshot(JOURNAL_SCHEMA_VERSION, LINEAGE, 3, BINDING, ACTION.action_id,
                    JournalMarker(2, MARK_SCOPE.now)),
    Phase.ADMITTED, ACTION.fingerprint, OWNER, ACTION.original, ACTION.wanted, LIMITS,
    ELIGIBLE.expires_at, PendingAdmission(EVENT.admission_id, EVENT.sequence, EVENT.observed), claim=PendingAskClaim("consent-nonce-A"),
)
EVIDENCE = SelectedColdEvidence(SETTLE, OWNER, MockBootContinuity.EXACT_SAME_BOOT, 3, (EVENT,), READING)


def test_diagnostics_need_exact_source_and_are_repeatable_without_a_new_permit() -> None:
    assert corroborate_cold_mock(PENDING, LINEAGE, EVIDENCE) is ColdCorroboration.MOCK_READBACK_CORROBORATED
    assert corroborate_cold_mock(PENDING, LINEAGE, EVIDENCE) is ColdCorroboration.MOCK_READBACK_CORROBORATED
    assert corroborate_cold_mock(PENDING, LINEAGE, replace(EVIDENCE, latest=None)) is (
        ColdCorroboration.MOCK_ADMISSION_CORROBORATED
    )
    assert PENDING.phase is Phase.ADMITTED


@pytest.mark.parametrize(("pending", "lineage", "evidence"), [
    (None, LINEAGE, EVIDENCE),
    (PENDING, LINEAGE, None),
    (replace(PENDING, phase=Phase.DISPATCH_RISK, admission=None), LINEAGE, EVIDENCE),
    (replace(PENDING, phase=Phase.UNRESOLVED), LINEAGE, EVIDENCE),
    (replace(PENDING, phase=Phase.CONFIRMED), LINEAGE, EVIDENCE),
    (replace(PENDING, snapshot=replace(PENDING.snapshot, marker=None)), LINEAGE, EVIDENCE),
    (PENDING, "elsewhere", EVIDENCE),
    (PENDING, LINEAGE, replace(EVIDENCE, continuity=MockBootContinuity.UNPROVEN)),
    (PENDING, LINEAGE, replace(EVIDENCE, minimum_revision=4)),
    (PENDING, LINEAGE, replace(EVIDENCE, minimum_revision=True)),
    (PENDING, LINEAGE, replace(EVIDENCE, admissions=())),
    (PENDING, LINEAGE, replace(EVIDENCE, admissions=(EVENT, EVENT))),
    (PENDING, LINEAGE, replace(EVIDENCE, owner=replace(OWNER, principal_scope="different"))),
    (PENDING, LINEAGE, replace(EVIDENCE, scope=replace(SETTLE, now=replace(SETTLE.now, epoch="new-boot")))),
    (PENDING, LINEAGE, replace(EVIDENCE, scope=replace(SETTLE, now=stamp(50)))),
    (PENDING, LINEAGE, replace(EVIDENCE, scope=replace(SETTLE, limits=replace(LIMITS, maximum=65)))),
    (PENDING, LINEAGE, replace(EVIDENCE, scope=replace(SETTLE, binding=replace(BINDING, source_revision=9)))),
    (PENDING, LINEAGE, replace(EVIDENCE, admissions=(replace(EVENT, marker_revision=3),))),
    (PENDING, LINEAGE, replace(EVIDENCE, admissions=(replace(EVENT, admission_id="other-cause"),))),
    (PENDING, LINEAGE, replace(EVIDENCE, admissions=(replace(EVENT, observed=stamp(9)),))),
    (PENDING, LINEAGE, replace(EVIDENCE, admissions=(replace(EVENT, observed=stamp(ELIGIBLE.expires_at)),))),
    (PENDING, LINEAGE, replace(EVIDENCE, admissions=(replace(EVENT, action=replace(ACTION, fingerprint="elsewhere")),))),
    (PENDING, LINEAGE, replace(EVIDENCE, admissions=(replace(EVENT, action=replace(ACTION, wanted=ACTION.original)),))),
    (replace(PENDING, admission=None), LINEAGE, EVIDENCE),
    (replace(PENDING, admission=PendingAdmission(EVENT.admission_id, EVENT.sequence + 1, EVENT.observed)),
     LINEAGE, EVIDENCE),
    (PENDING, LINEAGE, replace(EVIDENCE, latest=replace(READING, independently_observed=False))),
    (PENDING, LINEAGE, replace(EVIDENCE, latest=replace(READING, admission_id="sibling-event"))),
    (PENDING, LINEAGE, replace(EVIDENCE, latest=replace(READING, sequence=EVENT.sequence))),
    (PENDING, LINEAGE, replace(EVIDENCE, latest=replace(READING, observed=EVENT.observed))),
    (PENDING, LINEAGE, replace(EVIDENCE, latest=replace(READING, observed=stamp(50)))),
    # The latest selected reading has changed without any owner/scope change.
    (PENDING, LINEAGE, replace(EVIDENCE, latest=replace(READING, sequence=READING.sequence + 1, value=ACTION.original))),
])
def test_unknown_evidence_is_never_promoted(
    pending: ScopedPendingRow | None, lineage: str, evidence: SelectedColdEvidence | None,
) -> None:
    assert corroborate_cold_mock(pending, lineage, evidence) is ColdCorroboration.UNKNOWN


def test_v2_cold_admission_can_be_described_without_writing_or_obtaining_a_lease(tmp_path: Path) -> None:
    lease, enrollment = SnapshotFile.enroll_scoped_pristine(tmp_path, BASE)
    with lease:
        fixture = FakeReservationStore(BASE, authority=AUTHORITY, persistence=lease)
        assert fixture.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
        assert fixture.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE)[0] is Result.DISPATCH_RISK
        assert fixture.with_correlated_dispatch_risk(ACTION, 2, ACQUISITION, lambda *_: EVENT)[0] is Result.ADMITTED
        assert SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, OWNER.resource, ACTION.action_id) is None
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in tmp_path.iterdir() if path.is_file()}
    pending = SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, OWNER.resource, ACTION.action_id)
    assert pending is not None
    assert pending.phase is Phase.ADMITTED
    assert corroborate_cold_mock(pending, enrollment.lineage, EVIDENCE) is ColdCorroboration.MOCK_READBACK_CORROBORATED
    assert corroborate_cold_mock(pending, enrollment.lineage, None) is ColdCorroboration.UNKNOWN
    after = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in tmp_path.iterdir() if path.is_file()}
    assert after == before


def test_other_valid_ask_claim_cannot_corroborate_the_persisted_action() -> None:
    other_action = replace(ACTION, nonce="another-valid-ask-claim")
    other_event = replace(EVENT, action=other_action)
    other_reading = replace(READING, action=other_action)
    selection = replace(EVIDENCE, admissions=(other_event,), latest=other_reading)
    assert corroborate_cold_mock(PENDING, LINEAGE, selection) is ColdCorroboration.UNKNOWN



def test_act_uses_the_exact_persisted_key_never_an_ask_claim() -> None:
    key = ActClaimKey(OWNER.resource, ACTION.action_id)
    action = replace(ACTION, nonce=None, act_key=key)
    event = replace(EVENT, action=action)
    reading = replace(READING, action=action)
    selected = replace(EVIDENCE, admissions=(event,), latest=reading)
    pending = replace(PENDING, claim=PendingActClaim(key))
    assert corroborate_cold_mock(pending, LINEAGE, selected) is ColdCorroboration.MOCK_READBACK_CORROBORATED
    assert corroborate_cold_mock(pending, LINEAGE, EVIDENCE) is ColdCorroboration.UNKNOWN
    assert corroborate_cold_mock(PENDING, LINEAGE, selected) is ColdCorroboration.UNKNOWN
    for other in (ActClaimKey(replace(OWNER.resource, component_id="sibling"), ACTION.action_id),
                  ActClaimKey(OWNER.resource, "other-server-action")):
        changed = replace(action, act_key=other)
        alternate = replace(selected, admissions=(replace(event, action=changed),), latest=replace(reading, action=changed))
        assert corroborate_cold_mock(pending, LINEAGE, alternate) is ColdCorroboration.UNKNOWN
