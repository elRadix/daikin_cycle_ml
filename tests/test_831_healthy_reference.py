"""Frozen healthy-reference shadow experiment (#831); no runtime or live input."""
from __future__ import annotations

import copy
import json
from dataclasses import replace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.ml.healthy_reference import (
    MAX_CONTEXTS,
    MAX_POINTS,
    MAX_REFERENCE_AGE_S,
    SLOT_S,
    HealthyReference,
    Observation,
)

ORIGIN = 1_767_225_600
EPOCH = "synthetic-commissioning-1"
MODE = "heating"


def _sample(index: int, cop: float = 5.0, **changes: Any) -> Observation:
    o = Observation(ORIGIN + index * SLOT_S, MODE, 2.0, 34.0, 0.5, cop, 0.95, 10.0)
    return replace(o, **changes)


def _train(count: int = 12, spread: float = 0.05, *, seal: bool = True) -> HealthyReference:
    model = HealthyReference(MODE, EPOCH)
    for i in range(count):
        o = _sample(i, 5 + spread * (-1 if i % 2 else 1))
        assert model.commission(o, as_of=o.ts, known_healthy=True).reason == "commissioned"
    if seal:
        assert model.seal(evidence_available_at=_sample(count - 1).ts)
    return model


def test_only_explicit_prior_evidence_can_build_reference() -> None:
    model = HealthyReference(MODE, EPOCH)
    o = _sample(0)
    assert model.assess(o, as_of=o.ts).reason == "not_sealed"
    assert model.commission(o, as_of=o.ts).reason == "health_not_confirmed"
    assert model.commission(o, as_of=o.ts, known_healthy=True).reference_count == 1
    assert model.commission(o, as_of=o.ts, known_healthy=True).reason == "out_of_order"
    same_slot = replace(o, ts=o.ts + 30)
    assert model.commission(same_slot, as_of=same_slot.ts, known_healthy=True).reason == "capacity"
    assert not model.seal(evidence_available_at=same_slot.ts)
    for i in range(1, 12):
        o = _sample(i)
        assert model.commission(o, as_of=o.ts, known_healthy=True).reason == "commissioned"
    assert model.seal(evidence_available_at=o.ts) and model.seal(evidence_available_at=o.ts)
    assert model.commission(_sample(12), as_of=_sample(12).ts, known_healthy=True).reason == "already_sealed"
    assert model.assess(o, as_of=o.ts).reason == "out_of_order"
    d = _sample(12, 4.5)
    score = model.assess(d, as_of=d.ts)
    assert (score.expected_cop, score.residual, score.reference_count) == (5.0, -0.5, 12)


@pytest.mark.parametrize(("changes", "as_of_delta", "reason"), [
    ({"mode": "dhw"}, 0, "wrong_mode"),
    ({"coverage": 0.79}, 0, "coverage"),
    ({"coverage": True}, 0, "coverage"),
    ({"coverage": float("nan")}, 0, "coverage"),
    ({"source_age_s": 599.0}, 2, "stale_or_future"),
    ({"source_age_s": -1}, 0, "stale_or_future"),
    ({}, -1, "stale_or_future"),
    ({}, float("nan"), "stale_or_future"),
    ({"ts": -1}, 0, "stale_or_future"),
    ({"cofire": True}, 0, "assisted_or_defrost"),
    ({"defrost": True}, 0, "assisted_or_defrost"),
    ({"cofire": None}, 0, "assisted_or_defrost"),
    ({"confirmed_fault": True}, 0, "confirmed_fault"),
    ({"cop": 0}, 0, "invalid_context"),
    ({"cop": 10**500}, 0, "invalid_context"),
    ({"load_fraction": 0.04}, 0, "invalid_context"),
    ({"outdoor_c": -38}, 0, "invalid_context"),
    ({"lwt_c": float("inf")}, 0, "invalid_context"),
])
def test_bad_inputs_neither_train_nor_change_drift(changes: dict, as_of_delta: float, reason: str) -> None:
    unsealed, sealed = HealthyReference(MODE, EPOCH), _train()
    o = _sample(20, **changes)
    for model, pending in [(unsealed, True), (sealed, False)]:
        before = model.to_state()
        score = model.commission(o, as_of=o.ts + as_of_delta, known_healthy=True) if pending else model.assess(
            o, as_of=o.ts + as_of_delta)
        assert score.reason == reason and not score.drift_suspected
        assert model.to_state() == before


def test_confidence_is_not_the_sample_count_or_weather_extrapolation() -> None:
    stable, noisy = _train(spread=0.1), _train(spread=0.4)
    o = _sample(12)
    a, b = stable.assess(o, as_of=o.ts), noisy.assess(o, as_of=o.ts)
    assert a.reference_count == b.reference_count == 12
    assert a.confidence == "supported"
    assert b.confidence == "limited" and b.reason == "unstable_reference"
    extreme = _sample(13, outdoor_c=-30, lwt_c=50)
    assert stable.assess(extreme, as_of=extreme.ts).reason == "no_reference"
    late = _sample(14, ts=extreme.ts + MAX_REFERENCE_AGE_S)
    assert stable.assess(late, as_of=late.ts).reason == "stale_reference"


