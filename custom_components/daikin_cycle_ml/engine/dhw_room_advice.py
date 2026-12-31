"""Room comfort evidence for DHW timing advice only.

Do not change the selected move, native control plan or the manufacturer's
schedule. The room estimate is a measured historical comparison, not a sensor
requirement or permission to steer.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Mapping, Sequence
from statistics import median
from typing import Any

from . import dhw_comfort, dhw_room, dhw_schedule


def recommend(rows: Sequence[dict[str, Any]], usual: Mapping[str, Any], best: Mapping[str, Any] | None,
              hours: float, *, room: Mapping[str, Any] | None, night: Mapping[str, Any] | None,
              zone: dt.tzinfo | None, hygiene: Mapping[str, Any], pick: Callable[..., dict[str, Any] | None]) -> dict[str, Any]:
    """Filter already evaluated candidates using a verified room comfort window."""
    out: dict[str, Any] = {"mode": "advice", "status": "insufficient_room_evidence", "recommended_ts": None}
    measured = []
    for row in (room or {}).get("runs", []):
        loss, recovery = row.get("loss_k"), row.get("recovery_min")
        if (row.get("status") == "recovered" and type(loss) in (float, int) and math.isfinite(loss)
                and dhw_room.MIN_LOSS_K <= loss <= 20 and type(recovery) in (float, int)
                and math.isfinite(recovery) and 0 <= recovery <= dhw_room.LIMIT_S / 60):
            measured.append((float(loss), float(recovery)))
    if len(measured) < dhw_room.MIN_RUNS:
        return out
    # The longest recovered observation is conservative with a small sample;
    # neither unknown nor incomplete recoveries become artificial zeroes.
    recovery = max(row[1] for row in measured)
    out.update(recovery_min=round(recovery), loss_k=round(median(row[0] for row in measured), 2), runs=len(measured))
    ready = (night or {}).get("ready")
    lead = (night or {}).get("lead_min")
    if (zone is None or lead is None or not isinstance(ready, str) or type(lead) not in (int, float)
            or not math.isfinite(lead) or not 0 < lead <= 12 * 60):
        return {**out, "status": "no_protected_window"}
    try:
        hour, minute = map(int, ready.split(":"))
    except ValueError:
        return {**out, "status": "no_protected_window"}
    if not 0 <= hour < 24 or not 0 <= minute < 60 or not 0 < hours <= 24:
        return {**out, "status": "no_protected_window"}

    def hygienic(candidate: Mapping[str, Any]) -> bool:
        start = candidate["ts"]
        return dhw_comfort.hygiene_clear(hygiene, start, start + hours * 3600 + recovery * 60, zone)

    def safe(candidate: Mapping[str, Any]) -> bool:
        if not hygienic(candidate):
            return False
        start = candidate["ts"]
        finish = start + hours * 3600 + recovery * 60
        first = dt.datetime.fromtimestamp(start, zone).date()
        last = dt.datetime.fromtimestamp(finish, zone).date() + dt.timedelta(days=1)
        for offset in range((last - first).days + 1):
            day = first + dt.timedelta(days=offset)
            midnight = dt.datetime.combine(day, dt.time(), zone).timestamp()
            endpoint = dhw_schedule.civil_stamp(midnight, hour * 3600 + minute * 60, zone)
            if endpoint is None or start < endpoint and finish > endpoint - lead * 60:
                return False
        return True

    existing = best or usual
    if not any(hygienic(row) for row in [usual, *[r for r in rows if r.get("why") is None]]):
        return {**out, "status": "disinfection_guard"}
    safe_rows = [row for row in rows if row.get("why") is None and safe(row)]
    selected = existing if safe(existing) else pick(safe_rows, usual) or (usual if safe(usual) else None)
    return {**out, "status": "room_safe" if selected else "comfort_conflict",
            "protected_ready": ready, "protected_lead_min": lead,
            "recommended_ts": selected["ts"] if selected else None,
            "different": bool(selected and selected["ts"] != existing["ts"])}
