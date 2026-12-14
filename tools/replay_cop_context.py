"""Paired chronological P1 COP benchmark. Run python -m tools.replay_cop_context."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
import argparse
import gzip
import json
from pathlib import Path
import sqlite3
from typing import Any

from custom_components.daikin_cycle_ml.engine import cop_context as c, day_expect as de

FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/db/epra12eav3_20261206.sql.gz"
HOUR = 3600


@dataclass(frozen=True)
class Hour:
    ts: int
    mode: str
    x: c.Context | None
    cop: float
    count: int
    outdoor: float | None = None  # retained even if LWT or power is missing


def synthetic() -> list[Hour]:
    rows = []
    for i in range(240):
        # Orthogonal, repeating weather, lift and load variation.
        t, w, p = 2.0 + i % 9, 28.0 + (i // 3) % 8, 0.8 + (i // 7) % 5 * 0.25
        rows.append(Hour(i * HOUR, "heating", (t,w,p), 4.2 + 0.08*t - 0.12*(w-30) + 0.3*p, 12))
    return rows


def recorded(path: Path = FIXTURE) -> tuple[list[Hour], dict[str, int]]:
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(gzip.decompress(path.read_bytes()).decode())
        total, good = db.execute(
            "SELECT count(*),sum(CASE WHEN mode IN ('heating','dhw','cooling') AND cop BETWEEN 1 AND 8 "
            "AND coalesce(is_transition_artifact,0)=0 AND coalesce(boiler_active,0)=0 "
            "AND coalesce(buh_active,0)=0 AND coalesce(is_reconstructed,0)=0 THEN 1 ELSE 0 END) FROM cop_samples"
        ).fetchone()
        rows = db.execute(
            "SELECT CAST(ts/3600 AS INT)*3600 AS hour,mode,avg(outdoor),avg(lwt),avg(power_w)/1000,avg(cop),count(*) "
            "FROM cop_samples WHERE mode IN ('heating','dhw','cooling') AND cop BETWEEN 1 AND 8 "
            "AND coalesce(is_transition_artifact,0)=0 AND coalesce(boiler_active,0)=0 "
            "AND coalesce(buh_active,0)=0 AND coalesce(is_reconstructed,0)=0 "
            "GROUP BY hour,mode HAVING count(*)>=5 ORDER BY hour,mode"
        ).fetchall()
    return [
        Hour(hour, mode, None if None in (outdoor, lwt, load) else (outdoor, lwt, load),
             cop, count, outdoor)
        for hour, mode, outdoor, lwt, load, cop, count in rows
    ], {
        "raw_samples": total, "eligible_samples": good, "eligible_hour_mode_rows": len(rows)}


def pairs(rows: list[Hour]) -> list[tuple[int,c.Context | None,float | None,float,int]]:
    # Predict an hour from the previous complete contiguous same-mode hour.
    out = []
    for a,b in zip(rows, rows[1:]):
        if b.ts - a.ts == HOUR:
            out.append((b.ts, a.x, a.x[0] if a.x is not None else a.outdoor, b.cop, b.count))
        else:
            out.append((b.ts, None, None, b.cop, b.count))
    return out

def scores(errors: list[float]) -> dict[str, float] | None:
    if not errors:
        return None
    return {"mae": round(sum(abs(e) for e in errors)/len(errors),4),
            "bias": round(sum(errors)/len(errors),4)}


def evaluate(source: list[Hour]) -> dict[str, Any]:
    result = {}
    for mode in ("heating","dhw","cooling"):
        rows = pairs([r for r in source if r.mode == mode])
        n = len(rows)
        learn, calibrate, test = rows[:n*6//10], rows[n*6//10:n*8//10], rows[n*8//10:]
        training = learn[-c.MAX_TRAIN:]
        model = c.fit([(x,y) for _,x,_,y,_ in training if x is not None])
        # These are the production hourly-band/interpolator functions used
        # by Planner, not the Behaviour v2 anomaly scorer or a DHW comparator.
        bands = de.hourly_bands((out,y,float(count)) for _,_,out,y,count in training) if mode == "heating" else {}
        bands_matched = de.hourly_bands((out,y,float(count)) for _,x,out,y,count in training if x is not None and c.valid(x,y)) if mode == "heating" else {}
        def predict(x: c.Context | None, out: float | None) -> tuple[float | None,float | None]:
            return (model.predict(x) if model else None, de.cop_at(bands, out))
        ae, be, ce = [], [], []
        available = {"candidate":0,"planner_hourly":0,"candidate_with_planner_fallback":0}
        calibration = [out-y for _,x,t,y,_ in calibrate if (out := predict(x,t)[0]) is not None]
        radius = c.interval_radius(calibration)
        intervals = inside = 0
        for _,x,t,y,_ in test:
            a,b = predict(x,t)
            available["candidate"] += a is not None
            available["planner_hourly"] += b is not None
            available["candidate_with_planner_fallback"] += a is not None or b is not None
            if a is not None and b is not None:
                ae.append(a-y)
                be.append(b-y)
                matched = de.cop_at(bands_matched,t)
                if matched is not None:
                    ce.append(matched-y)
            if a is not None and radius is not None:
                intervals += 1
                inside += abs(a-y) <= radius
        result[mode] = {"train":len(training),"calibration":len(calibrate),"holdout":len(test),
            "test_first_ts":test[0][0] if test else None, "paired_count":len(ae),
            "paired_candidate":scores(ae),"paired_planner_hourly":scores(be), "same_training_planner_hourly":scores(ce),
            "same_training_paired_count":len(ce),"available":available,
            "calibration_residuals":len(calibration),"nominal_90pct_radius":radius,
            "interval_count":intervals,"interval_coverage":inside/intervals if intervals else None}
    return result


def evaluate_weather(source: list[Hour]) -> dict[str, Any]:
    """Fixed second specification. Keep its inspected-fixture metrics out of the default run."""
    result = {}
    for mode in ("heating", "dhw", "cooling"):
        rows = pairs([r for r in source if r.mode == mode])
        n = len(rows)
        learn, calibrate, test = rows[:n*6//10], rows[n*6//10:n*8//10], rows[n*8//10:]
        train = [(out, y, float(count)) for _, _, out, y, count in learn[-c.MAX_TRAIN:] if out is not None]
        model = c.fit_weather([(out, y) for out, y, _ in train])
        bands = de.hourly_bands(train) if mode == "heating" else {}
        calibration = [p-y for _, _, out, y, _ in calibrate if model and (p := model.predict(out)) is not None]
        radius = c.interval_radius(calibration)
        ae, be = [], []
        weather_count = planner_count = interval_count = inside = 0
        for _, _, out, y, _ in test:
            a = model.predict(out) if model else None
            b = de.cop_at(bands, out)
            weather_count += a is not None
            planner_count += b is not None
            if a is not None and b is not None:
                ae.append(a-y)
                be.append(b-y)
            if a is not None and radius is not None:
                interval_count += 1
                inside += abs(a-y) <= radius
        result[mode] = {"holdout": len(test), "paired_count": len(ae),
                        "paired_weather": scores(ae), "paired_planner_hourly": scores(be),
                        "available_weather": weather_count, "available_planner_hourly": planner_count,
                        "nominal_90pct_radius": radius, "calibration_residuals": len(calibration),
                        "interval_count": interval_count, "interval_coverage": inside/interval_count if interval_count else None}
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weather-synthetic", action="store_true", help="Smoke-test the second candidate")
    parser.add_argument("--weather-fixture", type=Path, help="Local trusted compatible SQL.gz for second candidate; provenance must be verified separately")
    args = parser.parse_args()
    if args.weather_synthetic:
        output = {"synthetic": evaluate_weather(synthetic())}
    elif args.weather_fixture:
        if args.weather_fixture.resolve() == FIXTURE.resolve() or args.weather_fixture.read_bytes() == FIXTURE.read_bytes():
            parser.error("The bundled archive was already inspected; do not use it as unseen validation.")
        rows, audit = recorded(args.weather_fixture)
        output = {"external": evaluate_weather(rows), "recorded_quality": audit}
    else:
        rows, audit = recorded()
        output = {"synthetic":evaluate(synthetic()),"recorded":evaluate(rows),"recorded_quality":audit}
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
