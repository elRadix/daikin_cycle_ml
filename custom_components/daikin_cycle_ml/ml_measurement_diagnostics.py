"""Read-only receipt preflight for ML evidence, not physical qualification."""
from __future__ import annotations

from typing import Any

from .binary_sensor import SOURCE_STALE_FACTOR
from .const import UPDATE_INTERVAL_SECONDS
from .coordinator import DataSnapshot
from .engine.timer_health import latest_source_report
from .healthy_reference_diagnostics import status as healthy_status

MAX_BOUND_INPUTS = 64
HA_REPORT_MAX_AGE_S = SOURCE_STALE_FACTOR * UPDATE_INTERVAL_SECONDS


def _coverage(snap: DataSnapshot, states: Any, now: float) -> dict[str, int | str]:
    ids = snap.source_entity_ids
    if (not isinstance(ids, tuple) or not 1 <= len(ids) <= MAX_BOUND_INPUTS
            or any(not isinstance(entity, str) or not entity for entity in ids)
            or len(set(ids)) != len(ids)):
        return {"status": "no_bounded_source_binding", "bound_inputs": 0, "recent_reports": 0,
                "unavailable_inputs": 0, "stale_or_future_reports": 0}
    recent = unavailable = stale = 0
    for entity in ids:
        state = states.get(entity)
        if state is None or state.state in ("unknown", "unavailable"):
            unavailable += 1
        else:
            report = latest_source_report(states, (entity,))
            if report > 0 and 0 <= now - report <= HA_REPORT_MAX_AGE_S:
                recent += 1
            else:
                stale += 1
    return {
        "status": "recent_ha_reports_only" if recent == len(ids) else "incomplete_or_out_of_window",
        "bound_inputs": len(ids), "recent_reports": recent, "unavailable_inputs": unavailable,
        "stale_or_future_reports": stale,
    }


def measurement_preflight(snap: Any, states: Any, *, now: float) -> dict[str, Any]:
    """Describe selected HA receipts and known blockers, with no field labels."""
    if not isinstance(snap, DataSnapshot):
        return {"status": "no_snapshot"}
    receipt = _coverage(snap, states, now)
    preflight = healthy_status(snap, now=now)["snapshot_preflight"]
    blockers = []
    if receipt["status"] != "recent_ha_reports_only":
        blockers.append(receipt["status"])
    if preflight["source_recency"] != "recent_source_report_only":
        blockers.append(preflight["source_recency"])
    operating = preflight["operating_context"]
    if operating != "running_supported_mode":
        blockers.append(operating)
    elif snap.mode != "heating":
        blockers.append("not_space_heating")
    if snap.missing_attrs:
        blockers.append("normalized_inputs_missing")
    cop_blockers = [*blockers, "paired_meter_boundary_unverified"]
    if preflight["cop_basis"] == "no_valid_live_cop":
        cop_blockers.append("no_valid_live_cop")
    # Receipt age is not source/frame chronology, signed energy availability,
    # explicit exclusion coverage, or proof of a continuous delivery interval.
    return {
        "status": "withheld",
        "ha_report_coverage": receipt,
        "paired_cop": {"status": "withheld", "blockers": cop_blockers},
        "active_room_heat": {
            "status": "withheld", "blockers": [*blockers, "delivery_interval_continuity_unverified"],
        },
    }
