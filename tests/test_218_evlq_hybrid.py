"""Tests for Daikin Altherma R Hybrid (EVLQ series) — issue #218."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.daikin_cycle_ml.const import (
    MODEL_CHOICES,
    MODEL_EVLQ05CV3,
    MODEL_EVLQ08CV3,
    MODEL_FAMILIES,
    MODEL_LABELS,
    family_for_model,
    resolve_model_key,
)
from custom_components.daikin_cycle_ml.engine.attribute_compat import ALIAS_GROUPS
from custom_components.daikin_cycle_ml.engine.model_profiles import MODEL_PROFILES


def test_evlq_models_are_registered():
    for m in (MODEL_EVLQ05CV3, MODEL_EVLQ08CV3):
        assert m in MODEL_CHOICES, f"{m} missing from MODEL_CHOICES"
        assert m in MODEL_LABELS, f"{m} missing from MODEL_LABELS"
        assert m in MODEL_PROFILES, f"{m} missing from MODEL_PROFILES"


def test_evlq_family_registered():
    assert family_for_model(MODEL_EVLQ05CV3) == "evlq"
    assert family_for_model(MODEL_EVLQ08CV3) == "evlq"
    assert MODEL_FAMILIES["evlq"] == "Altherma R Hybrid"


def test_evlq_indoor_unit_aliases_resolve():
    # ESPAltherma may report the indoor unit name; aliases must map to the outdoor unit model
    assert resolve_model_key("ehyhbh05av32") == MODEL_EVLQ05CV3
    assert resolve_model_key("ehyhbh08av32") == MODEL_EVLQ08CV3
    assert resolve_model_key("ehyhbx08av3") == MODEL_EVLQ08CV3


def test_evlq_datasheets_loadable():
    path = (
        Path(__file__).parent.parent
        / "custom_components"
        / "daikin_cycle_ml"
        / "data"
        / "datasheets.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    for m in (MODEL_EVLQ05CV3, MODEL_EVLQ08CV3):
        assert m in data["models"], f"{m} missing from datasheets.json"
        entry = data["models"][m]
        assert entry["nom_cop"] > 0
        assert entry["kw"] > 0
        assert entry["lwt_min"] < entry["lwt_max"]
        assert entry["refrigerant"] == "R410A"
        assert entry["bivalent"] is True
        assert len(entry["points"]) >= 4
        # Verify all points are W35 reference
        for p in entry["points"]:
            assert p["t_lwc"] == 35


def test_evlq_attribute_aliases():
    assert (
        "Outlet Water Heat Exch. Temp. (R1T)"
        in ALIAS_GROUPS["Leaving water temp. before BUH (R1T)"]
    )
    assert "Outlet Water BUH Temp. (R2T)" in ALIAS_GROUPS["Leaving water temp. after BUH (R2T)"]
    assert "DHW tank temp (R5T)" in ALIAS_GROUPS["DHW tank temp. (R5T)"]


# ============================================================
# Hybrid data layer (thermal.py helpers)
# ============================================================

from custom_components.daikin_cycle_ml.engine.thermal import (
    boiler_active_from_attrs,
    boiler_efficiency_cop_from_attrs,
    dhw_tank_temp_from_attrs,
    hybrid_mode_from_attrs,
    safe_bool,
)


def test_safe_bool_all_forms():
    assert safe_bool(True) is True
    assert safe_bool(False) is False
    assert safe_bool("ON") is True
    assert safe_bool("off") is False
    assert safe_bool("True") is True
    assert safe_bool("yes") is True
    assert safe_bool("0") is False
    assert safe_bool(1) is True
    assert safe_bool(0) is False
    assert safe_bool(None) is False
    assert safe_bool("garbage") is False


def test_boiler_active_operation_demand():
    assert boiler_active_from_attrs({"Boiler Operation Demand": "ON"}) is True
    assert boiler_active_from_attrs({"Boiler Operation Demand": True}) is True
    assert boiler_active_from_attrs({"Boiler Operation Demand": "OFF"}) is False


def test_boiler_active_dhw_demand():
    assert boiler_active_from_attrs({"Boiler DHW Demand": "ON"}) is True
    assert boiler_active_from_attrs({"Boiler DHW Demand": True}) is True
    assert boiler_active_from_attrs({"Boiler DHW Demand": "OFF"}) is False


def test_boiler_active_absent_attrs():
    """Non-hybrid installations: no boiler attrs → False (safe default)."""
    assert boiler_active_from_attrs({}) is False
    assert boiler_active_from_attrs({"SomeOther": 1}) is False


def test_boiler_active_either_demand():
    """Either demand signal triggers boiler_active."""
    assert (
        boiler_active_from_attrs(
            {
                "Boiler Operation Demand": "OFF",
                "Boiler DHW Demand": "ON",
            }
        )
        is True
    )


def test_dhw_tank_temp_disconnected_sentinel():
    """-40.7 °C is the R5T 'disconnected' sentinel → must return None."""
    assert dhw_tank_temp_from_attrs({"DHW tank temp. (R5T)": -40.7}) is None
    assert dhw_tank_temp_from_attrs({"DHW tank temp. (R5T)": -25.0}) is None


def test_dhw_tank_temp_normal_values():
    assert dhw_tank_temp_from_attrs({"DHW tank temp. (R5T)": 52.0}) == 52.0
    assert dhw_tank_temp_from_attrs({"DHW tank temp. (R5T)": 0.0}) == 0.0
    assert dhw_tank_temp_from_attrs({"DHW tank temp. (R5T)": -15.0}) == -15.0


def test_dhw_tank_temp_absent():
    assert dhw_tank_temp_from_attrs({}) is None


def test_hybrid_mode_extraction():
    assert hybrid_mode_from_attrs({"Hybrid Op. Mode": "H/P only"}) == "H/P only"
    assert hybrid_mode_from_attrs({"Hybrid Op. Mode": "Hybrid"}) == "Hybrid"
    assert hybrid_mode_from_attrs({}) == ""


def test_boiler_efficiency_cop():
    assert boiler_efficiency_cop_from_attrs({"BE COP": 1.3}) == 1.3
    assert boiler_efficiency_cop_from_attrs({"BE COP": "1.5"}) is None  # str → None
    assert boiler_efficiency_cop_from_attrs({}) is None


# ============================================================
# Boiler guard in CycleDetector (issue #218)
# ============================================================

from custom_components.daikin_cycle_ml.engine.cycle_detector import (
    STATE_IDLE,
    STATE_RUNNING,
    CycleDetector,
)


def _base_attrs(rps: float = 0.0) -> dict:
    """Minimal attrs dict for CycleDetector.update()."""
    return {
        "INV frequency (rps)": rps,
        "I/U operation mode": "Heating",
        "Water pump operation": "ON",
        "Leaving water temp. before BUH (R1T)": 30.0,
        "Inlet water temp.(R4T)": 25.0,
        "Outdoor air temp.(R1T)": 10.0,
        "BUH Step1": False,
        "BUH Step2": False,
        "Defrost Operation": False,
        "Flow sensor (l/min)": 12.0,
    }


def test_boiler_guard_idle_skips_cycle_open():
    """boiler_active=True, compressor off, IDLE → no cycle opens."""
    d = CycleDetector({})
    assert d.state == STATE_IDLE
    rec = d.update(_base_attrs(rps=0.0), now=1000.0, power_w=None, boiler_active=True)
    assert rec is None
    assert d.state == STATE_IDLE


def test_boiler_guard_running_force_closes():
    """boiler_active=True, compressor off, RUNNING → cycle force-closes."""
    d = CycleDetector({})
    # Open a real cycle first
    d.update(_base_attrs(rps=30.0), now=1000.0, power_w=2000.0)
    assert d.state == STATE_RUNNING
    # Now boiler kicks in, HP compressor off
    rec = d.update(_base_attrs(rps=0.0), now=1200.0, power_w=0.0, boiler_active=True)
    assert rec is not None
    assert rec["boiler_contribution_samples"] == 0
    assert d.state == STATE_IDLE


def test_boiler_contribution_tracked_in_idle_open():
    """When HP + boiler co-fire during IDLE→RUNNING, sample is counted."""
    d = CycleDetector({})
    rec = d.update(_base_attrs(rps=30.0), now=1000.0, power_w=2000.0, boiler_active=True)
    # No record yet (still running)
    assert rec is None
    assert d.state == STATE_RUNNING


def test_boiler_contribution_counted_in_record():
    """Co-fire samples appear in the closed record."""
    d = CycleDetector({})
    # Open with co-fire
    d.update(_base_attrs(rps=30.0), now=1000.0, power_w=2000.0, boiler_active=True)
    # Continue with co-fire
    d.update(_base_attrs(rps=32.0), now=1060.0, power_w=2100.0, boiler_active=True)
    # Close HP cycle by turning compressor off WITHOUT boiler (so no force-close)
    rec = d.update(_base_attrs(rps=0.0), now=1120.0, power_w=0.0, boiler_active=False)
    # Record may be None if pump=ON keeps IDLE; force a longer idle instead
    if rec is None:
        # send a close by pump off (which triggers _close in idle? Let's just verify state)
        rec = d.update(
            {**_base_attrs(rps=0.0), "Water pump operation": "OFF"},
            now=1180.0,
            power_w=0.0,
            boiler_active=False,
        )
    assert rec is not None
    assert rec["boiler_contribution_samples"] >= 2


def test_boiler_samples_persist_in_to_dict():
    """_boiler_samples round-trips via to_dict/restore_from_dict."""
    d = CycleDetector({})
    d.update(_base_attrs(rps=30.0), now=1000.0, power_w=2000.0, boiler_active=True)
    d.update(_base_attrs(rps=32.0), now=1060.0, power_w=2100.0, boiler_active=True)
    payload = d.to_dict()
    assert payload["boiler_samples"] == 2

    d2 = CycleDetector({})
    d2.restore_from_dict(payload, now=1070.0)
    # After restore, another co-fire should increment from 2 → 3
    d2.update(_base_attrs(rps=33.0), now=1080.0, power_w=2100.0, boiler_active=True)
    payload2 = d2.to_dict()
    assert payload2["boiler_samples"] == 3


def test_boiler_samples_restore_invalid_payload():
    """Invalid boiler_samples type → silently defaults to 0."""
    d = CycleDetector({})
    payload = d.to_dict()
    # Not running → empty dict, populate manually
    payload = {
        "state": "running",
        "start_ts": 1000.0,
        "mode": "heating",
        "rps_samples": [],
        "dt_samples": [],
        "outdoor_samples": [],
        "buh_used": False,
        "defrost_used": False,
        "thermal_kw_samples": [],
        "pending_mode": None,
        "pending_mode_since": 0.0,
        "boiler_samples": "not_an_int",
    }
    d.restore_from_dict(payload, now=1010.0)
    assert d.to_dict()["boiler_samples"] == 0


# ============================================================
# Block 3A: Sensors + Binary sensors + Diagnostics
# ============================================================


def test_boiler_binary_sensor_defs_exist():
    """Both boiler binary sensors must be registered."""
    from custom_components.daikin_cycle_ml.binary_sensor import BINARY_SENSOR_DEFS

    keys = {d["key"] for d in BINARY_SENSOR_DEFS}
    assert "boiler_operation_demand" in keys
    assert "boiler_dhw_demand" in keys


def test_boiler_binary_sensor_operation_demand():
    """boiler_operation_demand reflects snap.boiler_active."""
    from custom_components.daikin_cycle_ml.binary_sensor import BINARY_SENSOR_DEFS
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot

    d = next(x for x in BINARY_SENSOR_DEFS if x["key"] == "boiler_operation_demand")
    assert d["state_fn"](DataSnapshot(boiler_active=True, is_hybrid=True), None) is True
    assert d["state_fn"](DataSnapshot(boiler_active=False, is_hybrid=True), None) is False


def test_boiler_binary_sensor_dhw_demand():
    """boiler_dhw_demand reflects snap.boiler_dhw_active."""
    from custom_components.daikin_cycle_ml.binary_sensor import BINARY_SENSOR_DEFS
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot

    d = next(x for x in BINARY_SENSOR_DEFS if x["key"] == "boiler_dhw_demand")
    assert d["state_fn"](DataSnapshot(boiler_dhw_active=True, is_hybrid=True), None) is True
    assert d["state_fn"](DataSnapshot(boiler_dhw_active=False, is_hybrid=True), None) is False


def test_hybrid_mode_sensor_enum():
    """hybrid_mode returns value or 'unknown', exposes valid options."""
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
    from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS

    d = next(x for x in SENSOR_DEFS if x["key"] == "hybrid_mode")
    assert d["value_fn"](DataSnapshot(hybrid_mode="H/P only", is_hybrid=True), None) == "H/P only"
    assert d["value_fn"](DataSnapshot(hybrid_mode="Hybrid", is_hybrid=True), None) == "Hybrid"
    assert d["value_fn"](DataSnapshot(hybrid_mode="", is_hybrid=True), None) == "unknown"
    for opt in ("H/P only", "Hybrid", "Boiler only", "unknown"):
        assert opt in d["options"]


def test_boiler_efficiency_cop_sensor():
    """boiler_efficiency_cop returns value or None."""
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
    from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS

    d = next(x for x in SENSOR_DEFS if x["key"] == "boiler_efficiency_cop")
    assert d["value_fn"](DataSnapshot(boiler_efficiency_cop=1.3, is_hybrid=True), None) == 1.3
    assert d["value_fn"](DataSnapshot(boiler_efficiency_cop=None, is_hybrid=True), None) is None
    assert (
        d["attr_fn"](DataSnapshot(boiler_efficiency_cop=1.3, is_hybrid=True), None)["info_only"]
        is True
    )


def test_diagnostics_includes_hybrid_fields():
    """Diagnostics dump contains all 5 hybrid fields."""
    from pathlib import Path

    src = Path("custom_components/daikin_cycle_ml/diagnostics.py").read_text()
    for field in (
        "boiler_active",
        "boiler_dhw_active",
        "hybrid_mode",
        "boiler_efficiency_cop",
        "inv_freq_secondary",
    ):
        assert f'"{field}"' in src, f"missing {field} in diagnostics"


# ============================================================
# Block 3B.1 — Hybrid warning in async_step_attributes
# ============================================================

from custom_components.daikin_cycle_ml.config_flow import (
    _hybrid_attrs_present,
    _is_hybrid_model,
)


def test_is_hybrid_model_evlq():
    """EVLQ models are detected as hybrid."""
    assert _is_hybrid_model("evlq05cv3") is True
    assert _is_hybrid_model("evlq08cv3") is True


def test_is_hybrid_model_non_hybrid():
    """Non-EVLQ models are not hybrid."""
    assert _is_hybrid_model("epra08eav3") is False
    assert _is_hybrid_model("edla09d3v3") is False
    assert _is_hybrid_model("basisprofiel") is False
    assert _is_hybrid_model("") is False


def test_hybrid_attrs_present_both():
    """Boiler Operation Demand alone is enough."""
    assert _hybrid_attrs_present({"Boiler Operation Demand": "OFF"}) is True


def test_hybrid_attrs_present_dhw_only():
    """Boiler DHW Demand alone is enough."""
    assert _hybrid_attrs_present({"Boiler DHW Demand": "OFF"}) is True


def test_hybrid_attrs_present_absent():
    """Neither attribute present → False."""
    assert _hybrid_attrs_present({}) is False
    assert _hybrid_attrs_present({"INV frequency (rps)": 30.0}) is False


# ============================================================
# Block 3B.1b — async_step_attributes hybrid_hint branch
# ============================================================

import asyncio
from unittest.mock import MagicMock

from custom_components.daikin_cycle_ml import config_flow as _cf


def _hybrid_wizard(src):
    """Helper: minimal DaikinCycleMLConfigFlow with mocked hass."""
    h = MagicMock()
    h.states = MagicMock()
    h.states.get = MagicMock(return_value=src)
    h.config_entries = MagicMock()
    h.services = MagicMock()
    h.services.async_services = MagicMock(return_value={})
    flow = _cf.DaikinCycleMLConfigFlow()
    flow.hass = h
    flow._data = {"source_sensor": "sensor.x", "model": "evlq08cv3"}
    flow._options = {}
    flow._reconfigure_entry = None
    return flow


def test_attributes_hybrid_warning_when_boiler_attrs_missing():
    """Hybrid model + no boiler attrs → hybrid_hint is set."""
    src = MagicMock()
    src.attributes = {
        "INV frequency (rps)": 30.0,
        "Operation Mode": "Heating",
        # deliberately NO Boiler Operation Demand / Boiler DHW Demand
    }
    flow = _hybrid_wizard(src)
    r = asyncio.run(flow.async_step_attributes())
    assert r["type"] == "form"
    assert r["step_id"] == "attributes"
    assert "Hybrid model detected" in r["description_placeholders"]["hybrid_hint"]


def test_attributes_hybrid_no_warning_when_boiler_attrs_present():
    """Hybrid model + boiler attrs present → hybrid_hint is empty."""
    src = MagicMock()
    src.attributes = {
        "INV frequency (rps)": 30.0,
        "Boiler Operation Demand": "OFF",
    }
    flow = _hybrid_wizard(src)
    r = asyncio.run(flow.async_step_attributes())
    assert r["type"] == "form"
    assert r["description_placeholders"]["hybrid_hint"] == ""


def test_attributes_non_hybrid_no_hint():
    """Non-hybrid model → hybrid_hint always empty."""
    src = MagicMock()
    src.attributes = {"INV frequency (rps)": 30.0}
    h = MagicMock()
    h.states = MagicMock()
    h.states.get = MagicMock(return_value=src)
    h.config_entries = MagicMock()
    h.services = MagicMock()
    h.services.async_services = MagicMock(return_value={})
    flow = _cf.DaikinCycleMLConfigFlow()
    flow.hass = h
    flow._data = {"source_sensor": "sensor.x", "model": "epra08eav3"}
    flow._options = {}
    flow._reconfigure_entry = None
    r = asyncio.run(flow.async_step_attributes())
    assert r["type"] == "form"
    assert r["description_placeholders"]["hybrid_hint"] == ""


# ============================================================
# Block 3B.2 — Reconfigure HP↔Hybrid transition detection
# ============================================================


def _reconfig_wizard(current_model, new_model, src_attrs=None):
    """Helper: minimal flow for reconfigure_basic."""
    if src_attrs is None:
        from custom_components.daikin_cycle_ml.const import REQUIRED_ATTRIBUTES

        src_attrs = dict.fromkeys(REQUIRED_ATTRIBUTES, 0)

    src = MagicMock()
    src.state = "ok"
    src.attributes = src_attrs
    src.last_changed = None
    src.last_updated = None

    entry = MagicMock()
    entry.data = {"model": current_model, "source_sensor": "sensor.x"}
    entry.options = {}

    h = MagicMock()
    h.states = MagicMock()
    h.states.get = MagicMock(return_value=src)
    h.config_entries = MagicMock()
    h.services = MagicMock()
    h.services.async_services = MagicMock(return_value={})

    flow = _cf.DaikinCycleMLConfigFlow()
    flow.hass = h
    flow._data = {}
    flow._options = {}
    flow._reconfigure_entry = entry
    flow.context = {"source": "reconfigure", "entry_id": entry.entry_id}
    flow._get_reconfigure_entry = lambda: entry  # type: ignore[assignment]
    return flow, entry


def test_reconfigure_hp_to_hybrid_reason():
    """HP→Hybrid transition emits reconfigure_hybrid_change reason."""
    flow, _ = _reconfig_wizard("epra08eav3", "evlq08cv3")
    r = asyncio.run(
        flow.async_step_reconfigure_basic(
            user_input={
                "source_sensor": "sensor.x",
                "model": "evlq08cv3",
            }
        )
    )
    assert r["type"] == "abort"
    assert r["reason"] == "reconfigure_hybrid_change"


def test_reconfigure_hybrid_to_hp_reason():
    """Hybrid→HP transition emits reconfigure_hybrid_change reason."""
    flow, _ = _reconfig_wizard("evlq08cv3", "epra08eav3")
    r = asyncio.run(
        flow.async_step_reconfigure_basic(
            user_input={
                "source_sensor": "sensor.x",
                "model": "epra08eav3",
            }
        )
    )
    assert r["type"] == "abort"
    assert r["reason"] == "reconfigure_hybrid_change"


def test_reconfigure_hp_to_hp_reason_unchanged():
    """HP→HP change emits reconfigure_successful reason."""
    flow, _ = _reconfig_wizard("epra08eav3", "edla09d3v3")
    r = asyncio.run(
        flow.async_step_reconfigure_basic(
            user_input={
                "source_sensor": "sensor.x",
                "model": "edla09d3v3",
            }
        )
    )
    assert r["type"] == "abort"
    assert r["reason"] == "reconfigure_successful"


def test_reconfigure_hybrid_to_hybrid_reason_unchanged():
    """Hybrid→Hybrid change emits reconfigure_successful reason."""
    flow, _ = _reconfig_wizard("evlq05cv3", "evlq08cv3")
    r = asyncio.run(
        flow.async_step_reconfigure_basic(
            user_input={
                "source_sensor": "sensor.x",
                "model": "evlq08cv3",
            }
        )
    )
    assert r["type"] == "abort"
    assert r["reason"] == "reconfigure_successful"


def test_reconfigure_source_only_no_model_change():
    """Source-only change (no model change) emits reconfigure_successful."""
    flow, _ = _reconfig_wizard("epra08eav3", "epra08eav3")
    r = asyncio.run(
        flow.async_step_reconfigure_basic(
            user_input={
                "source_sensor": "sensor.x",
                "model": "epra08eav3",
            }
        )
    )
    assert r["type"] == "abort"
    assert r["reason"] == "reconfigure_successful"


# ============================================================
# Block 3C.1 — COP sample filter (boiler-only skip)
# ============================================================

from unittest.mock import AsyncMock
from unittest.mock import MagicMock as _MM

import pytest


def _cop_coord(state: str, boiler_active: bool):
    """Minimal coordinator for _maybe_collect_cop_sample test."""
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot

    c = _MM()
    c.db = _MM()
    c.db.async_get_max_cop_sample_ts = AsyncMock(return_value=None)
    c.db.async_insert_cop_sample = AsyncMock(return_value=True)
    c._cop_sample_seed_done = True
    c._last_cop_sample_ts = 0.0
    c.cop_sensor_entity = None
    c._resolve_cop_sample_mode = _MM(return_value="heating")
    c.adaptive = _MM()
    c.adaptive.suggest = _MM(return_value={})

    snap = DataSnapshot()
    snap.is_hybrid = True  # v1.17.2: boiler_* gated on is_hybrid
    snap.cop = 4.5
    snap.state = state
    snap.boiler_active = boiler_active
    snap.attrs = {
        # This fixture models a known active/inactive boiler, not a missing
        # report. Supply explicit observations for its two demand roles.
        "Boiler Operation Demand": boiler_active,
        "Boiler DHW Demand": False,
        "Operation Mode": "Heating",
        "Outdoor air temp.(R1T)": 10.0,
        "Flow sensor (l/min)": 15.0,
        "Inlet water temp.(R4T)": 25.0,
        "Leaving water temp. before BUH (R1T)": 30.0,
    }
    c.data = snap
    return c


@pytest.mark.asyncio
async def test_cop_sample_skipped_when_boiler_only():
    """Boiler active + HP idle → no COP sample written."""
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator

    c = _cop_coord(state="idle", boiler_active=True)
    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=10000.0)
    c.db.async_insert_cop_sample.assert_not_called()


@pytest.mark.asyncio
async def test_cop_sample_written_when_hp_running_no_boiler():
    """HP running, no boiler → COP sample written (baseline)."""
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator

    c = _cop_coord(state="running", boiler_active=False)
    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=10000.0)
    c.db.async_insert_cop_sample.assert_called_once()


@pytest.mark.asyncio
async def test_cop_sample_written_when_hp_running_with_boiler():
    """HP running + boiler active (co-fire) → sample still written."""
    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator

    c = _cop_coord(state="running", boiler_active=True)
    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=10000.0)
    c.db.async_insert_cop_sample.assert_called_once()


# ============================================================
# Block 2 (all-in) — DB v21 + alert suppress
# ============================================================


def test_evaluate_alerts_boiler_suppress():
    """Boiler-only suppresses HP-cycle alerts."""
    from custom_components.daikin_cycle_ml.engine.notification_engine import evaluate_alerts

    alerts = evaluate_alerts(
        binary_states={"short_run": True, "pendulum_hourly": True},
        options={},
        now=1000.0,
        boiler_active=True,
        hp_running=False,
    )
    types = {a.alert_type for a in alerts}
    assert "short_run" not in types
    assert "pendulum_hourly" not in types


def test_evaluate_alerts_hp_running_not_suppressed():
    """HP running overrides boiler suppress (co-fire)."""
    from custom_components.daikin_cycle_ml.engine.notification_engine import evaluate_alerts

    alerts = evaluate_alerts(
        binary_states={"short_run": True},
        options={},
        now=1000.0,
        boiler_active=True,
        hp_running=True,
    )
    types = {a.alert_type for a in alerts}
    assert "short_run" in types


def test_evaluate_alerts_no_boiler_no_suppress():
    """No boiler → all alerts pass through."""
    from custom_components.daikin_cycle_ml.engine.notification_engine import evaluate_alerts

    alerts = evaluate_alerts(
        binary_states={"short_run": True, "pendulum_hourly": True},
        options={},
        now=1000.0,
        boiler_active=False,
        hp_running=False,
    )
    types = {a.alert_type for a in alerts}
    assert "short_run" in types
    assert "pendulum_hourly" in types


def test_evaluate_alerts_non_suppressed_type_passes():
    """Non-HP-cycle alerts pass through even with boiler."""
    from custom_components.daikin_cycle_ml.engine.notification_engine import evaluate_alerts

    alerts = evaluate_alerts(
        binary_states={"dhw_pendulum": True},
        options={},
        now=1000.0,
        boiler_active=True,
        hp_running=False,
    )
    types = {a.alert_type for a in alerts}
    assert "dhw_pendulum" in types


# ============================================================
# Block 3D — v21 migration coverage
# ============================================================


@pytest.mark.asyncio
async def test_migrate_to_v21_adds_column(tmp_path):
    """v21 adds boiler_contribution_samples when missing."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "v21test.db")
    await db.async_open()
    await db.async_initialize()
    conn = db._require()

    # Drop the column to simulate pre-v21 schema
    try:
        await conn.execute("ALTER TABLE cycles DROP COLUMN boiler_contribution_samples")
        await conn.commit()
    except Exception as exc:
        await db.async_close()
        pytest.skip(f"SQLite cannot DROP COLUMN: {exc}")

    result = await db.async_migrate_to_v21()
    assert result.get("completed") is True
    assert "boiler_contribution_samples" in result.get("columns_added", [])

    # Verify column exists post-migration
    cur = await conn.execute("PRAGMA table_info(cycles)")
    cols = {row[1] for row in await cur.fetchall()}
    await cur.close()
    assert "boiler_contribution_samples" in cols

    await db.async_close()


