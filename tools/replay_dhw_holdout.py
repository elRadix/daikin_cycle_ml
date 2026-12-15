"""Read-only DHW evidence for #832. Run: python -m tools.replay_dhw_holdout."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import sqlite3
from pathlib import Path
from statistics import mean, median
from typing import Any
from zoneinfo import ZoneInfo

from custom_components.daikin_cycle_ml.engine import day_plan, dhw_comfort, dhw_profile, dhw_tank

ZONE = ZoneInfo("Europe/Brussels")
FIT_DAYS = 28
HOLDOUT_DAYS = 4
LITRES = 180.0
PUBLIC = Path(__file__).resolve().parents[1] / "tests/fixtures/db/epra12eav3_20261206.sql.gz"


def bounds(day: dt.date) -> tuple[float, float]:
    start = dt.datetime.combine(day, dt.time(), ZONE).timestamp()
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), ZONE).timestamp()
    return start, end


def _day(ts: float) -> tuple[str, int]:
    day = dt.datetime.fromtimestamp(ts, ZONE).date()
    return day.isoformat(), day.weekday()


def _slot(ts: float) -> int:
    stamp = dt.datetime.fromtimestamp(ts, ZONE)
    return stamp.hour * 2 + stamp.minute // 30


def trace(day: dt.date, *, draw_k: float) -> list[dhw_tank.Sample]:
    """Synthetic sensor trace with an independently specified withdrawal and measured initial condition."""
    lo, hi = bounds(day)
    return [
        (ts, 49.0 - (ts - lo) / 3600 * 0.04 - (draw_k if _slot(ts) >= 16 else 0), dhw_tank.OBSERVED)
        for ts in range(int(lo), int(hi), 60)
    ]


def _fit(day: dt.date) -> tuple[dict[str, Any], float | None, float]:
    samples: list[dhw_tank.Sample] = []
    synthetic_labels = []
    for i in range(FIT_DAYS, 0, -1):
        previous = day - dt.timedelta(days=i)
        label_k = 3.0
        samples.extend(trace(previous, draw_k=label_k))
        # The comparator sees the fixture's prior demand labels, not its
        # sensor-derived learner estimates or any holdout truth.
        synthetic_labels.append(dhw_tank.kwh(label_k, LITRES))
    found = dhw_tank.draws(samples, LITRES)
    learned = dhw_profile.profile(
        found, dhw_profile.days_of(samples, _day, zone=ZONE), _day, _slot,
        today=day.isoformat(), week_of=lambda d: (day - dt.date.fromisoformat(d)).days // 7,
    )
    loss = dhw_tank.standing_loss(samples, found)
    return learned, None if loss is None else float(loss["k_per_h"]), median(synthetic_labels)


def replay(first: dt.date, *, draw_k: float = 3.0) -> dict[str, Any]:
    """Freeze model before the holdout; assess against independently defined truth."""
    learned, loss, prior_median = _fit(first)
    demand_error: list[float] = []
    median_error: list[float] = []
    temp_errors: list[float] = []
    control_errors: list[float] = []
    fallback: str | None = None
    excluded: dict[str, int] = {}
    elapsed: list[int] = []
    for i in range(HOLDOUT_DAYS):
        day = first + dt.timedelta(days=i)
        lo, hi = bounds(day)
        elapsed.append(int((hi - lo) / 3600))
        data = trace(day, draw_k=draw_k)
        # Exclude an explicitly incomplete target day and a day with a
        # hypothetical intervention. Neither can be used as validation truth.
        if i == 2:
            data = data[:len(data) // 2]
        reason = "intervention" if i == 3 else "partial" if len(data) * 60 != hi - lo else None
        if reason is not None:
            excluded[reason] = excluded.get(reason, 0) + 1
            continue
        observed = {ts: value for ts, value, _flags in data}
        horizon = lo + 6 * 3600  # no synthetic withdrawal before 08:00 local
        native = {"source": "schedule", "ts": lo,
                  "reheats": [{"weekday": "daily", "time_s": 22 * 3600}]}
        kwargs: dict[str, Any] = dict(
            now=lo, tz=ZONE, has_tank=True, tank_c=observed[lo], tank_ts=lo,
            litres=LITRES, loss_kph=loss, setpoint_c=49.0, hp_max_c=50.0,
            learned=learned, schedule=native,
        )
        result = dhw_comfort.plan(**kwargs)
        fallback_result = dhw_comfort.plan(**{**kwargs, "tank_ts": lo - 3600})
        assert fallback_result["mode"] == "advice" and fallback_result["next"]["reason"] == "fallback"
        fallback = fallback_result["reason"]
        coverage = result["coverage"]
        if coverage is not None:
            truth = dhw_tank.kwh(draw_k, LITRES)
            demand_error.append(coverage["draw_kwh"] - truth)
            median_error.append(prior_median - truth)
        if loss is not None:
            estimate = day_plan.tank_plan(now=lo, tank_c=observed[lo], loss_k_per_h=loss,
                                          reheats=[], top_c=49.0, end=horizon)
            for point in estimate[1:]:
                value = observed[point["ts"]]
                temp_errors.append(abs(point["v"] - value))
                control_errors.append(abs(observed[lo] - value))
    return {
        "fit_days": FIT_DAYS, "scored_days": HOLDOUT_DAYS - sum(excluded.values()),
        "elapsed_hours": elapsed, "excluded": excluded,
        "demand_available_days": len(demand_error),
        "synthetic_demand_mae_kwh": round(mean(map(abs, demand_error)), 3) if demand_error else None,
        "synthetic_paired_demand": {
            "days": len(demand_error),
            "prior_median_available_days": HOLDOUT_DAYS - sum(excluded.values()),
            "prior_median_prediction_kwh": round(prior_median, 3),
            "prior_median_mae_kwh": round(mean(map(abs, median_error)), 3) if median_error else None,
            "prior_median_bias_kwh": round(mean(median_error), 3) if median_error else None,
            "learner_bias_kwh": round(mean(demand_error), 3) if demand_error else None,
        },
        "synthetic_quiet_tank_mae_c": round(mean(temp_errors), 3) if temp_errors else None,
        "synthetic_quiet_persistence_mae_c": round(mean(control_errors), 3) if control_errors else None,
        "quiet_tank_points": len(temp_errors), "stale_fallback": fallback,
    }


def public_inventory() -> dict[str, Any]:
    """Inspect only the public anonymized SQL fixture; discard the in-memory DB."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(gzip.decompress(PUBLIC.read_bytes()).decode())
        conn.execute("PRAGMA query_only=ON")
        (cycles,) = conn.execute("SELECT COUNT(*) FROM cycles WHERE mode = 'dhw'").fetchone()
        has_tank = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dhw_tank_samples'"
        ).fetchone()
        tank_rows = conn.execute("SELECT COUNT(*) FROM dhw_tank_samples").fetchone()[0] if has_tank else 0
        return {"dhw_cycles": cycles, "tank_samples": tank_rows,
                "measured_demand_labels": "not available", "measured_tank_holdout": "not scored",
                "measured_comfort_or_cost": "not scored"}
    finally:
        conn.close()


def main() -> None:
    print(json.dumps({"public_fixture": public_inventory(),
                      "spring": replay(dt.date(2026, 3, 29)),
                      "autumn": replay(dt.date(2026, 10, 25)),
                      "larger_draw_control": replay(dt.date(2026, 10, 25), draw_k=6.0)},
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
