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
    valid = (temp is not None and math.isfinite(temp) and 0 <= temp <= 90
             and observed_at is not None and 0 <= now - observed_at <= MATCH_S and bool(source))
    if pending is not None:
        due = pending["due"]
        if now > due + MATCH_S or (valid and pending["source"] != source):
            out.pop("pending")
            out["unpaired"] = out.get("unpaired", 0) + 1
        elif valid and observed_at is not None and due <= observed_at <= due + MATCH_S:
            out.pop("pending")
            matched = {k: v for k, v in pending.items() if k != "source"}
            matched.update(observed_at=observed_at, observed_c=temp)
            out["rows"] = [*(out.get("rows") or []), matched][-KEEP_ROWS:]
    slot = int(now // HORIZON_S)
    if (out.get("pending") is None and out.get("slot") != slot and now - slot * HORIZON_S < MATCH_S
            and valid and temp is not None and loss_kph is not None
            and math.isfinite(loss_kph) and 0 <= loss_kph <= 2):
        out["slot"] = slot
        out["pending"] = {
            "issued": now, "due": now + HORIZON_S, "initial_observed_at": observed_at,
            "initial_c": temp, "predicted_c": round(temp - loss_kph * HORIZON_S / 3600, 3),
            "source": source, "model": "standing_loss_only",
        }
    return out