@pytest.mark.asyncio
async def test_migrate_to_v21_idempotent(tmp_path):
    """v21 is idempotent via completion marker."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "v21idem.db")
    await db.async_open()
    await db.async_initialize()

    # First run: column already exists (from schema.sql) → no-op, marker set
    first = await db.async_migrate_to_v21()
    assert first.get("completed") is True

    # Second run: marker prevents rerun
    second = await db.async_migrate_to_v21()
    assert second.get("skipped") == 1

    await db.async_close()


# ============================================================
# Block 3C.1 — coordinator edge: data_obj=None path
# ============================================================


@pytest.mark.asyncio
async def test_cop_sample_with_none_data_obj():
    """_maybe_collect_cop_sample with data=None uses getattr defaults."""
    from unittest.mock import AsyncMock as _AM
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator

    c = _M()
    c.db = _M()
    c.db.async_get_max_cop_sample_ts = _AM(return_value=None)
    c.db.async_insert_cop_sample = _AM(return_value=True)
    c._cop_sample_seed_done = True
    c._last_cop_sample_ts = 0.0
    c.cop_sensor_entity = "sensor.x"
    c._resolve_cop_sample_mode = _M(return_value="heating")
    c.adaptive = _M()
    c.adaptive.suggest = _M(return_value={})

    st = _M()
    st.state = "4.5"
    st.attributes = {}
    c.hass = _M()
    c.hass.states = _M()
    c.hass.states.get = _M(return_value=st)

    # data_obj = None: exercises getattr(None, 'boiler_active', False) paths
    c.data = None

    # Should not crash; sample may or may not be inserted depending on parser
    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=10000.0)


# ============================================================
# Coverage: coordinator lines 2853 + 2874->exit
# ============================================================


@pytest.mark.asyncio
async def test_cop_sample_invalid_parse_returns_early(monkeypatch):
    """Line 2853: parse returns None → return before INSERT."""
    from unittest.mock import AsyncMock as _AM
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
        DataSnapshot,
    )
    from custom_components.daikin_cycle_ml.engine import cop_analyzer as _ca

    monkeypatch.setattr(_ca, "parse_global_cop_attrs", lambda _m: None)

    c = _M()
    c.db = _M()
    c.db.async_get_max_cop_sample_ts = _AM(return_value=None)
    c.db.async_insert_cop_sample = _AM(return_value=True)
    c._cop_sample_seed_done = True
    c._last_cop_sample_ts = 0.0
    c.cop_sensor_entity = "sensor.x"
    c._resolve_cop_sample_mode = _M(return_value="heating")

    st = _M()
    st.state = "4.5"
    st.attributes = {}
    c.hass = _M()
    c.hass.states = _M()
    c.hass.states.get = _M(return_value=st)

    snap = DataSnapshot()
    snap.cop = 4.5
    snap.state = "running"
    snap.boiler_active = False
    snap.attrs = {}
    c.data = snap

    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=10000.0)
    c.db.async_insert_cop_sample.assert_not_called()


@pytest.mark.asyncio
async def test_cop_sample_insert_returns_false_branch():
    """Line 2874->exit: insert returns False → _last_cop_sample_ts unchanged."""
    from unittest.mock import AsyncMock as _AM
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
        DataSnapshot,
    )

    c = _M()
    c.db = _M()
    c.db.async_get_max_cop_sample_ts = _AM(return_value=None)
    c.db.async_insert_cop_sample = _AM(return_value=False)
    c._cop_sample_seed_done = True
    c._last_cop_sample_ts = 0.0
    c.cop_sensor_entity = None
    c._resolve_cop_sample_mode = _M(return_value="heating")

    snap = DataSnapshot()
    snap.cop = 4.5
    snap.state = "running"
    snap.boiler_active = False
    snap.attrs = {
        "Operation Mode": "Heating",
        "Outdoor air temp.(R1T)": 10.0,
        "Flow sensor (l/min)": 15.0,
        "Inlet water temp.(R4T)": 25.0,
        "Leaving water temp. before BUH (R1T)": 30.0,
    }
    c.data = snap

    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=10000.0)
    assert c._last_cop_sample_ts == 0.0


# ============================================================
# Block B — engineered COP separation (v22 boiler_active)
# ============================================================


@pytest.mark.asyncio
async def test_migrate_to_v22_self_heals_dropped_column(tmp_path):
    """v22 delegates to async_ensure which restores boiler_active if dropped.

    On main (a1831c0), the predecessor test (test_migrate_to_v22_adds_column)
    SILENTLY SKIPPED because schema.sql did not include boiler_active, so
    ALTER TABLE ... DROP COLUMN failed with "no such column". It also
    asserted on result["columns_added"], a key that async_migrate_to_v22
    never returns (only v21 does). Result: dead test, 0 coverage
    contribution, never actually tested v22 self-heal.

    After schema.sql fix (B2, this commit), the column exists post-init,
    DROP succeeds, and this test genuinely exercises v22 -> async_ensure
    PRAGMA+ALTER self-heal path.
    """
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "v22test.db")
    await db.async_open()
    await db.async_initialize()

    conn = db._require()
    try:
        await conn.execute("ALTER TABLE cop_samples DROP COLUMN boiler_active")
        await conn.commit()
    except Exception as exc:
        await db.async_close()
        pytest.skip(f"SQLite cannot DROP COLUMN: {exc}")

    cur = await conn.execute("PRAGMA table_info(cop_samples)")
    cols = {row[1] for row in await cur.fetchall()}
    await cur.close()
    assert "boiler_active" not in cols, "DROP COLUMN failed silently"

    result = await db.async_migrate_to_v22()
    assert result.get("completed") is True
    # v22 delegates to async_ensure; contract: no columns_added key
    assert "columns_added" not in result

    cur = await conn.execute("PRAGMA table_info(cop_samples)")
    cols = {row[1] for row in await cur.fetchall()}
    await cur.close()
    assert "boiler_active" in cols, "v22 failed to restore dropped column"
    await db.async_close()


@pytest.mark.asyncio
async def test_migrate_to_v22_idempotent(tmp_path):
    """v22 is idempotent via marker."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "v22idem.db")
    await db.async_open()
    await db.async_initialize()
    first = await db.async_migrate_to_v22()
    assert first.get("completed") is True
    second = await db.async_migrate_to_v22()
    assert second.get("skipped") == 1
    await db.async_close()


