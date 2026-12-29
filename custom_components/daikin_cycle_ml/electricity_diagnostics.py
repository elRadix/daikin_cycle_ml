"""Read-only electrical provenance; receipt evidence is not a metering interval."""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from homeassistant.core import State

from .const import ATTR_BUH_STEP1, ATTR_BUH_STEP2, tolerant_on
from .coordinator import DataSnapshot
from .ml_measurement_diagnostics import HA_REPORT_MAX_AGE_S
from .split_power_display import observe

_METHODS = {
    "power_meter": "configured_power_meter",
    "espaltherma_v2_stats": "backend_reported_estimate",
    "inverter_estimated_v1": "inverter_current_estimate",
}


def _recent(stamp: Any, now: float) -> bool:
    return (isinstance(stamp, (int, float)) and not isinstance(stamp, bool)
            and stamp > 0 and 0 <= now - stamp <= HA_REPORT_MAX_AGE_S)


def _watts(value: Any) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        watts = float(value)
    except OverflowError:
        return None
    return watts if math.isfinite(watts) and watts >= 0 else None


def _entity(coord: Any, role: str) -> str | None:
    value = getattr(coord, role, None)
    return value if isinstance(value, str) and value else None


def _role(entity: str | None, state: State | None, watts: float | None, now: float,
          *, duplicate: bool = False) -> dict[str, Any]:
    """The latest receipt from a configured role, not the snapshot's input."""
    if duplicate:
        status = "same_entity_as_primary"
    elif entity is None:
        status = "not_configured"
    elif not isinstance(state, State) or state.state in ("unknown", "unavailable", ""):
        status = "unavailable"
    elif not isinstance(state.last_reported, datetime) or not _recent(state.last_reported.timestamp(), now):
        status = "stale_or_future_receipt"
    elif watts is None:
        status = "invalid_power_reading"
    else:
        status = "reported_power"
    return {
        "status": status,
        "watts": watts if status == "reported_power" else None,
    }


def electricity_provenance(coord: Any, snap: Any, states: Any, *, now: float,
                           measurement: dict[str, Any]) -> dict[str, Any]:
    """Explain what DCM selected and what configured meters currently report.

    Never recompute energy, infer physical wiring, or convert sample counts to
    coverage. Receipt freshness is neither source alignment nor independence.
    """
    primary_id = _entity(coord, "power_sensor")
    backup_id = _entity(coord, "buh_power_sensor")
    duplicate = backup_id is not None and backup_id == primary_id
    primary = states.get(primary_id) if primary_id is not None else None
    backup = states.get(backup_id) if backup_id is not None and not duplicate else None
    # Reuse the strict, unit-aware split-meter reader. Do not normalize a large
    # negative reading to zero based on equipment step bits in diagnostics.
    p = primary if isinstance(primary, State) else None
    b = backup if isinstance(backup, State) else None
    display = observe(now=now, primary=p, backup=b)
    main_meter = _role(primary_id, p, display.primary_w, now)
    buh_meter = _role(backup_id, b, display.backup_w, now, duplicate=duplicate)

    source = snap.electrical_power_source if isinstance(snap, DataSnapshot) else "none"
    method = _METHODS.get(source, "unknown") if isinstance(source, str) else "unknown"
    current = (isinstance(snap, DataSnapshot)
               and _recent(snap.last_sample_ts, now) and _recent(snap.last_success_ts, now)
               and not snap.report_hold and not snap.retained_individual
               and not snap.hydraulics_source_unavailable
               and measurement.get("ha_report_coverage", {}).get("status") == "recent_ha_reports_only")
    value = _watts(snap.electrical_power_w) if isinstance(snap, DataSnapshot) else None
    if method == "unknown" or value is None:
        status = "unavailable"
    elif not current:
        status = "held_or_stale_snapshot"
    elif method == "configured_power_meter":
        status = "meter_path" if main_meter["status"] == "reported_power" else "meter_receipt_unverified"
    else:
        status = "estimated"

    if buh_meter["status"] == "reported_power":
        backup_method = "configured_power_meter"
    elif current and isinstance(snap, DataSnapshot) and isinstance(snap.attrs, dict) and (
            tolerant_on(snap.attrs.get(ATTR_BUH_STEP1)) or tolerant_on(snap.attrs.get(ATTR_BUH_STEP2))):
        backup_method = "step_rating_estimate"
    else:
        backup_method = "unknown"

    return {
        "scope": "current_snapshot_and_latest_configured_meter_receipts_only",
        "selected_electrical_power": {"method": method, "status": status,
                                      "watts": value if status in ("estimated", "meter_path") else None},
        "primary_meter": main_meter,
        "backup_heater_meter": buh_meter,
        "backup_heater_basis": backup_method,
        "day_meter_coverage": "not_established_by_current_power",
        "comparison_limitations": ["physical_meter_boundary_unverified", "matched_interval_not_established",
                                   "current_power_not_a_daily_energy_measurement"],
    }
