"""Read-only, matched-row contextual COP audit using an existing sampled archive."""
from __future__ import annotations

import argparse
from contextlib import closing
import gzip
import json
from pathlib import Path
from itertools import pairwise
import sqlite3
import random
from collections import defaultdict
from typing import Any

from custom_components.daikin_cycle_ml.engine import cop_context as c, cop_context_evidence as e, day_expect as de
from custom_components.daikin_cycle_ml.engine import cop_hourly_shadow as hourly
from tools.replay_cop_context import FIXTURE, scores

_REQUIRED = ("ts", "mode", "source", "cop", "outdoor", "lwt", "power_w", "power_stable",
             "is_transition_artifact", "boiler_active", "buh_active", "is_reconstructed")
QUALITY = ("matched_context", "outdoor_only", "no_prior_context")


def _read(db: sqlite3.Connection, first: int, last: int) -> tuple[list[e.EvidenceHour], dict[str, int]]:
    if not 0 <= first < last <= 253402300800:
        raise ValueError("Invalid chronological window")
    columns = {row[1] for row in db.execute("PRAGMA table_info(cop_samples)")}
    if not columns.issuperset(_REQUIRED):
        raise ValueError("COP sample schema does not record the required evidence fields")
    provenance = "cop_source" if "cop_source" in columns else "NULL AS cop_source"
    # #1222: archives from data migration v38 on record the observed stability.
    if "power_stability" in columns:
        provenance += ",power_stability"
    cur = db.execute(
        f"SELECT {','.join(_REQUIRED)},{provenance} FROM cop_samples "
        "WHERE ts >= ? AND ts < ? ORDER BY ts LIMIT ?", (first, last, e.MAX_ROWS + 1),
    )
    keys = [d[0] for d in cur.description]
    return e.aggregate([dict(zip(keys, row, strict=True)) for row in cur])


def _quality(prior: e.EvidenceHour | None) -> str:
    return ("no_prior_context" if prior is None else "matched_context" if prior.x is not None
            else "outdoor_only" if prior.outdoor is not None else "no_prior_context")


def _day_interval(blocks: dict[int, list[float]]) -> list[float] | None:
    """Resample UTC days as units, retaining the number of hours in each day."""
    if len(blocks) < 2:
        return None
    rng = random.Random(831)
    days = [(sum(values), len(values)) for values in blocks.values()]
    draws = []
    for _ in range(2000):
        sample = rng.choices(days, k=len(days))
        draws.append(sum(x for x, _ in sample)/sum(n for _, n in sample))
    draws.sort()
    return [round(draws[i], 4) for i in (49, 1949)]


