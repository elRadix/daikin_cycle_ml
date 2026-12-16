from dataclasses import replace
from typing import Any

import pytest
from tests.test_native_control_contracts import LIMITS
from tests.test_native_control_journal_contract import _AFTER

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    Readback,
    ReadbackOrigin,
)
from custom_components.daikin_cycle_ml.engine.native_control_lifecycle_contract import (
    AdmissionRef,
    CausalReadbackRef,
    CommandRef,
    LifecycleEvidenceV1,
    TransportFact,
    compare_lifecycle_evidence,
)
from custom_components.daikin_cycle_ml.engine.native_control_lifecycle_contract import (
    LifecycleEvidenceStatus as Status,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    MonotonicStamp,
    Quantity,
    Unit,
)

_MARKED = replace(_AFTER, revision=6)
_COMMAND = CommandRef('opaque-action-fingerprint', Quantity(0, Unit.CELSIUS), Quantity(35, Unit.CELSIUS), LIMITS)
_ADMISSION = AdmissionRef('independent-event', 5, 13, MonotonicStamp('process', 11))
_READING = Readback(_MARKED.binding, _MARKED.action_id, MonotonicStamp('process', 12), _COMMAND.wanted,
                    ReadbackOrigin.MOCK_INDEPENDENT, 14)
_READ = CausalReadbackRef(_ADMISSION.admission_id, _ADMISSION.sequence, _READING)
_NOW = MonotonicStamp('process', 14)
_COMPLETE = LifecycleEvidenceV1(1, _MARKED, _COMMAND, _ADMISSION, _READ, TransportFact.UNKNOWN,
                               MonotonicStamp('process', 13), 5, 0)


@pytest.mark.parametrize('transport', tuple(TransportFact))
def test_transport_is_not_confirmation(transport: TransportFact) -> None:
    record = replace(_COMPLETE, transport=transport)
    without_observation = replace(record, readback=None)
    assert compare_lifecycle_evidence(record, record, _NOW) is Status.EXACT_CORROBORATED
    assert compare_lifecycle_evidence(without_observation, without_observation, _NOW) is Status.EXACT_RECORDED
    ack_only = replace(without_observation, admission=None)
    assert compare_lifecycle_evidence(ack_only, ack_only, _NOW) is Status.INCOMPLETE


@pytest.mark.parametrize('candidate', [
    replace(_COMPLETE, schema_version=True), replace(_COMPLETE, schema_version=2),
    replace(_COMPLETE, audit_utc_s=True), replace(_COMPLETE, max_age_s=float('inf')),
    replace(_COMPLETE, journal=replace(_MARKED, lineage="")),
    replace(_COMPLETE, command=None),
    replace(_COMPLETE, admission=None),
    replace(_COMPLETE, observed_at=MonotonicStamp('old-process', 13)),
    replace(_COMPLETE, command=replace(_COMMAND, limits=replace(LIMITS, unit=Unit.WATT))),
    replace(_COMPLETE, journal=replace(_MARKED, revision=5)),
    replace(_COMPLETE, admission=replace(_ADMISSION, marker_revision=4)),
    replace(_COMPLETE, admission=replace(_ADMISSION, observed_at=MonotonicStamp('process', 9))),
    replace(_COMPLETE, readback=replace(_READ, admission_id='other-cause')),
    replace(_COMPLETE, readback=replace(_READ, admitted_sequence=12)),
    replace(_COMPLETE, readback=replace(_READ, reading=replace(_READING, origin=ReadbackOrigin.ACK))),
    replace(_COMPLETE, readback=replace(_READ, reading=replace(_READING, sequence=13))),
    replace(_COMPLETE, readback=replace(_READ, reading=replace(_READING, observed=_ADMISSION.observed_at))),
    replace(_COMPLETE, readback=replace(_READ, reading=replace(_READING, action_id='sibling'))),
    replace(_COMPLETE, readback=replace(_READ, reading=replace(_READING, value=_COMMAND.original))),
])
def test_malformed_wrong_role_or_cause_does_not_corroborate(candidate: Any) -> None:
    assert compare_lifecycle_evidence(_COMPLETE, candidate, _NOW) is Status.INVALID


def test_exact_comparison_not_new_authority() -> None:
    assert compare_lifecycle_evidence(None, _COMPLETE, _NOW) is Status.INCOMPLETE
    assert compare_lifecycle_evidence(_COMPLETE, _COMPLETE, MonotonicStamp('process', 20)) is Status.INVALID
    assert compare_lifecycle_evidence(_COMPLETE, replace(_COMPLETE, audit_utc_s=1), _NOW) is Status.DIFFERENT
    assert compare_lifecycle_evidence(_COMPLETE, replace(_COMPLETE, command=replace(_COMMAND, fingerprint='different')), _NOW) is Status.DIFFERENT
    assert compare_lifecycle_evidence(_COMPLETE, _COMPLETE, _NOW) is Status.EXACT_CORROBORATED
