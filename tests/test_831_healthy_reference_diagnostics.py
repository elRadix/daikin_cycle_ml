"""The diagnostic preflight does not certify or train from a live snapshot."""
from __future__ import annotations

import json
from dataclasses import replace
from time import time
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import diagnostics as diag
from custom_components.daikin_cycle_ml.const import ATTR_BUH_STEP1, ATTR_BUH_STEP2, ATTR_DEFROST_OPERATION
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.healthy_reference_diagnostics import status
from tests.test_diagnostics import _coord, _entry

NOW = 1_767_225_600.0
SNAP = DataSnapshot(mode="heating", state="running", cop=4.0, cop_source="computed_power_meter",
                    last_sample_ts=NOW - 30, last_success_ts=NOW - 40)
PREFLIGHT = {
    "source_recency": "recent_source_report_only",
    "operating_context": "running_supported_mode",
    "cop_basis": "meter_power_thermal_path_unverified",
}


@pytest.mark.parametrize(("changes", "key", "expected"), [
    ({}, "cop_basis", "meter_power_thermal_path_unverified"),
    ({"last_success_ts": 0.0}, "source_recency", "not_reported"),
    ({"last_success_ts": 10**500}, "source_recency", "not_reported"),
    ({"last_sample_ts": None}, "source_recency", "stale_or_future"),
    ({"last_success_ts": float("inf")}, "source_recency", "not_reported"),
    ({"last_success_ts": NOW + 1}, "source_recency", "stale_or_future"),
    ({"last_success_ts": NOW - 121}, "source_recency", "stale_or_future"),
    ({"last_sample_ts": NOW - 121}, "source_recency", "stale_or_future"),
    ({"mode": "defrost"}, "operating_context", "defrost_reported"),
    ({"attrs": {ATTR_DEFROST_OPERATION: "ON"}}, "operating_context", "defrost_reported"),
    ({"attrs": {"Abtauung": "ON"}}, "operating_context", "defrost_reported"),
    ({"is_hybrid": True, "boiler_active": True}, "operating_context", "auxiliary_heat_reported"),
    ({"is_bivalent": True, "boiler_active": True}, "operating_context", "auxiliary_heat_reported"),
    ({"boiler_active": True}, "operating_context", "running_supported_mode"),
    ({"attrs": {ATTR_BUH_STEP1: "On"}}, "operating_context", "auxiliary_heat_reported"),
    ({"attrs": {ATTR_BUH_STEP2: "On"}}, "operating_context", "auxiliary_heat_reported"),
    ({"state": "idle"}, "operating_context", "not_running"),
    ({"mode": []}, "operating_context", "unsupported_mode"),
    ({"attrs": None}, "operating_context", "running_supported_mode"),
    ({"mode": "unknown"}, "operating_context", "unsupported_mode"),
    ({"cop": None}, "cop_basis", "no_valid_live_cop"),
    ({"cop": True}, "cop_basis", "no_valid_live_cop"),
    ({"cop": float("nan")}, "cop_basis", "no_valid_live_cop"),
    ({"cop": 120.0}, "cop_basis", "no_valid_live_cop"),
    ({"cop_source": "cop_sensor"}, "cop_basis", "external_cop_unverified"),
    ({"cop_source": "computed_espaltherma_v2_stats"}, "cop_basis", "device_power_thermal_path_unverified"),
    ({"cop_source": "computed_inverter_estimated_v1"}, "cop_basis", "estimated_inverter_power"),
    ({"cop_source": "espaltherma_heat_output", "electrical_power_source": "power_meter"}, "cop_basis",
     "device_heat_meter_power"),
    ({"cop_source": "espaltherma_heat_output", "electrical_power_source": "none"}, "cop_basis",
     "device_heat_power_unverified"),
    ({"cop_source": []}, "cop_basis", "unknown_provenance"),
    ({"attrs": {"temperature_trace": "🍀" * 100000}}, "cop_basis", "meter_power_thermal_path_unverified"),
    ({"cop_source": "meter-private-token" * 100}, "cop_basis", "unknown_provenance"),
])
def test_preflight_returns_only_bounded_evidence_codes(changes: dict[str, Any], key: str, expected: str) -> None:
    result = status(replace(SNAP, **changes), now=NOW)
    assert result == {
        "status": "withheld",
        "commissioning": "no_independently_verified_healthy_window",
        "completed_cycle_evidence": "paired_measurement_coverage_and_context_unverified",
        "snapshot_preflight": {**PREFLIGHT, key: expected},
    }
    assert len(json.dumps(result).encode()) < 400


async def test_export_is_entry_scoped_and_preserves_existing_redaction(hass) -> None:
    now = time()
    current = replace(SNAP, last_sample_ts=now, last_success_ts=now)
    entry_a = _entry(coord=_coord(snap=current))
    entry_b = _entry(coord=_coord(snap=replace(current, mode="defrost", cop_source="cop_sensor")))
    export_a = await diag.async_get_config_entry_diagnostics(hass, entry_a)
    export_b = await diag.async_get_config_entry_diagnostics(hass, entry_b)
    assert export_a["healthy_reference"]["snapshot_preflight"] == PREFLIGHT
    assert export_b["healthy_reference"]["snapshot_preflight"] == {
        **PREFLIGHT, "operating_context": "defrost_reported", "cop_basis": "external_cop_unverified",
    }
    assert export_a["meta"]["diagnostics_format"] == 2
    assert export_a["entry"]["options"]["notify_service"] == "**REDACTED**"
    assert export_a["database"]["path"] is None
    assert "baseline" in export_a


def test_preflight_absent_snapshot_preserves_withheld_state() -> None:
    assert status(None, now=NOW)["snapshot_preflight"] is None
    assert status(None, now=NOW)["status"] == "withheld"


@pytest.mark.parametrize("powers", [
    {},
    {"bridge_power": {"heat_power": []}},
    {"bridge_power": {"heat_power": {"status": "unavailable", "provenance": "bridge_calculated_flow_dt"}}},
    {"bridge_power": {"heat_power": {"status": "reported", "provenance": "unknown"}}},
])
def test_preflight_leaves_unverified_p1p2_heat_unknown(powers: dict[str, Any]) -> None:
    snap = replace(SNAP, cop_source="espaltherma_heat_output", electrical_power_source="power_meter")
    result = status(snap, now=NOW, p1p2_resolution=powers)
    assert result["status"] == "withheld"
    assert result["snapshot_preflight"]["cop_basis"] == "bridge_thermal_path_unverified"