def test_repeated_low_cop_requires_independent_slots_and_survives_restart() -> None:
    model = _train()
    for i in range(12, 14):
        o = _sample(i, 4.0)
        assert not model.assess(o, as_of=o.ts).drift_suspected
    same_slot = replace(o, ts=o.ts + 1)
    assert model.assess(same_slot, as_of=same_slot.ts).reason == "same_slot"
    state = json.loads(json.dumps(model.to_state()))
    restored = HealthyReference.from_state(state, mode=MODE, epoch=EPOCH)
    assert restored is not None and restored.to_state() == state
    o = _sample(14, 4.0)
    assert restored.assess(o, as_of=o.ts).drift_suspected
    normal = _sample(15)
    assert not restored.assess(normal, as_of=normal.ts).drift_suspected
    late = _sample(30, 4.0)
    assert not restored.assess(late, as_of=late.ts).drift_suspected
    assert restored.to_state()["references"] == state["references"]
    restored.reset(epoch="new-settings")
    assert not restored.sealed and restored.to_state()["last_ts"] is None
    assert HealthyReference.from_state(state, mode=MODE, epoch="new-settings") is None


def test_commissioning_and_context_state_are_bounded_and_roundtrip() -> None:
    model = _train(MAX_POINTS, seal=False)
    saturated = _sample(MAX_POINTS)
    assert model.commission(saturated, as_of=saturated.ts, known_healthy=True).reason == "capacity"
    n = MAX_POINTS
    for outdoor in range(-32, 35, 4):
        for lwt in (10, 30, 50):
            n += 1
            o = _sample(n, outdoor_c=outdoor, lwt_c=lwt, load_fraction=1.0)
            model.commission(o, as_of=o.ts, known_healthy=True)
    state = json.loads(json.dumps(model.to_state()))
    assert len(state["training"]) == MAX_CONTEXTS and len(state["training"][0][1]) == MAX_POINTS
    back = HealthyReference.from_state(state, mode=MODE, epoch=EPOCH)
    assert back is not None and back.to_state() == state and back.seal(evidence_available_at=o.ts)
    assert len(back.to_state()["references"]) == 1


@pytest.mark.parametrize(("mode", "epoch"), [("unknown", EPOCH), (MODE, ""), (MODE, 1)])
def test_bad_constructor_keys(mode: str, epoch: str) -> None:
    with pytest.raises(ValueError):
        HealthyReference(mode, epoch)


def _broken_states() -> list[dict]:
    model = _train()
    o = _sample(14, 4.0)
    model.assess(o, as_of=o.ts)
    ready = model.to_state()
    paused = _train(2, seal=False).to_state()
    return [
        {**ready, "version": 1}, {**ready, "mode": "dhw"}, {**ready, "last_ts": -1},
        {k: v for k, v in ready.items() if k != "accum"},
        {**ready, "references": None},
        {**ready, "references": ready["references"] * (MAX_CONTEXTS + 1)},
        {**ready, "references": [False]}, {**ready, "references": [[[0, 6, 2], 12]]},
        {**ready, "references": [[0, 12, 5.0, 0.0, 0]]},
        {**ready, "references": [[[20, 6, 2], 12, 5.0, 0.0, 0]]},
        {**ready, "references": [[[0, 18, 2], 12, 5.0, 0.0, 0]]},
        {**ready, "references": [[[0, 6, -1], 12, 5.0, 0.0, 0]]},
        {**ready, "references": ready["references"] * 2},
        {**ready, "references": [[[0, 6, 2], False, 5.0, 0.0, 0]]},
        {**ready, "references": [[[0, 6, 2], 15, False, 0.0, 0]]},
        {**ready, "references": [[[0, 6, 2], 15, 5.0, -0.1, 0]]},
        {**ready, "references": [[[0, 6, 2], 15, 5.0, 0.1, 10**10]]},
        {**ready, "last_ts": None}, {**ready, "training": paused["training"]},
        {**ready, "accum": [[[1, 6, 2], o.ts, 3.0, 1]]},
        {**ready, "accum": [[[0, 6, 2], o.ts + 1, 3.0, 1]]},
        {**ready, "accum": [[[0, 6, 2], o.ts, 16, 1]]},
        {**ready, "accum": [[[0, 6, 2], o.ts, 3.0, 4]]},
        {**paused, "training": [[[0, 6, 2], []]]},
        {**paused, "training": [[[0, 6, 2], [1]]]},
        {**paused, "training": [[[0, 6, 2], [[-1, 5.0]]]]},
        {**paused, "training": [[[0, 6, 2], [[True, 5.0]]]]},
        {**paused, "training": [[[0, 6, 2], [[1, 50.0]]]]},
        {**paused, "training": [[[0, 6, 2], [[1, 5.0], [1, 5.0]]]]},
        {**paused, "training": [[[0, 6, 2], [[10**10, 5.0]]]]},
    ]


def test_invalid_persisted_states_are_not_clamped_or_partly_restored() -> None:
    assert HealthyReference.from_state([], mode=MODE, epoch=EPOCH) is None
    for state in _broken_states():
        before = copy.deepcopy(state)
        assert HealthyReference.from_state(state, mode=MODE, epoch=EPOCH) is None, state
        assert before == state


def test_predeclared_same_rows_synthetic_slow_drift_vs_adaptive_v2() -> None:
    from tools.replay_healthy_reference import comparison

    result = comparison()
    assert result["healthy_reference_unchanged"]
    assert result["healthy_shadow_available_slots"] == 72
    assert result["recorded_real_home_metrics"] is None
    methods = result["methods"]
    assert all(v["clean_false_alert_slots"] == 0 for v in methods.values())
    assert methods["v2_walk_forward"]["first_detection_delay_s"] is None
    assert methods["v2_frozen"]["first_detection_delay_s"] is None
    assert methods["healthy_shadow"]["first_detection_delay_s"] == 25 * SLOT_S