@pytest.mark.asyncio
async def test_cop_sample_co_fire_saved_with_flag():
    """Co-fire sample saved with boiler_active=1."""
    from unittest.mock import AsyncMock as _AM
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
        DataSnapshot,
    )

    c = _M()
    c.db = _M()
    c.db.async_get_max_cop_sample_ts = _AM(return_value=None)
    c.db.async_insert_cop_sample = _AM(return_value=True)
    c._cop_sample_seed_done = True
    c._last_cop_sample_ts = 0.0
    c.cop_sensor_entity = None
    c._resolve_cop_sample_mode = _M(return_value="heating")

    snap = DataSnapshot()
    snap.is_hybrid = True  # v1.17.2: boiler_* gated on is_hybrid
    snap.cop = 4.5
    snap.state = "running"
    snap.boiler_active = True  # co-fire
    snap.attrs = {
        "Operation Mode": "Heating",
        "Outdoor air temp.(R1T)": 10.0,
        "Flow sensor (l/min)": 15.0,
        "Inlet water temp.(R4T)": 25.0,
        "Leaving water temp. before BUH (R1T)": 30.0,
    }
    c.data = snap

    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=10000.0)
    c.db.async_insert_cop_sample.assert_called_once()
    row = c.db.async_insert_cop_sample.call_args[0][0]
    assert row.get("boiler_active") == 1


