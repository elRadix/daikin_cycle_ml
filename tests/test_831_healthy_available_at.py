"""No lookahead from retrospective health verification (#831)."""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.healthy_reference_diagnostics import status
from custom_components.daikin_cycle_ml.ml.healthy_reference import HealthyReference
from tests.test_831_healthy_reference import EPOCH, MODE, _sample, _train
from tests.test_831_healthy_reference_diagnostics import NOW, SNAP


def test_retroactively_verified_samples_cannot_backdate_a_shadow_score_after_restart() -> None:
    original = _train(seal=False)
    verified_at = _sample(18).ts
    assert original.seal(evidence_available_at=verified_at)
    state = json.loads(json.dumps(original.to_state()))
    restored = HealthyReference.from_state(state, mode=MODE, epoch=EPOCH)
    assert restored is not None
    for model in (original, restored):
        for slot in (12, 17, 18):
            o = _sample(slot, 3.0)
            assert model.assess(o, as_of=o.ts).reason == "reference_not_yet_available"
        # Fifty seconds later the old measurement is still fresh, but the
        # timestamp of the target predates evidence availability.
        past = replace(_sample(18, 3.0), ts=verified_at - 30)
        assert model.assess(past, as_of=verified_at + 20).reason == "reference_not_yet_available"
        assert model.to_state() == state
        o = _sample(19, 3.0)
        first = model.assess(o, as_of=o.ts)
        assert first.reason == "scored" and first.expected_cop == 5.0
        assert not first.drift_suspected


def test_freeze_time_requires_prior_evidence_and_cannot_be_changed_in_place() -> None:
    empty = HealthyReference(MODE, EPOCH)
    assert not empty.seal(evidence_available_at=_sample(12).ts)
    model = _train(seal=False)
    through = _sample(11).ts
    pending = model.to_state()
    for impossible in (through - 1, float("nan"), float("inf"), True):
        assert not model.seal(evidence_available_at=impossible)
        assert pending == model.to_state()
    assert model.seal(evidence_available_at=through + 1)
    assert model.seal(evidence_available_at=through + 1)
    assert not model.seal(evidence_available_at=through)
    assert not model.seal(evidence_available_at=float("nan"))
    assert not model.seal(evidence_available_at=through + 2)
    model.reset(epoch="new-epoch")
    assert model.to_state()["seal"] is None and not model.sealed


def test_corrupt_or_pre_cutoff_legacy_state_does_not_restore_as_prior_reference() -> None:
    model = _train(seal=False)
    trained = _sample(11).ts
    available = _sample(13).ts
    assert model.seal(evidence_available_at=available)
    ready = model.to_state()
    for bad in (None, {}, [trained], [trained + 1, available], [trained, float("inf")],
                [trained, trained - 1], [_sample(10).ts, available], [True, available]):
        assert HealthyReference.from_state({**ready, "seal": bad}, mode=MODE, epoch=EPOCH) is None
    del ready["seal"]
    assert HealthyReference.from_state({**ready, "version": 1}, mode=MODE, epoch=EPOCH) is None
    assert HealthyReference.from_state(ready, mode=MODE, epoch=EPOCH) is None
    pending = _train(2, seal=False).to_state()
    assert HealthyReference.from_state({**pending, "seal": [trained, available]}, mode=MODE, epoch=EPOCH) is None
    o = _sample(14, 3.0)
    model.assess(o, as_of=o.ts)
    drift = model.to_state()
    drift["accum"][0][1] = available
    assert HealthyReference.from_state(drift, mode=MODE, epoch=EPOCH) is None


@pytest.mark.parametrize("cop_source", [
    "cop_sensor", "computed_power_meter", "computed_espaltherma_v2_stats",
    "computed_inverter_estimated_v1", "espaltherma_heat_output", "none",
])
def test_reported_provenance_alone_never_confirms_commissioning(cop_source: str) -> None:
    # Latest snapshot read-only preflight is the only supported runtime view.
    # Healthy metrics and no active diagnostics would not certify the window.
    diagnosis = status(replace(SNAP, cop_source=cop_source, electrical_power_source="power_meter"), now=NOW)
    assert diagnosis["status"] == "withheld"
    assert diagnosis["commissioning"] == "no_independently_verified_healthy_window"
    model = HealthyReference(MODE, EPOCH)
    for i in range(24):
        o = _sample(i)
        assert model.commission(o, as_of=o.ts).reason == "health_not_confirmed"
    assert not model.seal(evidence_available_at=_sample(25).ts)
    assert model.to_state()["training"] == []
