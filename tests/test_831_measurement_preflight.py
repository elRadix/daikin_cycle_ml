"""Read-only evidence gaps visible through the actual HA diagnostics export."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from time import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from custom_components.daikin_cycle_ml import diagnostics as diag
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.ml_measurement_diagnostics import measurement_preflight
from tests.test_diagnostics import _coord, _entry


def _snapshot(now: float, ids: tuple[str, ...]) -> DataSnapshot:
    return DataSnapshot(
        mode="heating", state="running", cop=4.0, cop_source="computed_power_meter",
        last_sample_ts=now, last_success_ts=now, source_entity_ids=ids,
    )


async def test_export_counts_all_bound_reports_and_never_qualifies_physics(hass, monkeypatch) -> None:
    now = time()
    primary, stale, unavailable, future = ("sensor.ready", "sensor.old", "sensor.empty", "sensor.future")
    with monkeypatch.context() as m:
        original = type(hass.states).get
        def get(machine, entity_id):
            age = {primary: 5, stale: 300, unavailable: 5, future: -300}.get(entity_id)
            if age is None:
                return original(machine, entity_id)
            return SimpleNamespace(
                state="unavailable" if entity_id == unavailable else "5",
                last_reported=datetime.fromtimestamp(now - age, timezone.utc),
            )

        m.setattr(type(hass.states), "get", get)
        first = await diag.async_get_config_entry_diagnostics(
            hass, _entry(coord=_coord(snap=_snapshot(now, (primary, stale, unavailable, future)))),
        )
        second = await diag.async_get_config_entry_diagnostics(
            hass, _entry(coord=_coord(snap=_snapshot(now, (primary,)))),
        )

    preflight = first["measurement_evidence"]
    assert preflight["ha_report_coverage"] == {
        "status": "incomplete_or_out_of_window",
        "bound_inputs": 4,
        "recent_reports": 1,
        "unavailable_inputs": 1,
        "stale_or_future_reports": 2,
    }
    assert second["measurement_evidence"]["ha_report_coverage"]["status"] == "recent_ha_reports_only"
    for payload in (first, second):
        evidence = payload["measurement_evidence"]
        assert evidence["paired_cop"]["status"] == evidence["active_room_heat"]["status"] == "withheld"
        assert "paired_meter_boundary_unverified" in evidence["paired_cop"]["blockers"]
        assert "delivery_interval_continuity_unverified" in evidence["active_room_heat"]["blockers"]
        assert "sensor." not in repr(evidence)


def test_absent_or_oversized_binding_is_withheld_without_state_lookups() -> None:
    states = Mock()
    now = time()
    assert measurement_preflight(None, states, now=now)["status"] == "no_snapshot"
    none = measurement_preflight(_snapshot(now, ()), states, now=now)
    assert none["ha_report_coverage"]["status"] == "no_bounded_source_binding"
    huge = measurement_preflight(_snapshot(now, ("sensor.synthetic",) * 65), states, now=now)
    assert huge["ha_report_coverage"]["status"] == "no_bounded_source_binding"
    states.get.assert_not_called()


def test_missing_receipt_and_source_restart_do_not_reuse_prior_state() -> None:
    now = time()
    fresh = SimpleNamespace(state="0", last_reported=datetime.fromtimestamp(now - 1, timezone.utc))
    scope = ("sensor.ready", "sensor.missing", "sensor.no_report")
    states = {"sensor.ready": fresh, "sensor.no_report": SimpleNamespace(state="0")}
    before = measurement_preflight(_snapshot(now, scope), states, now=now)
    assert before["ha_report_coverage"] == {
        "status": "incomplete_or_out_of_window", "bound_inputs": 3,
        "recent_reports": 1, "unavailable_inputs": 1, "stale_or_future_reports": 1,
    }
    restarted = replace(_snapshot(now, ("sensor.new_binding",)), last_success_ts=0, cop=None)
    after = measurement_preflight(restarted, states, now=now)
    assert after["ha_report_coverage"]["recent_reports"] == 0
    assert "not_reported" in after["active_room_heat"]["blockers"]
    assert "no_valid_live_cop" in after["paired_cop"]["blockers"]
    for malformed in (("sensor.ready", "sensor.ready"), ("",)):
        assert measurement_preflight(_snapshot(now, malformed), states, now=now)[
            "ha_report_coverage"
        ]["status"] == "no_bounded_source_binding"


@pytest.mark.parametrize(("changes", "code"), [
    ({"mode": "defrost"}, "defrost_reported"),
    ({"mode": "dhw"}, "not_space_heating"),
    ({"is_hybrid": True, "boiler_active": True}, "auxiliary_heat_reported"),
    ({"state": "idle"}, "not_running"),
    ({"missing_attrs": ["flow"]}, "normalized_inputs_missing"),
])
def test_known_exclusions_are_not_zero_or_qualified(changes, code):
    now = time()
    snap = replace(_snapshot(now, ()), **changes)
    for feature in ("paired_cop", "active_room_heat"):
        assert code in measurement_preflight(snap, Mock(), now=now)[feature]["blockers"]
