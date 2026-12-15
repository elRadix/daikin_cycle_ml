"""Small, read-only snapshot preflight for the offline #831 shadow."""
from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import Any

from .binary_sensor import SOURCE_STALE_FACTOR
from .const import (
    ATTR_BUH_STEP1,
    ATTR_BUH_STEP2,
    ATTR_DEFROST_OPERATION,
    MAX_COP,
    MODE_DEFROST,
    UPDATE_INTERVAL_SECONDS,
    tolerant_on,
)
from .coordinator import DataSnapshot
from .engine.attribute_compat import build_compat_view
from .engine.thermal import boiler_signals_trusted
from .ml.healthy_reference import MODES

_COP_TAGS = {
    # The source of a configured COP sensor is not known to this integration.
    "cop_sensor": "external_cop_unverified",
    # Even with a power meter, the numerator can be flow × dT or an RPM
    # estimate: the COP tag records only the electrical path here.
    "computed_power_meter": "meter_power_thermal_path_unverified",
    "computed_espaltherma_v2_stats": "device_power_thermal_path_unverified",
    "computed_inverter_estimated_v1": "estimated_inverter_power",
}


def _has_number(value: Any, maximum: float) -> bool:
    # Ordering excludes both infinities and NaN without coercing sensor text.
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= maximum


def _recency(snap: DataSnapshot, now: float) -> str:
    if not _has_number(snap.last_success_ts, sys.float_info.max):
        return "not_reported"
    window = SOURCE_STALE_FACTOR * UPDATE_INTERVAL_SECONDS
    if (not _has_number(snap.last_sample_ts, sys.float_info.max)
            or not 0 <= now - snap.last_success_ts <= window or not 0 <= now - snap.last_sample_ts <= window):
        return "stale_or_future"
    return "recent_source_report_only"


def _operating_context(snap: DataSnapshot) -> str:
    view = build_compat_view(snap.attrs) if isinstance(snap.attrs, Mapping) else {}
    if snap.mode == MODE_DEFROST or tolerant_on(view.get(ATTR_DEFROST_OPERATION)):
        return "defrost_reported"
    if (boiler_signals_trusted(snap) and snap.boiler_active is True
            or tolerant_on(view.get(ATTR_BUH_STEP1)) or tolerant_on(view.get(ATTR_BUH_STEP2))):
        return "auxiliary_heat_reported"
    if snap.state != "running":
        return "not_running"
    if not isinstance(snap.mode, str) or snap.mode not in MODES:
        return "unsupported_mode"
    # This is not a claim that auxiliary heat was absent, or that the
    # entire run, thermal input, or COP sample qualified.
    return "running_supported_mode"


def _cop_basis(snap: DataSnapshot, p1p2_resolution: Mapping[str, Any] | None) -> str:
    if not _has_number(snap.cop, MAX_COP):
        return "no_valid_live_cop"
    if snap.cop_source == "espaltherma_heat_output":
        if p1p2_resolution is not None:
            powers = p1p2_resolution.get("bridge_power")
            heat = powers.get("heat_power") if isinstance(powers, Mapping) else None
            if (
                not isinstance(heat, Mapping)
                or heat.get("status") != "reported"
                or heat.get("provenance") != "bridge_calculated_flow_dt"
            ):
                return "bridge_thermal_path_unverified"
            if snap.electrical_power_source == "power_meter":
                return "bridge_calculated_heat_configured_meter"
            return "bridge_calculated_heat_electrical_unverified"
        return "device_heat_meter_power" if snap.electrical_power_source == "power_meter" else "device_heat_power_unverified"
    return _COP_TAGS.get(snap.cop_source, "unknown_provenance") if isinstance(snap.cop_source, str) else "unknown_provenance"


def status(
    snap: Any, *, now: float, p1p2_resolution: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Describe blockers, not training eligibility or a learned health verdict."""
    result: dict[str, Any] = {
        "status": "withheld",
        "commissioning": "no_independently_verified_healthy_window",
        "completed_cycle_evidence": "paired_measurement_coverage_and_context_unverified",
        "snapshot_preflight": None,
    }
    if isinstance(snap, DataSnapshot):
        result["snapshot_preflight"] = {
            "source_recency": _recency(snap, now),
            "operating_context": _operating_context(snap),
            "cop_basis": _cop_basis(snap, p1p2_resolution),
        }
    return result
