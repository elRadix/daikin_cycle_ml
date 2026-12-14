"""Chronological ML v2 evidence baseline (#673/#820); run python -m tools.replay_ml_v2."""
from __future__ import annotations

import gzip
import json
import math
import sqlite3
from pathlib import Path
from typing import Any

from custom_components.daikin_cycle_ml.engine.anomaly_engine import evaluate_behaviour
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import BehaviourBaseline, behaviour_values

BASE = "360149f5d4e231e44ecd8171bb738ff77dee01e8"
WARMUP = 48
CYCLES = 144
SLOT_S = 3600
ORIGIN = 1797206400
FAULTS = ((62, 66, "low_cop"), (106, 112, "short_cycle"))
FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/db/epra12eav3_20261206.sql.gz"


def synthetic() -> list[dict[str, Any]]:
    """Fixed test signal, not a population or a simulated home."""
    rows = []
    for i in range(CYCLES):
        noise = ((i * 13) % 17 - 8) / 8.0
        outdoor = 2 if i % 2 == 0 else 6
        label = next((name for lo, hi, name in FAULTS if lo <= i < hi), None)
        rows.append({
            "ts": ORIGIN + i * SLOT_S, "mode": "heating", "outdoor": outdoor,
            "duration_s": 280 if label == "short_cycle" else 1800 + 80 * noise,
            "cop_avg": 1.5 if label == "low_cop" else 3.6 + outdoor / 10 + 0.11 * noise,
            "dT_avg": 4.5 + 0.17 * noise, "rps_avg": 36 + noise,
            "lwt_avg": 34 + 0.9 * noise, "thermal_kw_avg": 4.7 + 0.25 * noise,
            "label": label,
        })
    return rows


def replay(rows: list[dict[str, Any]], *, warmup: int = WARMUP, walk_forward: bool = True) -> list[dict[str, Any]]:
    """Strictly increasing completed-cycle timestamps; no training on the future or on labels."""
    if not 0 <= warmup <= len(rows):
        raise ValueError("invalid warmup split")
    model = BehaviourBaseline()
    prev: float | None = None
    holdout = []
    for i, row in enumerate(rows):
        ts = float(row["ts"])
        if not math.isfinite(ts) or (prev is not None and not ts > prev):
            raise ValueError("cycle timestamps must be strictly increasing")
        prev = ts
        mode, outdoor = row["mode"], row["outdoor"]
        values = behaviour_values(row)
        before = model.sample_count(mode)
        result = evaluate_behaviour(model, mode, values, outdoor, learn=i < warmup or walk_forward)
        if i >= warmup:
            holdout.append({"ts": ts, "label": row.get("label"), "seen_before": before,
                            "z": result.max_abs_z, "alert": result.is_anomaly})
    return holdout


def metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    tp = sum(r["alert"] and bool(r["label"]) for r in rows)
    fp = sum(r["alert"] and not r["label"] for r in rows)
    faults = sum(bool(r["label"]) for r in rows)
    clean = len(rows) - faults
    delays = {}
    for _, _, fault in FAULTS:
        episode = [r for r in rows if r["label"] == fault]
        seen = next((r["ts"] for r in episode if r["alert"]), None)
        delays[fault] = None if seen is None else int(seen - episode[0]["ts"])
    return {"cycles": len(rows), "fault_cycles": faults, "true_alerts": tp, "false_alerts": fp,
            "precision": tp / (tp + fp) if tp + fp else None, "recall": tp / faults if faults else None,
            "false_alerts_per_168_clean_fixture_hours": fp * 168 / clean if clean else None,
            "first_detection_delay_s": delays}


def recorded_inventory() -> dict[str, Any]:
    """Inspect only the bundled, sanitized SQL in a disposable in-memory database."""
    db = sqlite3.connect(":memory:")
    try:
        db.executescript(gzip.decompress(FIXTURE.read_bytes()).decode())
        rows, cop, outdoor, cluster, lo, hi = db.execute(
            "SELECT count(*), count(CASE WHEN cop_avg>0 THEN 1 END), count(outdoor_temp), "
            "count(cluster_id), min(start_ts), max(start_ts) FROM cycles"
        ).fetchone()
        periods = db.execute("SELECT count(*) FROM period_reports").fetchone()[0]
        cop_samples = db.execute("SELECT count(*) FROM cop_samples").fetchone()[0]
    finally:
        db.close()
    return {"fixture": FIXTURE.name, "cycles": rows, "cycles_with_positive_cop": cop,
            "cycles_with_outdoor": outdoor, "cycles_with_cluster_id": cluster,
            "first_last_cycle_start_ts": [lo, hi], "period_report_rows": periods,
            "cop_sample_rows": cop_samples, "fault_truth_labels": False,
            "precision_recall_delay": None, "prediction_error": None, "cluster_stability": None}


def main() -> None:
    rows = synthetic()
    result = {"v2_reference_commit": BASE, "fixture_version": 1, "warmup_cycles": WARMUP,
              "synthetic_walk_forward": metrics(replay(rows)),
              "synthetic_frozen": metrics(replay(rows, walk_forward=False)), "recorded": recorded_inventory()}
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
