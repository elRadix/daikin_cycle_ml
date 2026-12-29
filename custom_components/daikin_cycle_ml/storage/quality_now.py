"""#1574: older day scores under today's scoring rule, for the daily card.

Scoring rule 3 (#1173) stopped deducting points from a heating run for a
small temperature difference. Stored scores keep the rule they were made
with, so a week around that change held two kinds of scores and the card
showed no line and no average. Older runs are scored again without that
deduction while reading; nothing stored is rewritten.

A run is only recalculated in full when the old rule gives exactly its
stored score. Otherwise (settings changed since) just the deduction itself,
known from the stored ``dT_max``, is given back, which can differ by a point.
"""
from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from typing import Any

from ..engine.quality_scorer import (
    CURRENT_QUALITY_VERSION,
    LEGACY_QUALITY_VERSION,
    rescore_history,
    score_breakdown,
)
from . import reports as report_dates

DAY_S = 86400.0


def scores_now(
    runs: list[dict[str, Any]], options: Mapping[str, Any] | None, tz: Any = None,
) -> dict[int, int | None]:
    """Score per run id under the current rule; None when it cannot be known.

    ``runs``: every closed run in start order, pulses included, because the
    pause before a run and the day's share of short runs count as well.
    """
    def day_at(ts: float) -> str:
        return report_dates.local_day(ts, tz)

    was = rescore_history(runs, options, day_at=day_at)
    # The display changes the scoring rule, not the age of the persisted
    # segment evidence. A migrated legacy default zero remains unknown.
    current_runs = [
        {**r, "quality_version": CURRENT_QUALITY_VERSION,
         "is_run_segment": r.get("is_run_segment") if r.get("quality_version") == CURRENT_QUALITY_VERSION
         or r.get("is_run_segment") == 1 else None}
        for r in runs
    ]
    now = rescore_history(current_runs, options, day_at=day_at)
    out: dict[int, int | None] = {}
    for run in runs:
        key, stored, version = run["id"], run["quality_score"], run["quality_version"]
        if stored is None or version not in (LEGACY_QUALITY_VERSION, CURRENT_QUALITY_VERSION):
            out[key] = None
        elif version == CURRENT_QUALITY_VERSION or run["mode"] != "heating":
            out[key] = stored  # both rules are the same outside heating
        elif was[key] == stored:
            out[key] = now[key]
        elif stored > 0:
            back = score_breakdown({**run, "duration_s": None}, options)["low_dt"]
            out[key] = min(100, round(stored + back))
        else:
            out[key] = None  # at 0 the total deduction is no longer known
    return out


async def annotate(db: Any, rows: Sequence[dict[str, Any]], options: Mapping[str, Any]) -> None:
    """Set ``quality_now`` / ``quality_run_now`` on day rows with an older rule."""
    old = [r for r in rows if r.get("cycles") and r.get("quality_version") != CURRENT_QUALITY_VERSION]
    carried = [r for r in rows if r.get("quality_run") is not None
               and r.get("quality_run_version") != CURRENT_QUALITY_VERSION]
    if not old and not carried:
        return
    tz = db.report_tz
    since = report_dates.day_start_ts(min(r["day"] for r in (*old, *carried)), tz)
    async with db._require().execute(
        "SELECT id, start_ts, end_ts, duration_s, mode, dT_max, buh_used, buh_s, defrost_used, "
        "defrost_s, dhw_tank_temp, COALESCE(is_transient, 0) AS is_transient, is_reconstructed, is_run_segment, "
        "quality_score, quality_version FROM cycles WHERE end_ts IS NOT NULL AND end_ts > ? "
        "AND end_ts <= ? AND start_ts <= end_ts ORDER BY start_ts", (since - 2 * DAY_S, time.time()),
    ) as cur:
        runs = [dict(r) for r in await cur.fetchall()]
    by_id = scores_now(runs, options, tz)
    for row in carried:
        if (score := by_id.get(row.get("quality_run_id", -1))) is not None:
            row["quality_run_now"] = score
    days: dict[tuple[str, str], list[int]] = {}
    for run in runs:
        if not run["is_transient"] and (score := by_id[run["id"]]) is not None:
            key = (report_dates.local_day(run["start_ts"], tz), run["mode"] or "unknown")
            days.setdefault(key, []).append(score)
    for row in old:
        known = days.get((row["day"], row["mode"]), [])
        # Only when every run behind the stored day average is still there.
        if len(known) == row["cycles"]:
            row["quality_now"] = round(sum(known) / len(known), 1)