@pytest.mark.asyncio
async def test_cop_sample_pure_hp_has_flag_zero():
    """Pure HP sample has boiler_active=0."""
    from unittest.mock import AsyncMock as _AM
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
        DataSnapshot,
    )

    c = _M()
    c.db = _M()
    c.db.async_get_max_cop_sample_ts = _AM(return_value=None)
    c.db.async_insert_cop_sample = _AM(return_value=True)
    c._cop_sample_seed_done = True
    c._last_cop_sample_ts = 0.0
    c.cop_sensor_entity = None
    c._resolve_cop_sample_mode = _M(return_value="heating")

    snap = DataSnapshot()
    snap.cop = 4.5
    snap.state = "running"
    snap.boiler_active = False
    snap.attrs = {
        "Operation Mode": "Heating",
        "Outdoor air temp.(R1T)": 10.0,
        "Flow sensor (l/min)": 15.0,
        "Inlet water temp.(R4T)": 25.0,
        "Leaving water temp. before BUH (R1T)": 30.0,
    }
    c.data = snap

    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=10000.0)
    row = c.db.async_insert_cop_sample.call_args[0][0]
    assert row.get("boiler_active") == 0


# ============================================================
# Non-hybrid isolation: sensors return None, no boiler_pct field
# ============================================================


def test_boiler_sensors_none_for_non_hybrid_snapshot():
    """Non-hybrid snapshot → boiler sensors return None (unavailable)."""
    from custom_components.daikin_cycle_ml.binary_sensor import BINARY_SENSOR_DEFS
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot

    snap = DataSnapshot(is_hybrid=False, boiler_active=True, boiler_dhw_active=True)
    for key in ("boiler_operation_demand", "boiler_dhw_demand"):
        d = next(x for x in BINARY_SENSOR_DEFS if x["key"] == key)
        assert d["state_fn"](snap, None) is None


def test_boiler_sensors_return_state_for_hybrid_snapshot():
    """Hybrid snapshot → boiler sensors return actual state."""
    from custom_components.daikin_cycle_ml.binary_sensor import BINARY_SENSOR_DEFS
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot

    snap = DataSnapshot(is_hybrid=True, boiler_active=True, boiler_dhw_active=False)
    for key, expected in (("boiler_operation_demand", True), ("boiler_dhw_demand", False)):
        d = next(x for x in BINARY_SENSOR_DEFS if x["key"] == key)
        assert d["state_fn"](snap, None) is expected


def test_hybrid_mode_sensor_none_for_non_hybrid():
    """Non-hybrid → hybrid_mode sensor returns None."""
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
    from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS

    snap = DataSnapshot(is_hybrid=False, hybrid_mode="H/P only")
    d = next(x for x in SENSOR_DEFS if x["key"] == "hybrid_mode")
    assert d["value_fn"](snap, None) is None


def test_boiler_contribution_pct_none_for_non_hybrid():
    """Non-hybrid → boiler_contribution_today_pct returns None."""
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
    from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS

    snap = DataSnapshot(
        is_hybrid=False,
        cop_today={"cop": 4.5, "boiler_pct": 50.0},
    )
    d = next(x for x in SENSOR_DEFS if x["key"] == "boiler_contribution_today_pct")
    assert d["value_fn"](snap, None) is None


def test_is_hybrid_install_helper():
    """_is_hybrid_install() returns True for EVLQ models."""
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator

    c = _M()
    c.entry = _M()
    c.entry.data = {"model": "evlq08cv3"}
    assert DaikinCycleMLCoordinator._is_hybrid_install(c) is True

    c.entry.data = {"model": "epra08eav3"}
    assert DaikinCycleMLCoordinator._is_hybrid_install(c) is False

    c.entry = None
    assert DaikinCycleMLCoordinator._is_hybrid_install(c) is False


# ============================================================
# Coverage: _is_hybrid_install + hybrid boiler_pct path + self-healing
# ============================================================


def test_is_hybrid_install_exception_branch(monkeypatch):
    """_is_hybrid_install catches exception from family_for_model."""
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator

    # Monkeypatch family_for_model import path
    def _raise(*a, **kw):
        raise RuntimeError("simulated")

    monkeypatch.setattr("custom_components.daikin_cycle_ml.const.family_for_model", _raise)

    c = _M()
    c.entry = _M()
    c.entry.data = {"model": "evlq08cv3"}
    # exception in try → returns False
    assert DaikinCycleMLCoordinator._is_hybrid_install(c) is False


@pytest.mark.asyncio
async def test_refresh_cop_today_hybrid_with_boiler_pct():
    """Hybrid snapshot: _build adds boiler_pct to cop_today."""
    import time as _time
    from unittest.mock import AsyncMock as _AM
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
    )

    lt = _time.localtime()
    today_start = _time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    ts = today_start + 3600

    # 2 pure HP + 2 co-fire samples
    rows = [
        {"ts": ts, "cop": 4.0, "mode": "heating", "boiler_active": 0},
        {"ts": ts + 1, "cop": 4.5, "mode": "heating", "boiler_active": 0},
        {"ts": ts + 2, "cop": 6.0, "mode": "heating", "boiler_active": 1},
        {"ts": ts + 3, "cop": 6.5, "mode": "heating", "boiler_active": 1},
    ]

    c = _M()
    c.entry = _M()
    c.entry.data = {"model": "evlq08cv3"}
    c.db = _M()
    c.db.async_fetch_cop_samples = _AM(return_value=rows)
    c._cop_today_cache = {}
    c._cop_today_heating_cache = {}

    await DaikinCycleMLCoordinator._refresh_cop_today(c, ts + 10)

    heating = c._cop_today_heating_cache
    # 2 pure HP samples → cop = 4.25
    assert heating.get("cop") == 4.25
    assert heating.get("samples_today") == 2
    # 50% of samples were co-fire
    assert heating.get("boiler_pct") == 50.0


@pytest.mark.asyncio
async def test_refresh_cop_today_all_boiler_only_hybrid():
    """Hybrid: all co-fire (no pure HP) → boiler_pct only, no cop."""
    import time as _time
    from unittest.mock import AsyncMock as _AM
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
    )

    lt = _time.localtime()
    today_start = _time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    ts = today_start + 3600
    rows = [
        {"ts": ts, "cop": 6.0, "mode": "heating", "boiler_active": 1},
    ]

    c = _M()
    c.entry = _M()
    c.entry.data = {"model": "evlq08cv3"}
    c.db = _M()
    c.db.async_fetch_cop_samples = _AM(return_value=rows)
    c._cop_today_cache = {}
    c._cop_today_heating_cache = {}

    await DaikinCycleMLCoordinator._refresh_cop_today(c, ts + 10)
    heating = c._cop_today_heating_cache
    assert "cop" not in heating
    assert heating.get("boiler_pct") == 100.0


