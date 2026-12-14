"""Reproduce the #831 healthy reference's predeclared synthetic comparison."""
from __future__ import annotations

import json
from typing import Any

from custom_components.daikin_cycle_ml.engine.anomaly_engine import evaluate_behaviour
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline
from custom_components.daikin_cycle_ml.ml.healthy_reference import SLOT_S, HealthyReference, Observation

WARMUP = 48
CLEAN = 24
FAULT = 48
ORIGIN = 1_767_225_600


def _metrics(alerts: list[bool]) -> dict[str, int | None]:
    first = next((i for i, on in enumerate(alerts[CLEAN:]) if on), None)
    return {
        "clean_false_alert_slots": sum(alerts[:CLEAN]),
        "drift_alert_slots": sum(alerts[CLEAN:]),
        "first_detection_delay_s": None if first is None else first * SLOT_S,
    }


def comparison() -> dict[str, Any]:
    """Offer the same observations/split to v2 and the shadow, without label leakage."""
    adaptive, frozen = BehaviourBaseline(), BehaviourBaseline()
    shadow = HealthyReference("heating", "synthetic-commissioning-1")
    alerts: dict[str, list[bool]] = {"v2_walk_forward": [], "v2_frozen": [], "healthy_shadow": []}
    ready = 0
    geometry: list[list[Any]] = []
    for i in range(WARMUP + CLEAN + FAULT):
        # Fixed drift and perturbation, never adjusted to match an alert.
        shift = max(0, i - WARMUP - CLEAN + 1) * 0.008
        cop = 5.0 - shift + (0.025, -0.025, 0.0)[i % 3]
        o = Observation(ORIGIN + i * SLOT_S, "heating", 2.0, 34.0, 0.5, cop, 0.95, 10.0)
        values = {"cop_avg": cop}
        live_score = evaluate_behaviour(adaptive, o.mode, values, o.outdoor_c)
        frozen_score = evaluate_behaviour(frozen, o.mode, values, o.outdoor_c, learn=i < WARMUP)
        if i < WARMUP:
            shadow.commission(o, as_of=o.ts, known_healthy=True)
            continue
        if i == WARMUP:
            # The fixed synthetic commissioning label is available at the
            # close of warm-up, one slot before the first holdout measurement.
            assert shadow.seal(evidence_available_at=o.ts - SLOT_S)
            geometry = shadow.to_state()["references"]
        score = shadow.assess(o, as_of=o.ts)
        ready += score.expected_cop is not None
        alerts["v2_walk_forward"].append(live_score.is_anomaly)
        alerts["v2_frozen"].append(frozen_score.is_anomaly)
        alerts["healthy_shadow"].append(score.drift_suspected)
    return {
        "synthetic_fixture_version": 1,
        "warmup_slots": WARMUP,
        "clean_holdout_slots": CLEAN,
        "drift_holdout_slots": FAULT,
        "slot_seconds": SLOT_S,
        "healthy_reference_unchanged": shadow.to_state()["references"] == geometry,
        "healthy_shadow_available_slots": ready,
        "methods": {name: _metrics(rows) for name, rows in alerts.items()},
        "recorded_real_home_metrics": None,
    }


def main() -> None:
    print(json.dumps(comparison(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
