"""Chronological two-reading shadow comparison, never a reserve or control model."""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

HORIZON_S = 1800
MATCH_S = 120
MIN_GROUP = 4
MIN_SCORED = 8
KEEP_ROWS = 336
WINDOW_S = 7 * 86400


def _temp(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 <= value <= 90 else None


def _group(gap: float) -> int:
    return -1 if gap <= -3 else 1 if gap >= 3 else 0


def _predictions(rows: list[dict[str, Any]], initial: float, group: int) -> tuple[float, float] | None:
    all_deltas = [row["delta"] for row in rows]
    group_deltas = [row["delta"] for row in rows if row["group"] == group]
    if len(group_deltas) < MIN_GROUP or len(all_deltas) - len(group_deltas) < MIN_GROUP:
        return None
    return _prediction(initial, all_deltas), _prediction(initial, group_deltas)


def _prediction(initial: float, deltas: list[float]) -> float:
    return min(90.0, max(0.0, initial + sum(deltas) / len(deltas)))


def advance(
    state: Mapping[str, Any], *, now: float, source: str, primary: float | None,
    secondary: float | None, observed_at: float | None,
) -> dict[str, Any]:
    """Score only previously issued forecasts, on the same future R5T outcome.

    Both predictors fit the same past outcomes. The candidate selects the
    subset with a similar signed probe gap. No probe position is assumed.
    """
    if not math.isfinite(now) or not source:
        return dict(state)
    if now < state.get("last_issue", -1) and state.get("source") == source:
        return dict(state)
    out: dict[str, Any] = dict(state) if state.get("source") == source else {"source": source}
    rows = [row for row in out.get("rows", []) if now - WINDOW_S <= row["at"] <= now]
    if rows or "rows" in out:
        out["rows"] = rows
    a, b = _temp(primary), _temp(secondary)
    fresh = observed_at if observed_at is not None and 0 <= now - observed_at <= MATCH_S else None
    pending = out.get("pending")
    if pending is not None:
        due = pending["due"]
        if fresh is not None and a is not None and due <= fresh <= due + MATCH_S:
            out.pop("pending")
            row: dict[str, Any] = {"at": fresh, "delta": a - pending["primary"], "group": pending["group"]}
            if (predictions := pending["predictions"]) is not None:
                row["baseline_bias"] = predictions[0] - a
                row["paired_bias"] = predictions[1] - a
                row["baseline_error"] = abs(a - predictions[0])
                row["paired_error"] = abs(a - predictions[1])
            rows = [*rows, row][-KEEP_ROWS:]
            out["rows"] = rows
        elif now > due + MATCH_S:
            out.pop("pending")
            out["expired"] = out.get("expired", 0) + 1
    slot = int(now // HORIZON_S)
    if (out.get("pending") is None and out.get("slot") != slot and now % HORIZON_S < MATCH_S
            and fresh is not None and a is not None and b is not None):
        group = _group(b - a)
        out["last_issue"] = now
        out["slot"] = slot
        out["pending"] = {"due": fresh + HORIZON_S, "primary": a, "group": group,
                          "predictions": _predictions(rows, a, group)}
    return out


def summarize(state: Mapping[str, Any]) -> dict[str, Any]:
    """Publish counts and errors, never measurements or the source identifier."""
    rows = state.get("rows", [])
    scored = [row for row in rows if "paired_error" in row]
    n = len(scored)
    signed = [r for r in scored if "paired_bias" in r and "baseline_bias" in r]
    return {
        "expired_total": state.get("expired", 0), "matched_without_prediction": len(rows)-n,
        "pending": "pending" in state, "signed_pairs": len(signed),
        "paired_bias_c": sum(r["paired_bias"] for r in signed)/len(signed) if len(signed) >= MIN_SCORED else None,
        "r5t_only_bias_c": sum(r["baseline_bias"] for r in signed)/len(signed) if len(signed) >= MIN_SCORED else None,
        "draw_delivery": "unavailable", "reserve_and_reheat": "withheld",
        "scope": "future_r5t_temperature_only", "probe_role": "unverified",
        "status": "comparison_available" if n >= MIN_SCORED else "insufficient_evidence",
        "horizon_s": HORIZON_S, "training_pairs": len(rows), "scored_pairs": n,
        "r5t_only_mae_c": round(sum(row["baseline_error"] for row in scored) / n, 3) if n >= MIN_SCORED else None,
        "paired_mae_c": round(sum(row["paired_error"] for row in scored) / n, 3) if n >= MIN_SCORED else None,
    }