@pytest.mark.asyncio
async def test_ensure_cop_samples_table_self_heals_missing_column(tmp_path):
    """async_ensure_cop_samples_table adds boiler_active to legacy DB."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "selfheal.db")
    await db.async_open()
    await db.async_initialize()
    conn = db._require()

    # Drop the column to simulate legacy DB
    try:
        await conn.execute("ALTER TABLE cop_samples DROP COLUMN boiler_active")
        await conn.commit()
    except Exception as exc:
        await db.async_close()
        pytest.skip(f"SQLite cannot DROP COLUMN: {exc}")

    # Verify column is gone
    cur = await conn.execute("PRAGMA table_info(cop_samples)")
    cols = {row[1] for row in await cur.fetchall()}
    await cur.close()
    assert "boiler_active" not in cols

    # Call ensure → should self-heal
    await db.async_ensure_cop_samples_table()

    cur = await conn.execute("PRAGMA table_info(cop_samples)")
    cols = {row[1] for row in await cur.fetchall()}
    await cur.close()
    assert "boiler_active" in cols
    await db.async_close()


# ============================================================
# Coverage: 4 exact-missing lines (coordinator 2544, db 1504-1508/2393/2416)
# ============================================================


@pytest.mark.asyncio
async def test_refresh_stooklijn_skips_cofire_samples():
    """coordinator.py line 2544: co-fire samples skipped in stooklijn loop."""
    import time as _time
    from unittest.mock import AsyncMock as _AM
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
        DataSnapshot,
    )

    now = _time.time()
    # 20 pure HP samples (18+ needed for analyze_stooklijn) + 1 co-fire
    # The co-fire sample triggers `continue` at line 2544.
    rows = [
        {
            "ts": now - i * 60,
            "cop": 4.5,
            "lwt": 35.0,
            "outdoor": 7.0,
            "flow_lmin": 15.0,
            "power_stable": 1,
            "mode": "heating",
            "boiler_active": 0,
        }
        for i in range(20)
    ]
    # Append one co-fire sample that MUST be skipped
    rows.append(
        {
            "ts": now - 21 * 60,
            "cop": 8.0,
            "lwt": 35.0,
            "outdoor": 7.0,
            "flow_lmin": 15.0,
            "power_stable": 1,
            "mode": "heating",
            "boiler_active": 1,  # ← triggers continue at line 2544
        }
    )

    c = _M()
    c.db = _M()
    c.db.async_fetch_cop_samples = _AM(return_value=rows)
    c.options = {}
    c.indoor_temp_entity = None
    c.hass = _M()
    c._stooklijn_cache = {}
    snap = DataSnapshot()
    snap.attrs = {}
    c.data = snap

    # Should not raise; co-fire sample skipped
    await DaikinCycleMLCoordinator._maybe_refresh_stooklijn(c, now=now, force=True)


@pytest.mark.asyncio
async def test_migrate_to_v22_legacy_db_gets_column(tmp_path):
    """db.py lines 1504-1508: v22 ALTER path on true legacy DB."""
    import aiosqlite

    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db_path = tmp_path / "legacy_v22.db"
    # Build legacy schema: cop_samples without boiler_active + model_state
    # (async_migrate_to_v22 checks the marker in model_state).
    async with aiosqlite.connect(str(db_path)) as raw:
        await raw.execute(
            "CREATE TABLE cop_samples ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "ts REAL NOT NULL,"
            "cop REAL NOT NULL,"
            "lwt REAL,"
            "outdoor REAL,"
            "flow_lmin REAL,"
            "power_stable INTEGER DEFAULT 0)"
        )
        await raw.execute(
            "CREATE TABLE cycles ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "start_ts REAL NOT NULL UNIQUE)"
        )
        await raw.execute(
            "CREATE TABLE model_state (key TEXT PRIMARY KEY,value_json TEXT,updated_ts REAL)"
        )
        await raw.commit()

    db = CycleDB(db_path)
    await db.async_open()
    try:
        conn = db._require()

        # Pre-condition: no boiler_active
        cur = await conn.execute("PRAGMA table_info(cop_samples)")
        cols = {row[1] for row in await cur.fetchall()}
        await cur.close()
        assert "boiler_active" not in cols

        # Migrate → ensure self-heals the column
        result = await db.async_migrate_to_v22()
        assert result.get("completed") is True

        # Post-condition: column present
        cur = await conn.execute("PRAGMA table_info(cop_samples)")
        cols = {row[1] for row in await cur.fetchall()}
        await cur.close()
        assert "boiler_active" in cols
    finally:
        await db.async_close()


@pytest.mark.asyncio
async def test_fetch_cop_samples_exclude_boiler(tmp_path):
    """db.py line 2393: include_boiler=False filters co-fire samples."""
    import time as _time

    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "fetch_filter.db")
    await db.async_open()
    await db.async_initialize()

    now = _time.time()
    # Insert: 1 pure HP + 1 co-fire
    await db.async_insert_cop_sample(
        {
            "ts": now - 10,
            "cop": 4.0,
            "lwt": 35.0,
            "outdoor": 7.0,
            "flow_lmin": 15.0,
            "power_stable": True,
            "mode": "heating",
            "boiler_active": 0,
        }
    )
    await db.async_insert_cop_sample(
        {
            "ts": now - 5,
            "cop": 8.0,
            "lwt": 35.0,
            "outdoor": 7.0,
            "flow_lmin": 15.0,
            "power_stable": True,
            "mode": "heating",
            "boiler_active": 1,
        }
    )

    # include_boiler=True (default): 2 rows
    all_rows = await db.async_fetch_cop_samples(days=1)
    assert len(all_rows) == 2

    # include_boiler=False: only pure HP → triggers line 2393
    pure_rows = await db.async_fetch_cop_samples(days=1, include_boiler=False)
    assert len(pure_rows) == 1
    assert pure_rows[0]["cop"] == 4.0

    await db.async_close()


@pytest.mark.asyncio
async def test_fetch_cop_samples_between_exclude_boiler(tmp_path):
    """db.py line 2416: include_boiler=False on between-fetch."""
    import time as _time

    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "between_filter.db")
    await db.async_open()
    await db.async_initialize()

    now = _time.time()
    await db.async_insert_cop_sample(
        {
            "ts": now - 10,
            "cop": 4.0,
            "lwt": 35.0,
            "outdoor": 7.0,
            "flow_lmin": 15.0,
            "power_stable": True,
            "mode": "heating",
            "boiler_active": 0,
        }
    )
    await db.async_insert_cop_sample(
        {
            "ts": now - 5,
            "cop": 8.0,
            "lwt": 35.0,
            "outdoor": 7.0,
            "flow_lmin": 15.0,
            "power_stable": True,
            "mode": "heating",
            "boiler_active": 1,
        }
    )

    # Both in window
    all_rows = await db.async_fetch_cop_samples_between(now - 100, now)
    assert len(all_rows) == 2

    # exclude co-fire → triggers line 2416
    pure_rows = await db.async_fetch_cop_samples_between(now - 100, now, include_boiler=False)
    assert len(pure_rows) == 1
    assert pure_rows[0]["cop"] == 4.0

    await db.async_close()


# ============================================================
# M2 (v1.15.0): boiler heat vs DHW split — alert suppression
# ============================================================


def test_evaluate_alerts_dhw_pendulum_suppressed_when_boiler_dhw_only():
    """dhw_pendulum suppressed when boiler does DHW + HP idle."""
    from custom_components.daikin_cycle_ml.engine.notification_engine import (
        evaluate_alerts,
    )

    out = evaluate_alerts(
        {"dhw_pendulum": True},
        {"alert_enabled_dhw_pendulum": True},
        now=1e9,
        boiler_active=True,
        hp_running=False,
        boiler_dhw_active=True,
    )
    assert not any(a.alert_type == "dhw_pendulum" for a in out), (
        "dhw_pendulum should be suppressed when boiler_dhw_active AND !hp_running"
    )


def test_evaluate_alerts_dhw_pendulum_not_suppressed_when_hp_running():
    """Co-fire (HP running + boiler DHW active) — real HP DHW cycles, not suppressed."""
    from custom_components.daikin_cycle_ml.engine.notification_engine import (
        evaluate_alerts,
    )

    out = evaluate_alerts(
        {"dhw_pendulum": True},
        {"alert_enabled_dhw_pendulum": True},
        now=1e9,
        boiler_active=True,
        hp_running=True,
        boiler_dhw_active=True,
    )
    assert any(a.alert_type == "dhw_pendulum" for a in out), (
        "dhw_pendulum should NOT be suppressed during co-fire (HP running)"
    )


def test_evaluate_alerts_dhw_pendulum_not_suppressed_when_heat_boiler_only():
    """Boiler-heat-only (no DHW demand) — dhw_pendulum not suppressed."""
    from custom_components.daikin_cycle_ml.engine.notification_engine import (
        evaluate_alerts,
    )

    out = evaluate_alerts(
        {"dhw_pendulum": True},
        {"alert_enabled_dhw_pendulum": True},
        now=1e9,
        boiler_active=True,
        hp_running=False,
        boiler_dhw_active=False,
    )
    assert any(a.alert_type == "dhw_pendulum" for a in out), (
        "dhw_pendulum should NOT be suppressed during boiler-HEAT-only (no DHW demand)"
    )


def test_evaluate_alerts_short_run_still_suppressed_when_dhw_boiler_only():
    """Regression: HP-cycle alerts (short_run) still suppressed when ANY
    boiler active — including boiler-DHW-only."""
    from custom_components.daikin_cycle_ml.engine.notification_engine import (
        evaluate_alerts,
    )

    out = evaluate_alerts(
        {"short_run": True},
        {},
        now=1e9,
        boiler_active=True,
        hp_running=False,
        boiler_dhw_active=True,
    )
    assert not any(a.alert_type == "short_run" for a in out), (
        "short_run should be suppressed when boiler_active (heat OR dhw) AND !hp_running"
    )


# ============================================================
# B4 (v1.15.0): _boiler_kwargs_for_alerts helper — defensive guards
# ============================================================


def test_boiler_kwargs_for_alerts_missing_snapshot():
    """B4 None-safe: no snapshot -> suppression-disabling defaults."""
    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
    )

    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.data = None  # type: ignore[assignment]
    kw = c._boiler_kwargs_for_alerts()
    assert kw == {
        "boiler_active": False,
        "hp_running": True,
        "boiler_dhw_active": False,
    }


def test_boiler_kwargs_for_alerts_with_snapshot():
    """B4: helper reads real bool values from snapshot."""
    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
        DataSnapshot,
    )

    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    snap = DataSnapshot()
    snap.is_hybrid = True  # v1.17.2: boiler_* gated on is_hybrid
    snap.boiler_active = True
    snap.boiler_dhw_active = False
    snap.state = "idle"
    c.data = snap
    kw = c._boiler_kwargs_for_alerts()
    assert kw == {
        "boiler_active": True,
        "hp_running": False,
        "boiler_dhw_active": False,
    }
    snap.state = "running"
    assert c._boiler_kwargs_for_alerts()["hp_running"] is True


def test_boiler_kwargs_for_alerts_mock_snapshot_disables_suppression():
    """REGRESSION (v1.15.0): truthy Mock must NOT trigger suppression.

    First attempt at this commit used bool(getattr(...)) which coerces
    any truthy value to True — including bool(MagicMock()) which is True.
    Several existing tests set c.data = MagicMock() before calling
    async_emit_test_alert. Result: helper returned boiler_active=True,
    hp_running=False -> suppression fired -> alerts=[] -> emit-loop
    statements uncovered -> full suite failed at 99.93% coverage.

    Same bug class as B4: alerts silenced by truthy non-bool values.
    Fix: isinstance(x, bool) guards. This test locks that behavior.
    """
    from unittest.mock import MagicMock

    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
    )

    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.data = MagicMock()
    c.data.state = "idle"
    kw = c._boiler_kwargs_for_alerts()
    assert kw["boiler_active"] is False, (
        "MagicMock boiler_active must NOT be truthy -> False (isinstance guard)"
    )
    assert kw["boiler_dhw_active"] is False, (
        "MagicMock boiler_dhw_active must NOT be truthy -> False"
    )
    assert kw["hp_running"] is False, "state='idle' -> hp_running=False"


# ============================================================
# M2 (v1.15.0) 2b-1: heat vs dhw split counters in CycleDetector
# ============================================================


def test_boiler_heat_active_from_attrs():
    """thermal.boiler_heat_active_from_attrs reads Boiler Operation Demand."""
    from custom_components.daikin_cycle_ml.engine.thermal import (
        boiler_heat_active_from_attrs,
    )

    assert boiler_heat_active_from_attrs({"Boiler Operation Demand": "ON"}) is True
    assert boiler_heat_active_from_attrs({"Boiler Operation Demand": True}) is True
    assert boiler_heat_active_from_attrs({"Boiler Operation Demand": "OFF"}) is False
    assert boiler_heat_active_from_attrs({}) is False


def test_boiler_split_heat_only():
    """heat=True, dhw=False → boiler_samples+heat_samples, dhw stays 0."""
    from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector

    d = CycleDetector()
    d.update(
        _base_attrs(rps=30.0),
        now=1000.0,
        power_w=2000.0,
        boiler_active=True,
        boiler_heat_active=True,
        boiler_dhw_active=False,
    )
    d.update(
        _base_attrs(rps=32.0),
        now=1060.0,
        power_w=2100.0,
        boiler_active=True,
        boiler_heat_active=True,
        boiler_dhw_active=False,
    )
    rec = d.update(
        _base_attrs(rps=0.0),
        now=1120.0,
        power_w=0.0,
        boiler_active=False,
        boiler_heat_active=False,
        boiler_dhw_active=False,
    )
    assert rec is not None
    assert rec["boiler_contribution_samples"] == 2
    assert rec["boiler_heat_samples"] == 2
    assert rec["boiler_dhw_samples"] == 0


def test_boiler_split_dhw_only():
    """heat=False, dhw=True → boiler_samples+dhw_samples, heat stays 0."""
    from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector

    d = CycleDetector()
    d.update(
        _base_attrs(rps=30.0),
        now=1000.0,
        power_w=2000.0,
        boiler_active=True,
        boiler_heat_active=False,
        boiler_dhw_active=True,
    )
    d.update(
        _base_attrs(rps=32.0),
        now=1060.0,
        power_w=2100.0,
        boiler_active=True,
        boiler_heat_active=False,
        boiler_dhw_active=True,
    )
    rec = d.update(
        _base_attrs(rps=0.0),
        now=1120.0,
        power_w=0.0,
        boiler_active=False,
        boiler_heat_active=False,
        boiler_dhw_active=False,
    )
    assert rec is not None
    assert rec["boiler_contribution_samples"] == 2
    assert rec["boiler_heat_samples"] == 0
    assert rec["boiler_dhw_samples"] == 2


def test_boiler_split_both_active():
    """heat=True AND dhw=True → all 3 counters increment."""
    from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector

    d = CycleDetector()
    d.update(
        _base_attrs(rps=30.0),
        now=1000.0,
        power_w=2000.0,
        boiler_active=True,
        boiler_heat_active=True,
        boiler_dhw_active=True,
    )
    d.update(
        _base_attrs(rps=32.0),
        now=1060.0,
        power_w=2100.0,
        boiler_active=True,
        boiler_heat_active=True,
        boiler_dhw_active=True,
    )
    rec = d.update(
        _base_attrs(rps=0.0),
        now=1120.0,
        power_w=0.0,
        boiler_active=False,
        boiler_heat_active=False,
        boiler_dhw_active=False,
    )
    assert rec is not None
    assert rec["boiler_contribution_samples"] == 2
    assert rec["boiler_heat_samples"] == 2
    assert rec["boiler_dhw_samples"] == 2


def test_boiler_split_backward_compat():
    """Old caller: boiler_active=True without heat/dhw kwargs → aggregate only."""
    from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector

    d = CycleDetector()
    d.update(_base_attrs(rps=30.0), now=1000.0, power_w=2000.0, boiler_active=True)
    rec = d.update(_base_attrs(rps=0.0), now=1060.0, power_w=0.0, boiler_active=False)
    assert rec is not None
    assert rec["boiler_contribution_samples"] == 1
    assert rec["boiler_heat_samples"] == 0
    assert rec["boiler_dhw_samples"] == 0


def test_boiler_split_persist_in_to_dict():
    """Split counters round-trip via to_dict / restore_from_dict."""
    from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector

    d = CycleDetector()
    d.update(
        _base_attrs(rps=30.0),
        now=1000.0,
        power_w=2000.0,
        boiler_active=True,
        boiler_heat_active=True,
        boiler_dhw_active=True,
    )
    payload = d.to_dict()
    assert payload["boiler_heat_samples"] == 1
    assert payload["boiler_dhw_samples"] == 1
    d2 = CycleDetector()
    d2.restore_from_dict(payload, now=1010.0)
    payload2 = d2.to_dict()
    assert payload2["boiler_heat_samples"] == 1
    assert payload2["boiler_dhw_samples"] == 1


@pytest.mark.asyncio
async def test_migrate_to_v23_adds_columns(tmp_path):
    """v23 adds boiler_heat_samples + boiler_dhw_samples to cycles."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "v23test.db")
    await db.async_open()
    await db.async_initialize()
    conn = db._require()
    for col in ("boiler_heat_samples", "boiler_dhw_samples"):
        try:
            await conn.execute(f"ALTER TABLE cycles DROP COLUMN {col}")
            await conn.commit()
        except Exception as exc:
            await db.async_close()
            pytest.skip(f"SQLite cannot DROP COLUMN: {exc}")
    cur = await conn.execute("PRAGMA table_info(cycles)")
    cols = {row[1] for row in await cur.fetchall()}
    await cur.close()
    assert "boiler_heat_samples" not in cols
    assert "boiler_dhw_samples" not in cols
    result = await db.async_migrate_to_v23()
    assert result.get("completed") is True
    assert "boiler_heat_samples" in result.get("columns_added", [])
    assert "boiler_dhw_samples" in result.get("columns_added", [])
    cur = await conn.execute("PRAGMA table_info(cycles)")
    cols = {row[1] for row in await cur.fetchall()}
    await cur.close()
    assert "boiler_heat_samples" in cols
    assert "boiler_dhw_samples" in cols
    await db.async_close()