def _blend_report(calibration: list[Any], test: list[Any], baseline: dict[str, Any],
                  legacy: c.ContextCOP | None) -> dict[str, Any]:
    """Frozen hourly benchmark on the exact same split as the old regression."""
    def eligible(pairs):
        for target, prior in pairs:
            if prior is not None and (base := de.cop_at(baseline, prior.outdoor)) is not None:
                yield target, prior, base, hourly.blend(base, prior.cop)

    cal = [(base-t.cop, trial-t.cop) for t, _, base, trial in eligible(calibration)]
    radii = [c.interval_radius([pair[i] for pair in cal]) for i in range(2)]
    rows = []
    old_support = []
    persistence = []
    days = defaultdict(list)
    for target, prior, base, trial in eligible(test):
        row = (target.cop, trial, base)
        rows.append(row)
        persistence.append(prior.cop-target.cop)
        days[target.ts // 86400].append(abs(base-target.cop) - abs(trial-target.cop))
        if legacy and legacy.predict(prior.x) is not None:
            old_support.append(row)
    return {
        "model": hourly.MODEL, "holdout_hours": len(test), "unscored_hours": len(test)-len(rows),
        "calibration_pairs": len(cal), "planner_radius": radii[0], "candidate_radius": radii[1],
        "all_supported": _score(rows, radii[1], (radii[1], radii[0])),
        "prior_context_support": _score(old_support, radii[1], (radii[1], radii[0])),
        "persistence_only": scores(persistence), "utc_days": len(days),
        "day_bootstrap_mae_reduction_95pct": _day_interval(days),
    }


def report(hours: list[e.EvidenceHour]) -> dict[str, Any]:
    """Same fixed split and algorithms as #857, with explicitly bounded evidence."""
    if any(right.ts <= left.ts for left, right in pairwise(hours)):
        raise ValueError("Evidence hours must be strictly chronological without duplicates")
    result = {}
    for mode in e.MODES:
        rows = [r for r in hours if r.mode == mode]
        pairs = [(current, previous if current.ts - previous.ts == e.HOUR else None)
                 for previous, current in zip(rows, rows[1:])]
        n = len(pairs)
        training = pairs[:n*6//10][-c.MAX_TRAIN:]
        calibration, test = pairs[n*6//10:n*8//10], pairs[n*8//10:]
        model = c.fit([(prev.x, target.cop) for target, prev in training if prev is not None and prev.x is not None])
        baseline = de.hourly_bands((prev.outdoor, target.cop, float(target.count))
                                   for target, prev in training if prev is not None) if mode == "heating" else {}

        def contextual(prior: e.EvidenceHour | None) -> float | None:
            return model.predict(prior.x) if model is not None and prior is not None else None

        def predict(target: e.EvidenceHour, prior: e.EvidenceHour | None) -> tuple[float, float | None, float | None]:
            return target.cop, contextual(prior), de.cop_at(baseline, prior.outdoor) if prior else None

        calibration_rows = [predict(target, prior) for target, prior in calibration]
        calibration_errors = [pred - target for target, pred, _ in calibration_rows if pred is not None]
        common_errors = [(pred - target, base - target) for target, pred, base in calibration_rows
                         if pred is not None and base is not None]
        radius = c.interval_radius(calibration_errors)
        pair_radii = (c.interval_radius([a for a, _ in common_errors]),
                      c.interval_radius([b for _, b in common_errors]))
        groups: dict[str, list[tuple[float, float | None, float | None]]] = {name: [] for name in QUALITY}
        for target, prior in test:
            groups[_quality(prior)].append(predict(target, prior))
        result[mode] = {
            "hourly_blend": _blend_report(calibration, test, baseline, model) if mode == "heating" else None,
            "training_hours": len(training), "calibration_hours": len(calibration),
            "holdout_hours": len(test), "calibration_residuals": len(calibration_errors),
            "nominal_90pct_radius": radius,
            "reported_cop_provenance_counts": {tag: sum(t.provenance == tag for t, _ in test)
                                               for tag in sorted({t.provenance for t, _ in test})},
            "paired_interval_calibration": {
                "hours": len(common_errors),
                "candidate_radius": pair_radii[0],
                "planner_hourly_radius": pair_radii[1],
            },
            "quality": {name: _score(rows_for_quality, radius, pair_radii)
                        for name, rows_for_quality in groups.items()},
        }
    return result


def _score(
    rows: list[tuple[float, float | None, float | None]],
    radius: float | None,
    pair_radii: tuple[float | None, float | None],
) -> dict[str, Any]:
    paired = [(pred - target, base - target) for target, pred, base in rows if pred is not None and base is not None]
    interval = [abs(pred - target) for target, pred, _ in rows if radius is not None and pred is not None]
    candidate_radius, planner_radius = pair_radii
    paired_interval = None
    if candidate_radius is not None and planner_radius is not None and paired:
        paired_interval = {
            "hours": len(paired),
            "candidate_coverage": sum(abs(a) <= candidate_radius for a, _ in paired) / len(paired),
            "planner_hourly_coverage": sum(abs(b) <= planner_radius for _, b in paired) / len(paired),
        }
    policy = [(pred if pred is not None else base, base, target)
              for target, pred, base in rows if base is not None]
    return {
        "with_fallback": {"hours": len(policy), "unscored": len(rows)-len(policy),
                          "policy": scores([pred-target for pred, _, target in policy]),
                          "planner": scores([base-target for _, base, target in policy])},
        "paired_interval": paired_interval,
        "target_hours": len(rows),
        "candidate_available": sum(p is not None for _, p, _ in rows),
        "planner_hourly_available": sum(b is not None for _, _, b in rows),
        "paired_hours": len(paired), "paired_candidate": scores([a for a, _ in paired]),
        "paired_planner_hourly": scores([b for _, b in paired]),
        "calibrated_interval_count": len(interval),
        "interval_coverage": (sum(error <= radius for error in interval) / len(interval)
                              if radius is not None and interval else None),
    }


def archive_hours() -> list[e.EvidenceHour]:
    """Read the fixed public replay archive, never the active HA database."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(gzip.decompress(FIXTURE.read_bytes()).decode())
        db.execute("PRAGMA query_only=ON")
        hours, _ = _read(db, 0, 253402300800)
    return [h for h in hours if h.mode == "heating"]


def forward_checks(hours: list[e.EvidenceHour]) -> list[dict[str, Any]]:
    """Earlier expanding training cuts. Each following tenth is scored once."""
    pairs = list(pairwise(hours))
    results = []
    for k in range(4, 10):
        start = len(pairs)*k//10
        end = len(pairs)*(k+1)//10
        bands = de.hourly_bands((prior.outdoor, target.cop, float(target.count))
                                for prior, target in pairs[max(0, start-c.MAX_TRAIN):start]
                                if target.ts-prior.ts == e.HOUR)
        paired = []
        for prior, target in pairs[start:end]:
            base = de.cop_at(bands, prior.outdoor)
            if target.ts-prior.ts == e.HOUR and base is not None:
                paired.append((base-target.cop, hourly.blend(base, prior.cop)-target.cop))
        results.append({"training_end": start, "requested": end-start, "paired": len(paired),
                        "planner": scores([b for b, _ in paired]), "blend": scores([v for _, v in paired])})
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-copy", type=Path, help="Local SQLite copy, opened read-only; defaults to bundled archive")
    parser.add_argument("--first-ts", type=int, default=0, help="Inclusive UTC epoch seconds")
    parser.add_argument("--last-ts", type=int, default=253402300800, help="Exclusive UTC epoch seconds")
    args = parser.parse_args()
    if args.db_copy:
        conn = sqlite3.connect(args.db_copy.resolve().as_uri() + "?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(":memory:")
    with closing(conn) as db:
        if not args.db_copy:
            db.executescript(gzip.decompress(FIXTURE.read_bytes()).decode())
        db.execute("PRAGMA query_only=ON")
        hours, audit = _read(db, args.first_ts, args.last_ts)
    print(json.dumps({
        "protocol": "paired_interval_evidence_v1", "cohort": "local_copy" if args.db_copy else "previously_inspected_public_archive",
        "recorded_health_or_meter_truth": None, "qualification": audit, "modes": report(hours),
        "heating_forward_checks": forward_checks([h for h in hours if h.mode == "heating"]),
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
