"""One typed Apply Once PREPARED reservation in the existing offline fixture ledger."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_contracts import Role
from tests.native_mock_apply_once_policy import ApplyOnceKey, ApplyOnceRequest
from tests.native_mock_journal import (
    ApplyOnceEligibility,
    ApplyOnceSelection,
    FakeReservationStore,
    Fault,
    FixtureAuthority,
    Phase,
    Result,
    Snapshot,
)
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile, _pack, _unpack_record
from tests.test_1087_native_mock_gateway_integration import ACTION as ASK_ACTION
from tests.test_1087_native_mock_gateway_integration import BINDING as ASK_BINDING
from tests.test_1087_native_mock_gateway_integration import LIMITS, NOW, PROPOSAL
from tests.test_1087_native_mock_journal import MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE

KEY = ApplyOnceKey("fixture-issuer", "server-once-1")
ONCE = replace(ASK_ACTION, action_id="apply-once-action", nonce=None, apply_once_key=KEY)
SELECTION = ApplyOnceSelection(
    ONCE, ASK_BINDING, LIMITS, "manual-apply-once", ONCE.owner.principal_scope, 4,
    NOW, expires_at=14, grant_expires_at=17, proposal_expires_at=16,
    request=ApplyOnceRequest(replace(PROPOSAL, ttl_s=7), "manual-action"),
)
GATE = ApplyOnceEligibility(SELECTION, 0, NOW)
OTHER_RESOURCE = replace(ONCE.owner.resource, installation_id="another-installation")
OTHER = replace(ONCE, action_id="other-action", owner=replace(ONCE.owner, resource=OTHER_RESOURCE))
OTHER_BINDING = replace(ASK_BINDING, resource=OTHER_RESOURCE)
OTHER_INTENT = replace(
    SELECTION.request.intent,
    capability=replace(PROPOSAL.capability, capability=replace(PROPOSAL.capability.capability, binding=OTHER_BINDING)),
    prior=replace(PROPOSAL.prior, header=replace(PROPOSAL.prior.header, binding=OTHER_BINDING)),
)
OTHER_SELECTION = replace(
    SELECTION, action=OTHER, binding=OTHER_BINDING, request=replace(SELECTION.request, intent=OTHER_INTENT),
)
STATE = Snapshot(current_owners=(ONCE.owner, OTHER.owner), capacity=2)
AUTHORITY = FixtureAuthority(apply_once_selections=(SELECTION, OTHER_SELECTION))


def test_old_fixture_canonical_bytes_unchanged_in_both_versions() -> None:
    journal = FakeReservationStore(BASE)
    assert journal.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
    expected = (
        (None, "c617cb8547dac3dd075b07df97677d975521e2cca926171ec99c6aaee60357dd"),
        ("0123456789abcdef0123456789abcdef", "6dec08a8f3325b62552dd2c7de27e3a469a536252fbc8556e631920d35c4590a"),
    )
    for lineage, digest in expected:
        raw = _pack(journal.snapshot, lineage=lineage)
        assert sha256(raw).hexdigest() == digest  # Exact populated V1/V2 bytes from pre-V3 codec.
        assert _unpack_record(raw) == (lineage, journal.snapshot)


@pytest.mark.parametrize("cut", ["exact", "before-commit", "lost-ack"])
def test_scoped_v3_reserves_one_nominal_claim_without_creating_a_marker(tmp_path: Path, cut: str) -> None:
    lease, enrollment = SnapshotFile.enroll_apply_once_pristine(tmp_path, STATE)
    with lease:
        fixture = FakeReservationStore(STATE, authority=AUTHORITY, persistence=lease)
        before = lease.path.read_bytes()
        fault = {"exact": Fault.NONE, "before-commit": Fault.BEFORE_COMMIT, "lost-ack": Fault.LOSE_ACK}[cut]
        result, row = fixture.reserve_apply_once(ONCE, GATE, fault)
        if cut == "before-commit":
            assert (result, row) == (Result.BEFORE_COMMIT_FAILURE, None)
            assert lease.path.read_bytes() == before and fixture.snapshot == STATE
        else:
            assert result is (Result.PREPARED if cut == "exact" else Result.UNKNOWN)
            persisted, = fixture.snapshot.rows
            assert persisted.phase is Phase.PREPARED and persisted.marker_revision is None
            assert persisted.apply_once_selection == SELECTION and persisted.expires_at == SELECTION.expires_at
            assert fixture.snapshot.apply_once_claims == {KEY} and fixture.snapshot.in_flight == {ONCE.owner.resource}
            assert not fixture.snapshot.claims and not fixture.snapshot.act_claims
            assert fixture.reserve_apply_once(ONCE, replace(GATE, expected_revision=1)) == (Result.EXISTING, persisted)
            other = replace(GATE, selection=OTHER_SELECTION, expected_revision=1)
            assert fixture.reserve_apply_once(OTHER, other) == (Result.CLAIMED, None)
            old_gate = replace(ELIGIBLE, selected_action=ONCE, current_owner=ONCE.owner, expected_revision=1)
            assert fixture.reserve(ONCE, old_gate) == (Result.DENIED, None)
            assert fixture.mark_dispatch_risk(ONCE, old_gate) == (Result.DENIED, None)
            assert fixture.snapshot.revision == 1
        raw = lease.path.read_bytes()
    assert _unpack_record(raw) == (enrollment.lineage, fixture.snapshot) and b'"version":3' in raw
    assert SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ONCE.owner.resource, ONCE.action_id) is None
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)
    assert lease.path.read_bytes() == raw


@pytest.mark.parametrize("cut", ["expired", "not-yet-valid", "wrong-epoch", "paused", "wrong-revision", "not-selected",
                                 "wider-than-grant", "wider-than-proposal", "wrong-role"])
def test_apply_once_rejects_noncurrent_or_unselected_exact_authority_without_claim(cut: str) -> None:
    gate, authority = GATE, AUTHORITY
    if cut == "expired":
        gate = replace(gate, now=replace(NOW, seconds=SELECTION.expires_at))
    elif cut == "not-yet-valid":
        gate = replace(gate, now=replace(NOW, seconds=NOW.seconds - 1))
    elif cut == "wrong-epoch":
        gate = replace(gate, now=replace(NOW, epoch="other"))
    elif cut == "paused":
        gate = replace(gate, paused=True)
    elif cut == "wrong-revision":
        gate = replace(gate, expected_revision=1)
    elif cut == "not-selected":
        authority = FixtureAuthority()
    elif cut == "wrong-role":
        wrong = replace(ASK_BINDING, endpoint=replace(ASK_BINDING.endpoint, role=Role.LWT_ABSOLUTE))
        selected = replace(SELECTION, binding=wrong)
        gate, authority = replace(gate, selection=selected), FixtureAuthority(apply_once_selections=(selected,))
    else:
        bound = "grant_expires_at" if cut == "wider-than-grant" else "proposal_expires_at"
        selected = replace(SELECTION, **{bound: SELECTION.expires_at - 1})
        gate, authority = replace(gate, selection=selected), FixtureAuthority(apply_once_selections=(selected,))
    fixture = FakeReservationStore(STATE, authority=authority)
    assert fixture.reserve_apply_once(ONCE, gate) == (Result.DENIED, None)
    assert fixture.snapshot == STATE


@pytest.mark.parametrize("version", [1, 2])
def test_old_codec_cannot_commit_apply_once_state(tmp_path: Path, version: int) -> None:
    if version == 1:
        lease = SnapshotFile.create_pristine(tmp_path, STATE)
    else:
        lease, _ = SnapshotFile.enroll_scoped_pristine(tmp_path, STATE)
    with lease:
        before = lease.path.read_bytes()
        fixture = FakeReservationStore(STATE, authority=AUTHORITY, persistence=lease)
        assert fixture.reserve_apply_once(ONCE, GATE) == (Result.BEFORE_COMMIT_FAILURE, None)
        assert fixture.snapshot == STATE and lease.path.read_bytes() == before


def test_v2_scope_cannot_observe_a_v3_body_under_the_same_enrollment(tmp_path: Path) -> None:
    lease, enrollment = SnapshotFile.enroll_scoped_pristine(tmp_path, BASE)
    with lease:
        fixture = FakeReservationStore(BASE, authority=FixtureAuthority(scopes=(MARK_SCOPE,)), persistence=lease)
        assert fixture.reserve(ACTION, ELIGIBLE)[0] is Result.PREPARED
        assert fixture.mark_correlated_dispatch_risk(ACTION, MARK, MARK_SCOPE)[0] is Result.DISPATCH_RISK
        saved = fixture.snapshot
    assert SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ACTION.owner.resource, ACTION.action_id) is not None
    v3_body = _pack(saved, lineage=enrollment.lineage, apply_once=True)
    assert _unpack_record(v3_body) == (enrollment.lineage, saved)
    lease.path.write_bytes(v3_body)  # Simulated mismatched-format bytes, not a second store.
    assert SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ACTION.owner.resource, ACTION.action_id) is None
    assert lease.path.read_bytes() == v3_body