@pytest.mark.asyncio
async def test_migrate_to_v23_idempotent(tmp_path):
    """v23 is idempotent via completion marker."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "v23idem.db")
    await db.async_open()
    await db.async_initialize()
    first = await db.async_migrate_to_v23()
    assert first.get("completed") is True
    second = await db.async_migrate_to_v23()
    assert second.get("skipped") == 1
    await db.async_close()


# ============================================================
# M2 (v1.15.0) 2b-2: cop_samples.boiler_mode ('', 'heat', 'dhw', 'both')
# ============================================================


async def _run_collect_cop_sample(
    *,
    boiler_active: bool,
    boiler_heat_active: bool,
    boiler_dhw_active: bool,
    state: str = "running",
    hp_cop: float = 4.5,
):
    """Helper: drive _maybe_collect_cop_sample, return the inserted row dict."""
    from unittest.mock import AsyncMock as _AM
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
        DataSnapshot,
    )

    c = _M()
    c.db = _M()
    c.db.async_get_max_cop_sample_ts = _AM(return_value=None)
    c.db.async_insert_cop_sample = _AM(return_value=True)
    c._cop_sample_seed_done = True
    c._last_cop_sample_ts = 0.0
    c.cop_sensor_entity = None
    c._resolve_cop_sample_mode = _M(return_value="heating")
    snap = DataSnapshot()
    snap.is_hybrid = True  # v1.17.2: boiler_* gated on is_hybrid
    snap.cop = hp_cop
    snap.state = state
    snap.boiler_active = boiler_active
    snap.boiler_heat_active = boiler_heat_active
    snap.boiler_dhw_active = boiler_dhw_active
    snap.attrs = {
        "Boiler Operation Demand": boiler_heat_active,
        "Boiler DHW Demand": boiler_dhw_active,
        "Operation Mode": "Heating",
        "Outdoor air temp.(R1T)": 10.0,
        "Flow sensor (l/min)": 15.0,
        "Inlet water temp.(R4T)": 25.0,
        "Leaving water temp. before BUH (R1T)": 30.0,
    }
    c.data = snap
    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=1e9)
    assert c.db.async_insert_cop_sample.await_count == 1, "sample not inserted"
    args = c.db.async_insert_cop_sample.await_args
    return args.args[0]


@pytest.mark.asyncio
async def test_boiler_mode_heat_only_in_cop_sample():
    """heat=True, dhw=False → boiler_mode='heat', boiler_active=1."""
    row = await _run_collect_cop_sample(
        boiler_active=True,
        boiler_heat_active=True,
        boiler_dhw_active=False,
    )
    assert row["boiler_mode"] == "heat"
    assert row["boiler_active"] == 1


@pytest.mark.asyncio
async def test_boiler_mode_dhw_only_in_cop_sample():
    """heat=False, dhw=True → boiler_mode='dhw', boiler_active=1."""
    row = await _run_collect_cop_sample(
        boiler_active=True,
        boiler_heat_active=False,
        boiler_dhw_active=True,
    )
    assert row["boiler_mode"] == "dhw"
    assert row["boiler_active"] == 1


@pytest.mark.asyncio
async def test_boiler_mode_both_in_cop_sample():
    """heat=True, dhw=True → boiler_mode='both', boiler_active=1."""
    row = await _run_collect_cop_sample(
        boiler_active=True,
        boiler_heat_active=True,
        boiler_dhw_active=True,
    )
    assert row["boiler_mode"] == "both"
    assert row["boiler_active"] == 1


@pytest.mark.asyncio
async def test_boiler_mode_pure_hp_empty_in_cop_sample():
    """No boiler → boiler_mode='', boiler_active=0."""
    row = await _run_collect_cop_sample(
        boiler_active=False,
        boiler_heat_active=False,
        boiler_dhw_active=False,
    )
    assert row["boiler_mode"] == ""
    assert row["boiler_active"] == 0


@pytest.mark.asyncio
async def test_boiler_mode_skip_when_boiler_only():
    """Boiler-only (no HP) → sample skipped entirely (pre-existing guard)."""
    from unittest.mock import AsyncMock as _AM
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
        DataSnapshot,
    )

    c = _M()
    c.db = _M()
    c.db.async_get_max_cop_sample_ts = _AM(return_value=None)
    c.db.async_insert_cop_sample = _AM(return_value=True)
    c._cop_sample_seed_done = True
    c._last_cop_sample_ts = 0.0
    c.cop_sensor_entity = None
    c._resolve_cop_sample_mode = _M(return_value="heating")
    snap = DataSnapshot()
    snap.cop = 4.5
    snap.state = "idle"  # HP idle
    snap.boiler_active = True
    snap.boiler_heat_active = True
    snap.boiler_dhw_active = False
    snap.attrs = {"Operation Mode": "Heating"}
    c.data = snap
    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=1e9)
    assert c.db.async_insert_cop_sample.await_count == 0, (
        "sample must be skipped when boiler-only (HP idle)"
    )


@pytest.mark.asyncio
async def test_boiler_mode_mock_snapshot_not_truthy():
    """R555 regression: MagicMock snapshot attrs must NOT coerce to truthy.

    Pre-R555, bool(getattr(data_obj, 'boiler_active', False)) returned True
    for MagicMock. Now isinstance guards force False → no suppression,
    no bogus boiler_mode. Consistent with B4 helper pattern from 2a.
    """
    from unittest.mock import AsyncMock as _AM
    from unittest.mock import MagicMock as _M

    from custom_components.daikin_cycle_ml.coordinator import (
        DaikinCycleMLCoordinator,
        DataSnapshot,
    )

    c = _M()
    c.db = _M()
    c.db.async_get_max_cop_sample_ts = _AM(return_value=None)
    c.db.async_insert_cop_sample = _AM(return_value=True)
    c._cop_sample_seed_done = True
    c._last_cop_sample_ts = 0.0
    c.cop_sensor_entity = None
    c._resolve_cop_sample_mode = _M(return_value="heating")
    # Real DataSnapshot but force mock attributes
    snap = DataSnapshot()
    snap.cop = 4.5
    snap.state = "running"
    snap.attrs = {
        "Operation Mode": "Heating",
        "Outdoor air temp.(R1T)": 10.0,
        "Flow sensor (l/min)": 15.0,
        "Inlet water temp.(R4T)": 25.0,
        "Leaving water temp. before BUH (R1T)": 30.0,
    }
    # Override with Mocks — R555 guards must reject them
    snap.boiler_active = _M()  # type: ignore[assignment]
    snap.boiler_heat_active = _M()  # type: ignore[assignment]
    snap.boiler_dhw_active = _M()  # type: ignore[assignment]
    c.data = snap
    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=1e9)
    # Sample written (hp running), but boiler_mode='' + boiler_active=0
    assert c.db.async_insert_cop_sample.await_count == 1
    row = c.db.async_insert_cop_sample.await_args.args[0]
    assert row["boiler_active"] == 0, "MagicMock must not coerce to 1"
    assert row["boiler_mode"] == "", "MagicMock must not produce a mode"


@pytest.mark.asyncio
async def test_migrate_to_v24_adds_column(tmp_path):
    """v24 adds boiler_mode column to cop_samples."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "v24test.db")
    await db.async_open()
    await db.async_initialize()
    conn = db._require()
    try:
        await conn.execute("ALTER TABLE cop_samples DROP COLUMN boiler_mode")
        await conn.commit()
    except Exception as exc:
        await db.async_close()
        pytest.skip(f"SQLite cannot DROP COLUMN: {exc}")
    cur = await conn.execute("PRAGMA table_info(cop_samples)")
    cols = {row[1] for row in await cur.fetchall()}
    await cur.close()
    assert "boiler_mode" not in cols
    result = await db.async_migrate_to_v24()
    assert result.get("completed") is True
    cur = await conn.execute("PRAGMA table_info(cop_samples)")
    cols = {row[1] for row in await cur.fetchall()}
    await cur.close()
    assert "boiler_mode" in cols
    await db.async_close()


