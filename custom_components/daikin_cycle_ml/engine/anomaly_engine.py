"""Anomaly classification on top of Baseline (Batch 7b). Pure Python."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ..ml.baseline import DEFAULT_Z_THRESHOLD, Baseline

_LOGGER = logging.getLogger(__name__)

SEV_NORMAL = "normal"
SEV_WATCH = "watch"
SEV_WARN = "warn"
SEV_CRITICAL = "critical"

DEFAULT_WATCH_Z = 2.0
DEFAULT_WARN_Z = 3.0
DEFAULT_CRITICAL_Z = 4.5


@dataclass(frozen=True)
class AnomalyResult:
    is_anomaly: bool
    severity: str
    max_abs_z: float
    top_dim: int | None
    top_dim_value: float
    message: str
    details: dict[str, Any] = field(default_factory=dict)


def _opt_float(
    options: Mapping[str, Any] | None, key: str, default: float
) -> float:
    if not options:
        return default
    try:
        return float(options.get(key, default))
    except (TypeError, ValueError):
        return default


def classify_severity(
    max_abs_z: float,
    *,
    watch: float = DEFAULT_WATCH_Z,
    warn: float = DEFAULT_WARN_Z,
    critical: float = DEFAULT_CRITICAL_Z,
) -> str:
    z = abs(float(max_abs_z))
    if z >= critical:
        return SEV_CRITICAL
    if z >= warn:
        return SEV_WARN
    if z >= watch:
        return SEV_WATCH
    return SEV_NORMAL


def _message(severity: str, max_abs_z: float, top_dim: int | None) -> str:
    where = f"dim {top_dim}" if top_dim is not None else "any dim"
    if severity == SEV_CRITICAL:
        return f"Critical anomaly at {where} (z={max_abs_z:.2f})"
    if severity == SEV_WARN:
        return f"Anomaly detected at {where} (z={max_abs_z:.2f})"
    if severity == SEV_WATCH:
        return f"Watch: elevated deviation at {where} (z={max_abs_z:.2f})"
    return "No anomaly"


def evaluate(
    vector: list[float],
    baseline: Baseline,
    options: Mapping[str, Any] | None = None,
) -> AnomalyResult:
    """Evaluate a single feature vector against a fitted Baseline."""
    if not vector:
        return AnomalyResult(
            is_anomaly=False, severity=SEV_NORMAL,
            max_abs_z=0.0, top_dim=None, top_dim_value=0.0,
            message="Empty vector", details={"reason": "empty"},
        )
    if len(vector) != baseline.dim:
        return AnomalyResult(
            is_anomaly=False, severity=SEV_NORMAL,
            max_abs_z=0.0, top_dim=None, top_dim_value=0.0,
            message="Dim mismatch", details={"reason": "dim_mismatch"},
        )
    if baseline.sample_count < 3:
        return AnomalyResult(
            is_anomaly=False, severity=SEV_NORMAL,
            max_abs_z=0.0, top_dim=None, top_dim_value=0.0,
            message="Baseline not ready",
            details={"reason": "not_ready", "n": baseline.sample_count},
        )

    watch = _opt_float(options, "anomaly_watch_z", DEFAULT_WATCH_Z)
    warn = _opt_float(options, "anomaly_warn_z", DEFAULT_WARN_Z)
    critical = _opt_float(options, "anomaly_critical_z", DEFAULT_CRITICAL_Z)
    z_threshold = _opt_float(options, "anomaly_z_threshold", DEFAULT_Z_THRESHOLD)

    mz = baseline.max_abs_z(vector)
    top = baseline.top_dim(vector)
    top_val = float(vector[top]) if top is not None else 0.0
    sev = classify_severity(mz, watch=watch, warn=warn, critical=critical)
    is_anom = mz > z_threshold and sev != SEV_NORMAL
    return AnomalyResult(
        is_anomaly=is_anom,
        severity=sev,
        max_abs_z=round(mz, 3),
        top_dim=top,
        top_dim_value=round(top_val, 3),
        message=_message(sev, mz, top),
        details={"z_threshold": z_threshold, "n": baseline.sample_count},
    )


def evaluate_behaviour(
    baseline: Any,
    mode: str | None,
    values: Mapping[str, float | None],
    outdoor: Any = None,
    *,
    learn: bool = True,
    options: Mapping[str, Any] | None = None,
) -> AnomalyResult:
    """#443 ML v2: score a cycle on its behaviour, then learn it.

    ``is_anomaly`` follows the persistence rule of ``BehaviourBaseline``
    (z >= 4 on two consecutive cycles, or z >= 6 once); severity is the
    usual watch / warn / critical of this cycle's own z.
    """
    from ..ml.behaviour_baseline import feature_index

    sc, alert = baseline.observe(mode, values, outdoor, learn=learn)
    if not sc.z:
        if sc.lower_heating_dt:
            return AnomalyResult(False, SEV_NORMAL, 0.0, None, 0.0, "Lower heating ΔT alone",
                                 {"reason": "lower_heating_dt", "n": baseline.sample_count(mode)})
        return AnomalyResult(
            is_anomaly=False, severity=SEV_NORMAL,
            max_abs_z=0.0, top_dim=None, top_dim_value=0.0,
            message="Baseline not ready",
            details={"reason": "not_ready", "n": baseline.sample_count(mode)},
        )
    watch = _opt_float(options, "anomaly_watch_z", DEFAULT_WATCH_Z)
    warn = _opt_float(options, "anomaly_warn_z", DEFAULT_WARN_Z)
    critical = _opt_float(options, "anomaly_critical_z", DEFAULT_CRITICAL_Z)
    mz = sc.max_abs_z
    top_name = sc.top
    top = feature_index(top_name)
    # top_name is a key of sc.z: only measured dimensions are scored
    raw = float(values.get(top_name) or 0.0) if top_name else 0.0
    sev = classify_severity(mz, watch=watch, warn=warn, critical=critical)
    return AnomalyResult(
        is_anomaly=bool(alert) and sev != SEV_NORMAL,
        severity=sev,
        max_abs_z=round(mz, 3),
        top_dim=top,
        top_dim_value=round(raw, 3),
        message=_message(sev, mz, top),
        details={
            "ml_version": 2,
            "group": sc.group,
            "groups_by_dim": sc.groups_by_dim,
            "top_dim_name": top_name,
            "z": {k: round(v, 2) for k, v in sc.z.items()},
            "n": baseline.sample_count(mode),
        },
    )
