"""Ask confirmation must use source latest, not the caller's older sequence."""

import asyncio
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

import pytest
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_gateway import GatewayStatus, MockEnvelope
from tests.native_mock_gateway_async import run_detached_mock_act
from tests.test_1087_native_mock_gateway_act import (
    ACT,
    ACT_BINDING,
    ACT_CONTEXT,
    ACT_EMPTY,
    ACT_LIMITS,
    ACT_REQUEST,
)
from tests.test_1087_native_mock_journal import MARK
from tests.test_1087_nc0_detached_confirm import ENVELOPE, _reading, opened
from tests.test_nc0_fake_reservation import ACTION

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    Readback,
    ReadbackOrigin,
)
from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import ConfiguredMode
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
    TransportFact,
    compare_lifecycle_evidence,
)
from homeassistant.core import HomeAssistant
from tests.native_mock_cold_corroboration import (
    ColdCorroboration,
    MockBootContinuity,
    SelectedColdEvidence,
    corroborate_cold_mock,
)
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_journal import Fault, PersistStatus, Phase, Result, SelectedMockScope
from tests.native_mock_journal_file import SnapshotFile, _unpack_record
from tests.native_mock_prepared_async import DetachedPrepared

_T = TypeVar("_T")


@pytest.mark.parametrize("cut", ["before-cas", "after-bytes-before-ack"])  # type: ignore[untyped-decorator]
async def test_live_ask_cannot_confirm_earlier_match_over_source_latest_contradiction(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    submissions = 0

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        attempt = submissions

        def run() -> _T:
            result = work()
            if cut == "after-bytes-before-ack" and attempt == 5:
                loop.call_soon_threadsafe(entered.set)
                assert release.wait(5)
            return result

        return await hass.async_add_executor_job(run)

    async with opened(hass, tmp_path, executor) as (fixture, live, endpoint, source, admitted):
        matching = _reading(live, endpoint, source, admitted)
        event = endpoint.select_admission(ENVELOPE)
        admission = admitted.admission
        assert event is not None and admission is not None
        # The gate's already-selected scope and clock do not change during CAS.
        live.at(MARK.expires_at + 1)

        def publish_contradiction() -> None:
            newer = endpoint.observe(event, ACTION.original)
            assert newer is not None and newer.sequence > matching.sequence and newer.observed.seconds > matching.observed.seconds
            # The exact old sample remains independently issued, just superseded.
            assert source.select_readback(admission, matching.sequence) == matching
            latest = source.select_latest_readback(admission)
            assert latest is not None and latest.sequence == newer.sequence and latest.value == newer.value
            assert newer.value != matching.value and endpoint.invocations == 1

        if cut == "before-cas":
            publish_contradiction()
            outcome = await fixture.confirm_detached(admitted, matching)
            assert outcome == (Result.UNKNOWN, None)
            assert submissions == 4 and fixture.snapshot() is not None
        else:
            task = asyncio.create_task(fixture.confirm_detached(admitted, matching))
            try:
                await asyncio.wait_for(entered.wait(), 5)
                publish_contradiction()
            finally:
                release.set()
            assert await task == (Result.UNKNOWN, None)
            assert submissions == 5 and fixture.snapshot() is None
            assert await fixture.confirm_detached(admitted, matching) == (Result.UNKNOWN, None)
        assert endpoint.invocations == 1

    cold = None
    lease, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        # A late contradiction cannot un-write bytes. The old generation got
        # no live result/restore authority, and the original hold remains.
        assert recovered.rows[0].phase is (Phase.ADMITTED if cut == "before-cas" else Phase.CONFIRMED)
        assert recovered.claims == {ACTION.nonce} and recovered.in_flight == {ACTION.owner.resource}
        cold = DetachedPrepared(lease, recovered, hass.async_add_executor_job, live.select_gate, live.select_scope, source=source)
        assert await cold.confirm_detached(recovered.rows[0], matching) == (Result.UNKNOWN, None)
        assert endpoint.invocations == 1
    finally:
        if cold is not None:
            await cold.close()
        else:
            await hass.async_add_executor_job(lease.close)

async def test_cold_after_lost_admission_ack_uses_actual_latest_and_trusted_continuity(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    independent_committed: list[JournalSnapshot] = []

    class LostAdmissionAck(SnapshotFile):
        def _replace(self, blob: bytes, fault: Fault) -> PersistStatus:
            lineage, snapshot = _unpack_record(blob)
            if snapshot.rows and snapshot.rows[0].phase is Phase.ADMITTED:
                assert fault is Fault.NONE
                result = super()._replace(blob, Fault.LOSE_ACK)
                assert result is PersistStatus.COMMITTED_ACK_LOST
                row, = snapshot.rows
                assert lineage is not None and row.marker_revision is not None and row.marker_scope is not None
                # A fixture byte-layer witness, not a restored positive ACK.
                independent_committed.append(JournalSnapshot(
                    JOURNAL_SCHEMA_VERSION, lineage, snapshot.revision, row.marker_scope.binding,
                    row.action.action_id, JournalMarker(row.marker_revision, row.marker_scope.now),
                ))
                return result
            return super()._replace(blob, fault)

    lease, enrollment = await hass.async_add_executor_job(LostAdmissionAck.enroll_scoped_pristine, tmp_path, ACT_EMPTY)
    clock = ACT_CONTEXT.now
    endpoint = IndependentMockEndpoint(ACT_BINDING, "live-then-cold-latest", lambda: clock, lose_transport_ack=True)
    source = EndpointJournalSource(endpoint)

    def select_act() -> DetachedActSelection:
        view = driver.snapshot()
        assert view is not None
        return DetachedActSelection(ACT_REQUEST, ACT_CONTEXT, view.revision)

    driver = DetachedPrepared(lease, ACT_EMPTY, hass.async_add_executor_job, lambda: pytest.fail("no Ask gate for Act"),
                              select_act=select_act, source=source)
    try:
        assert await run_detached_mock_act(
            ACT_REQUEST, driver, lambda: ACT_CONTEXT, source,
        ) is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
        assert endpoint.invocations == 1 and driver.snapshot() is None
        # The source knows the actual marker from this attempt before reopening;
        # the recovered file doesn't supply its own minimum accepted revision.
        issued = endpoint.select_admission(MockEnvelope(ACT, ACT_BINDING, 2))
        live_event = source.select_admission(ACT, ACT_BINDING, 2)
        assert issued is not None and live_event is not None
        declared_snapshot, = independent_committed
        assert declared_snapshot.revision == live_event.marker_revision + 1
        assert SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ACT.owner.resource, ACT.action_id) is None
    finally:
        await driver.close()

    before = lease.path.read_bytes()
    pending = SnapshotFile.inspect_scoped_pending(tmp_path, enrollment, ACT.owner.resource, ACT.action_id)
    assert pending is not None and pending.phase is Phase.ADMITTED and pending.snapshot.marker is not None
    marker_revision = pending.snapshot.marker.revision
    admitted = endpoint.select_admission(MockEnvelope(ACT, ACT_BINDING, marker_revision))
    event = source.select_admission(ACT, ACT_BINDING, marker_revision)
    assert admitted == issued and event == live_event and event is not None
    minimum_revision = declared_snapshot.revision
    clock = replace(clock, seconds=clock.seconds + 1)
    observation = endpoint.observe(issued, ACT.wanted)
    assert observation is not None

    def independently_selected(continuity: MockBootContinuity) -> SelectedColdEvidence:
        return SelectedColdEvidence(
            SelectedMockScope(ACT_BINDING, ACT_LIMITS, clock), ACT.owner,
            continuity, minimum_revision, (live_event,), source.select_latest_readback(live_event),
        )

    def selected_reference(
        evidence: SelectedColdEvidence, configured_mode: ConfiguredMode,
    ) -> LifecycleEvidenceV1 | None:
        if (
            configured_mode is not ConfiguredMode.ACT
            or corroborate_cold_mock(pending, enrollment.lineage, evidence)
            is not ColdCorroboration.MOCK_READBACK_CORROBORATED
        ):
            return None
        stored, latest = pending.admission, evidence.latest
        assert stored is not None and latest is not None
        return LifecycleEvidenceV1(
            1, pending.snapshot, CommandRef(pending.action_fingerprint, pending.original, pending.wanted, pending.limits),
            AdmissionRef(stored.admission_id, marker_revision, stored.sequence, stored.observed),
            CausalReadbackRef(latest.admission_id, latest.admitted_sequence, Readback(
                latest.binding, latest.action.action_id, latest.observed, latest.value,
                ReadbackOrigin.MOCK_INDEPENDENT, latest.sequence,
            )),
            TransportFact.UNKNOWN, evidence.scope.now, 30, 0,
        )

    # The same independently owned clock/source object remains alive in this
    # test process after the journal physically closes, not across a reboot.
    unavailable = independently_selected(MockBootContinuity.UNPROVEN)
    assert corroborate_cold_mock(pending, enrollment.lineage, unavailable) is ColdCorroboration.UNKNOWN
    current_mode = ACT_CONTEXT.facts.configured_mode
    assert selected_reference(unavailable, current_mode) is None
    same_boot = MockBootContinuity.EXACT_SAME_BOOT
    trusted = independently_selected(same_boot)
    assert corroborate_cold_mock(pending, enrollment.lineage, trusted) is ColdCorroboration.MOCK_READBACK_CORROBORATED
    # Declare the observation captured by this fixture independently of the
    # cold source's latest selection, not by echoing the selected reference.
    declared_command = CommandRef(ACT.fingerprint, ACT.original, ACT.wanted, ACT_LIMITS)
    declared = LifecycleEvidenceV1(
        1, declared_snapshot, declared_command,
        AdmissionRef(issued.admission_id, issued.marker_revision, issued.sequence, issued.observed),
        CausalReadbackRef(issued.admission_id, issued.sequence, Readback(
            issued.binding, issued.action.action_id, observation.observed, observation.value,
            observation.origin, observation.sequence,
        )),
        TransportFact.UNKNOWN, clock, 30, 0,
    )
    selected = selected_reference(trusted, current_mode)
    assert selected is not None and selected is not declared
    assert compare_lifecycle_evidence(selected, declared, clock) is LifecycleEvidenceStatus.EXACT_CORROBORATED
    changed = replace(declared, command=replace(declared_command, fingerprint="opaque-substitute"))
    assert compare_lifecycle_evidence(selected, changed, clock) is LifecycleEvidenceStatus.DIFFERENT
    assert selected_reference(trusted, ConfiguredMode.OFF) is None
    assert selected_reference(replace(trusted, minimum_revision=minimum_revision + 1), current_mode) is None
    clock = replace(clock, seconds=clock.seconds + 1)
    assert endpoint.observe(admitted, ACT.original) is not None
    contradicts = independently_selected(same_boot)
    assert corroborate_cold_mock(pending, enrollment.lineage, contradicts) is ColdCorroboration.UNKNOWN
    assert selected_reference(contradicts, current_mode) is None
    assert compare_lifecycle_evidence(None, declared, clock) is LifecycleEvidenceStatus.INCOMPLETE
    assert endpoint.invocations == 1 and lease.path.read_bytes() == before