@pytest.mark.asyncio
async def test_migrate_to_v24_idempotent(tmp_path):
    """v24 is idempotent via completion marker."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "v24idem.db")
    await db.async_open()
    await db.async_initialize()
    first = await db.async_migrate_to_v24()
    assert first.get("completed") is True
    second = await db.async_migrate_to_v24()
    assert second.get("skipped") == 1
    await db.async_close()


# ============================================================
# M2 (v1.15.0) Commit 3: insert hardening (H1 + H2)
# ============================================================
# Realistic physical bounds (from Daikin Altherma specs + margin):
#   lwt/r1t/r4t  -30..100   HT max 80C + 20 margin; rejects -40.7 sentinel
#   outdoor      -45..55    Arctic -35 + margin; extreme summer +45 + margin
#   flow_lmin      0..150   2.5x over max realistic 60 L/min commercial
#
# 18 tests: 14 direct helper + 4 integration (incl 1 positive "realistic
# data preserved" test).

# ---------- _safe_float_or_none with realistic ranges ----------


def test_safe_float_or_none_accepts_valid_lwt():
    """Accept realistic LWT/r1t/r4t range (-30..100)."""
    from custom_components.daikin_cycle_ml.storage.db import _safe_float_or_none

    for v in (-15.0, 0.0, 15.0, 25.0, 35.0, 45.0, 55.0, 65.0, 75.0, 80.0):
        assert _safe_float_or_none(v, lo=-30.0, hi=100.0) == v, f"{v}°C rejected"
    assert _safe_float_or_none(-25.0, lo=-30.0, hi=100.0) == -25.0
    assert _safe_float_or_none(80.0, lo=-30.0, hi=100.0) == 80.0


def test_safe_float_or_none_rejects_sentinel_and_impossible():
    """Reject -40.7 R5T sentinel and physically impossible LWT values."""
    from custom_components.daikin_cycle_ml.storage.db import _safe_float_or_none

    assert _safe_float_or_none(-40.7, lo=-30.0, hi=100.0) is None
    assert _safe_float_or_none(-99.0, lo=-30.0, hi=100.0) is None
    assert _safe_float_or_none(150.0, lo=-30.0, hi=100.0) is None
    assert _safe_float_or_none(200.0, lo=-30.0, hi=100.0) is None


def test_safe_float_or_none_accepts_valid_outdoor():
    """Accept realistic outdoor range (-45..55)."""
    from custom_components.daikin_cycle_ml.storage.db import _safe_float_or_none

    for v in (-35.0, -25.0, -15.0, -5.0, 0.0, 7.0, 12.0, 25.0, 35.0, 45.0):
        assert _safe_float_or_none(v, lo=-45.0, hi=55.0) == v, f"{v}°C rejected"


def test_safe_float_or_none_rejects_outdoor_impossible():
    """Reject impossible outdoor values."""
    from custom_components.daikin_cycle_ml.storage.db import _safe_float_or_none

    assert _safe_float_or_none(-99.0, lo=-45.0, hi=55.0) is None
    assert _safe_float_or_none(-60.0, lo=-45.0, hi=55.0) is None
    assert _safe_float_or_none(80.0, lo=-45.0, hi=55.0) is None
    assert _safe_float_or_none(150.0, lo=-45.0, hi=55.0) is None


def test_safe_float_or_none_accepts_valid_flow():
    """Accept realistic flow range (0..150 L/min)."""
    from custom_components.daikin_cycle_ml.storage.db import _safe_float_or_none

    for v in (0.0, 5.0, 10.0, 20.0, 30.0, 45.0, 60.0, 100.0):
        assert _safe_float_or_none(v, lo=0.0, hi=150.0) == v, f"{v} L/min rejected"


def test_safe_float_or_none_rejects_flow_impossible():
    """Reject impossible flow values."""
    from custom_components.daikin_cycle_ml.storage.db import _safe_float_or_none

    assert _safe_float_or_none(-5.0, lo=0.0, hi=150.0) is None
    assert _safe_float_or_none(500.0, lo=0.0, hi=150.0) is None
    assert _safe_float_or_none(2000.0, lo=0.0, hi=150.0) is None


def test_safe_float_or_none_rejects_non_numeric_and_bool():
    """Reject strings, bools, lists."""
    from custom_components.daikin_cycle_ml.storage.db import _safe_float_or_none

    for bad in ("abc", "30.5", "", [], {}, [1, 2], True, False):
        assert _safe_float_or_none(bad, lo=-30.0, hi=100.0) is None, f"{bad!r}"


def test_safe_float_or_none_rejects_nan_inf():
    """Reject NaN/Inf."""
    from custom_components.daikin_cycle_ml.storage.db import _safe_float_or_none

    for bad in (float("nan"), float("inf"), float("-inf")):
        assert _safe_float_or_none(bad, lo=-30.0, hi=100.0) is None


# ---------- _safe_bool_int ----------


def test_safe_bool_int_bool_passthrough():
    from custom_components.daikin_cycle_ml.storage.db import _safe_bool_int

    assert _safe_bool_int(True) == 1
    assert _safe_bool_int(False) == 0


def test_safe_bool_int_string_no_is_zero():
    """H1 regression: string 'no' must be 0."""
    from custom_components.daikin_cycle_ml.storage.db import _safe_bool_int

    for s in ("no", "NO", "false", "FALSE", "0", "", "off", "nope"):
        assert _safe_bool_int(s) == 0, f"string {s!r} must be 0"


def test_safe_bool_int_string_yes_is_one():
    from custom_components.daikin_cycle_ml.storage.db import _safe_bool_int

    for s in ("yes", "YES", "true", "TRUE", "1", "on", "ON"):
        assert _safe_bool_int(s) == 1, f"string {s!r} must be 1"


def test_safe_bool_int_number_and_other():
    from custom_components.daikin_cycle_ml.storage.db import _safe_bool_int

    assert _safe_bool_int(1) == 1
    assert _safe_bool_int(0) == 0
    assert _safe_bool_int(42) == 1
    assert _safe_bool_int(-1) == 1
    assert _safe_bool_int(None) == 0
    assert _safe_bool_int([]) == 0
    assert _safe_bool_int({}) == 0


# ---------- _safe_boiler_mode ----------


def test_safe_boiler_mode_valid_passthrough():
    from custom_components.daikin_cycle_ml.storage.db import _safe_boiler_mode

    for m in ("", "heat", "dhw", "both"):
        assert _safe_boiler_mode(m) == m


def test_safe_boiler_mode_invalid_to_empty():
    from custom_components.daikin_cycle_ml.storage.db import _safe_boiler_mode

    for m in ("garbage", "HEAT", "Both", "DHW"):
        assert _safe_boiler_mode(m) == ""
    assert _safe_boiler_mode(" heat ") == "heat"
    assert _safe_boiler_mode(None) == ""
    assert _safe_boiler_mode(1) == ""
    assert _safe_boiler_mode([]) == ""


# ---------- Integration: async_insert_cop_sample coerces ----------


@pytest.mark.asyncio
async def test_insert_cop_sample_coerces_bad_lwt_to_null(tmp_path):
    """H2 regression: string 'abc' as lwt -> NULL, not TEXT."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "insert_coerce.db")
    await db.async_open()
    await db.async_initialize()
    row = {
        "ts": 1e9,
        "cop": 4.5,
        "lwt": "abc",
        "outdoor": 10.0,
        "flow_lmin": 15.0,
        "power_stable": True,
        "mode": "heating",
        "source": "interval",
        "boiler_active": 0,
    }
    ok = await db.async_insert_cop_sample(row)
    assert ok is True
    conn = db._require()
    cur = await conn.execute("SELECT lwt, typeof(lwt) FROM cop_samples WHERE ts = ?", (1e9,))
    r = await cur.fetchone()
    await cur.close()
    await db.async_close()
    assert r[0] is None
    assert r[1] == "null"


