"""Small rolling DHW temperature evidence ledger; never a control input."""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

KEY = "dhw_temperature_validation_v1"
HORIZON_S = 1800
MATCH_S = 120
KEEP_ROWS = 336


def advance(
    state: Mapping[str, Any], *, now: float, temp: float | None,
    observed_at: float | None, source: str, loss_kph: float | None,
) -> dict[str, Any]:
    """Pair a reference prediction with a distinct fresh temperature, or abstain.

    No recorded draw, heat delivery, or schedule action is inferred from an
    endpoint. The standing-loss reference assumes none and may be wrong.
    """
    out = dict(state)
    pending = out.get("pending")
    fresh = observed_at if observed_at is not None and 0 <= now - observed_at <= MATCH_S else None
    valid = (fresh is not None and temp is not None and math.isfinite(temp)
             and 0 <= temp <= 90 and bool(source))
    if pending is not None:
        due = pending["due"]
        # The measurement window and delivery freshness are separate.
        # Score a fresh in-window endpoint before expiring by sampler time.
        if valid and fresh is not None and pending["source"] == source and due <= fresh <= due + MATCH_S:
            out.pop("pending")
            matched = {k: v for k, v in pending.items() if k != "source"}
            matched.update(observed_at=fresh, observed_c=temp)
            out["rows"] = [*(out.get("rows") or []), matched][-KEEP_ROWS:]
        elif now > due + MATCH_S or (valid and pending["source"] != source):
            out.pop("pending")
            out["unpaired"] = out.get("unpaired", 0) + 1
    slot = int(now // HORIZON_S)
    if (out.get("pending") is None and out.get("slot") != slot and now - slot * HORIZON_S < MATCH_S
            and valid and fresh is not None and temp is not None and loss_kph is not None
            and math.isfinite(loss_kph) and 0 <= loss_kph <= 2):
        out["slot"] = slot
        out["pending"] = {
            "issued": now, "due": fresh + HORIZON_S, "initial_observed_at": fresh,
            "initial_c": temp, "predicted_c": round(temp - loss_kph * HORIZON_S / 3600, 3),
            "source": source, "model": "standing_loss_only",
        }
    return out


def _temperature(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 <= value <= 90 else None


def summarize(state: Mapping[str, Any]) -> dict[str, Any]:
    """Aggregate only retained matched endpoints; never export a row."""
    reference: list[float] = []
    persistence: list[float] = []
    for row in state.get("rows") or []:
        if not isinstance(row, Mapping):
            continue
        actual = _temperature(row.get("observed_c"))
        predicted = _temperature(row.get("predicted_c"))
        initial = _temperature(row.get("initial_c"))
        if actual is None or predicted is None or initial is None:
            continue
        reference.append(abs(predicted - actual))
        persistence.append(abs(initial - actual))
    n = len(reference)
    unpaired = state.get("unpaired", 0)
    return {
        "scope": "tank_temperature_only",
        "model": "standing_loss_only",
        "horizon_s": HORIZON_S,
        "endpoint_tolerance_s": MATCH_S,
        "status": "temperature_pairs_available" if n else "no_temperature_pairs",
        "matched_temperature_pairs": n,
        "pending_temperature_pair": bool(state.get("pending")),
        "unpaired_attempts_total": max(0, unpaired) if type(unpaired) is int else 0,
        "reference_mae_c": round(sum(reference) / n, 3) if n else None,
        "persistence_mae_c": round(sum(persistence) / n, 3) if n else None,
        "unscored": ["draw_demand", "delivered_heat", "schedule_execution", "cost"],
    }