@pytest.mark.asyncio
async def test_insert_cop_sample_rejects_sentinel_and_impossible(tmp_path):
    """H2 integration: each row has ONE bad field; per-field assertions.

    Cases:
      - lwt=-40.7 (R5T sentinel) -> NULL;  outdoor=10.0 -> 10.0
      - lwt=150.0 (impossible)   -> NULL;  outdoor=10.0 -> 10.0
      - lwt=30.0   (valid)       -> 30.0;  outdoor=-99.0 -> NULL
      - lwt=30.0   (valid)       -> 30.0;  outdoor=80.0  -> NULL
    """
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "insert_range.db")
    await db.async_open()
    await db.async_initialize()
    conn = db._require()
    cases = [
        (1e9, -40.7, 10.0, None, 10.0),
        (1e9 + 1, 150.0, 10.0, None, 10.0),
        (1e9 + 2, 30.0, -99.0, 30.0, None),
        (1e9 + 3, 30.0, 80.0, 30.0, None),
    ]
    for ts, in_lwt, in_out, want_lwt, want_out in cases:
        row = {
            "ts": ts,
            "cop": 4.5,
            "lwt": in_lwt,
            "outdoor": in_out,
            "flow_lmin": 15.0,
            "power_stable": True,
            "mode": "heating",
            "source": "interval",
            "boiler_active": 0,
        }
        ok = await db.async_insert_cop_sample(row)
        assert ok is True
        cur = await conn.execute("SELECT lwt, outdoor FROM cop_samples WHERE ts = ?", (ts,))
        r = await cur.fetchone()
        await cur.close()
        assert r[0] == want_lwt, f"ts={ts} in_lwt={in_lwt}: want {want_lwt!r}, got {r[0]!r}"
        assert r[1] == want_out, f"ts={ts} in_out={in_out}: want {want_out!r}, got {r[1]!r}"
    await db.async_close()


@pytest.mark.asyncio
async def test_insert_cop_sample_coerces_boiler_active_string(tmp_path):
    """H1 regression: string 'no' as boiler_active -> 0."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "insert_bool.db")
    await db.async_open()
    await db.async_initialize()
    row = {
        "ts": 2e9,
        "cop": 4.5,
        "lwt": 30.0,
        "outdoor": 10.0,
        "flow_lmin": 15.0,
        "power_stable": True,
        "mode": "heating",
        "source": "interval",
        "boiler_active": "no",
        "boiler_mode": "garbage",
    }
    ok = await db.async_insert_cop_sample(row)
    assert ok is True
    conn = db._require()
    cur = await conn.execute(
        "SELECT boiler_active, boiler_mode FROM cop_samples WHERE ts = ?", (2e9,)
    )
    r = await cur.fetchone()
    await cur.close()
    await db.async_close()
    assert r[0] == 0
    assert r[1] == ""


@pytest.mark.asyncio
async def test_insert_cop_sample_preserves_realistic_data(tmp_path):
    """Positive regression: real Daikin data passes through unchanged."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    db = CycleDB(tmp_path / "insert_real.db")
    await db.async_open()
    await db.async_initialize()
    row = {
        "ts": 3e9,
        "cop": 3.8,
        "lwt": 45.0,
        "outdoor": -5.0,
        "r1t": 42.0,
        "r4t": 38.0,
        "flow_lmin": 18.5,
        "power_stable": True,
        "mode": "heating",
        "source": "interval",
        "boiler_active": True,
        "boiler_mode": "heat",
    }
    ok = await db.async_insert_cop_sample(row)
    assert ok is True
    conn = db._require()
    cur = await conn.execute(
        "SELECT lwt, outdoor, r1t, r4t, flow_lmin, boiler_active, boiler_mode "
        "FROM cop_samples WHERE ts = ?",
        (3e9,),
    )
    r = await cur.fetchone()
    await cur.close()
    await db.async_close()
    assert r[0] == 45.0 and r[1] == -5.0 and r[2] == 42.0 and r[3] == 38.0
    assert r[4] == 18.5
    assert r[5] == 1 and r[6] == "heat"


# ============================================================
# M2 (v1.15.0) Commit 4: H3 normalize + H4 None-safe
# ============================================================
# H3: hybrid_mode_from_attrs normalizes case + whitespace + aliases;
#     returns 'unknown' for unrecognized values (never garbage).
# H4: _hybrid_attrs_present uses `is not None`, not `key in dict`
#     — because ESPAltherma startup window can report the key with
#     value=None, which would falsely signal "hybrid configured".

# ---------- H3: hybrid_mode_from_attrs normalization ----------


def test_hybrid_mode_normalization_case_insensitive():
    """Case-insensitive match against 3 valid modes."""
    from custom_components.daikin_cycle_ml.engine.thermal import (
        hybrid_mode_from_attrs,
    )

    cases = [
        ("H/P only", "H/P only"),
        ("h/p only", "H/P only"),
        ("H/P ONLY", "H/P only"),
        ("Hybrid", "Hybrid"),
        ("hybrid", "Hybrid"),
        ("HYBRID", "Hybrid"),
        ("Boiler only", "Boiler only"),
        ("boiler only", "Boiler only"),
        ("BOILER ONLY", "Boiler only"),
    ]
    for inp, want in cases:
        got = hybrid_mode_from_attrs({"Hybrid Op. Mode": inp})
        assert got == want, f"{inp!r} -> {got!r}, want {want!r}"


def test_hybrid_mode_normalization_whitespace():
    """Whitespace around valid modes stripped."""
    from custom_components.daikin_cycle_ml.engine.thermal import (
        hybrid_mode_from_attrs,
    )

    assert hybrid_mode_from_attrs({"Hybrid Op. Mode": "  Hybrid  "}) == "Hybrid"
    assert hybrid_mode_from_attrs({"Hybrid Op. Mode": "\tH/P only\n"}) == "H/P only"
    assert hybrid_mode_from_attrs({"Hybrid Op. Mode": " Boiler only   "}) == "Boiler only"


def test_hybrid_mode_normalization_aliases():
    """Common alternative spellings map to canonical modes."""
    from custom_components.daikin_cycle_ml.engine.thermal import (
        hybrid_mode_from_attrs,
    )

    cases = [
        ("hp only", "H/P only"),
        ("HP ONLY", "H/P only"),
        ("h/p", "H/P only"),
        ("HP", "H/P only"),
        ("hp", "H/P only"),
        ("boiler", "Boiler only"),
        ("BOILER", "Boiler only"),
    ]
    for inp, want in cases:
        got = hybrid_mode_from_attrs({"Hybrid Op. Mode": inp})
        assert got == want, f"alias {inp!r} -> {got!r}, want {want!r}"


def test_hybrid_mode_normalization_empty_string():
    """Empty / whitespace-only / absent -> empty string (non-hybrid)."""
    from custom_components.daikin_cycle_ml.engine.thermal import (
        hybrid_mode_from_attrs,
    )

    assert hybrid_mode_from_attrs({"Hybrid Op. Mode": ""}) == ""
    assert hybrid_mode_from_attrs({"Hybrid Op. Mode": "   "}) == ""
    assert hybrid_mode_from_attrs({"Hybrid Op. Mode": "\t\n"}) == ""
    assert hybrid_mode_from_attrs({}) == ""


def test_hybrid_mode_normalization_unknown():
    """Unrecognized values -> 'unknown' (never garbage in enum sensor)."""
    from custom_components.daikin_cycle_ml.engine.thermal import (
        hybrid_mode_from_attrs,
    )

    for inp in ("garbage", "gAs", "mode3", "??", "0"):
        got = hybrid_mode_from_attrs({"Hybrid Op. Mode": inp})
        assert got == "unknown", f"{inp!r} -> {got!r}, want 'unknown'"


# ---------- H4: _hybrid_attrs_present None-safe ----------


def test_hybrid_attrs_present_but_none():
    """H4 regression: key present but value None -> False (startup window)."""
    from custom_components.daikin_cycle_ml.config_flow import (
        _hybrid_attrs_present,
    )

    assert _hybrid_attrs_present({"Boiler Operation Demand": None}) is False
    assert _hybrid_attrs_present({"Boiler DHW Demand": None}) is False
    assert (
        _hybrid_attrs_present(
            {
                "Boiler Operation Demand": None,
                "Boiler DHW Demand": None,
            }
        )
        is False
    )
    assert _hybrid_attrs_present({}) is False


def test_hybrid_attrs_present_mixed():
    """One key None, one real value -> True (real value wins)."""
    from custom_components.daikin_cycle_ml.config_flow import (
        _hybrid_attrs_present,
    )

    assert (
        _hybrid_attrs_present(
            {
                "Boiler Operation Demand": "ON",
                "Boiler DHW Demand": None,
            }
        )
        is True
    )
    assert (
        _hybrid_attrs_present(
            {
                "Boiler Operation Demand": None,
                "Boiler DHW Demand": "ON",
            }
        )
        is True
    )
    assert (
        _hybrid_attrs_present(
            {
                "Boiler Operation Demand": False,  # False is not None -> True
                "Boiler DHW Demand": None,
            }
        )
        is True
    )
