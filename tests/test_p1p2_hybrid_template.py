"""Integration replay of a synthetic P1/P2 Altherma R Hybrid template."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from freezegun import api as freeze_api

from custom_components.daikin_cycle_ml import async_setup_entry
from custom_components.daikin_cycle_ml.const import (
    ATTR_3WAY_VALVE, ATTR_DHW_TANK_TEMP, ATTR_FLOW_SENSOR, ATTR_INLET_WATER_R4T,
    ATTR_LEAVING_WATER_AFTER_BUH, ATTR_OUTDOOR_AIR_R1T, CONF_P1P2_MAP, SOURCE_TYPE_P1P2,
)
from custom_components.daikin_cycle_ml.diagnostics import async_get_config_entry_diagnostics
from tests.test_512_p1p2_e2e import _entry, _teardown

FIXTURE = Path(__file__).parent / "fixtures" / "p1p2" / "template_evlq08cv3_hybrid.json"


# Advance only the replay's wall clock; asyncio deadlines must elapse while
# each manual poll awaits HA and SQLite work.
@pytest.mark.asyncio
async def test_hybrid_template_through_config_entry_and_database(hass, freezer, tmp_path, monkeypatch):
    """Keep one physical run through assisted defrost, then close on real gas handoff."""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert fixture["source_type"] == SOURCE_TYPE_P1P2
    # HA's test framework can supply its own running-loop clock, bypassing
    # Freezegun's event-loop class override. Patch the actual loop here.
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "time", freeze_api.real_monotonic)
    freezer.move_to(fixture["base_time"])
    await hass.config.async_set_time_zone("UTC")
    (tmp_path / ".storage").mkdir()
    hass.config.config_dir = str(tmp_path)
    signals = fixture["signals"]
    phase_states = {}

    def set_states(overrides):
        assert overrides.keys() <= signals.keys()
        for role, signal in signals.items():
            unit = {"unit_of_measurement": signal["unit"]} if "unit" in signal else {}
            hass.states.async_set(signal["entity"], overrides.get(role, signal["state"]), unit)

    set_states({})
    mapping = {role: signal["entity"] for role, signal in signals.items()}
    entry = _entry(hass, "p1p2_hybrid_fixture", fixture["model"], {CONF_P1P2_MAP: mapping})
    try:
        assert await async_setup_entry(hass, entry)
        coord = entry.runtime_data
        for phase in fixture["phases"]:
            snapshots = []
            for _ in range(phase["ticks"]):
                freezer.tick(fixture["seconds_per_tick"])
                set_states(phase["overrides"])
                # Drive one deterministic poll per synthetic wall-clock tick.
                snap = await coord._async_update_data()
                coord.async_set_updated_data(snap)
                assert snap.errors_total == 0 and not snap.missing_attrs
                assert snap.is_hybrid is True and coord.dhw_present is False
                assert snap.boiler_dhw_active is False  # synthetic raw tank-valve flag must not count
                snapshots.append(snap)
            phase_states[phase["name"]] = snapshots

        baseline = phase_states["heating"][-1]
        assert baseline.attrs[ATTR_FLOW_SENSOR] == 12
        assert baseline.attrs[ATTR_INLET_WATER_R4T] == 30
        assert baseline.attrs[ATTR_LEAVING_WATER_AFTER_BUH] == 34
        assert baseline.attrs[ATTR_OUTDOOR_AIR_R1T] == 1
        assert ATTR_3WAY_VALVE not in baseline.attrs and ATTR_DHW_TANK_TEMP not in baseline.attrs
        assert baseline.cop == pytest.approx(4.0)
        assert baseline.cop_source == "espaltherma_heat_output"
        resolved = coord._source_resolution
        assert resolved["mode"] == "p1p2" and resolved["saved_map"] is True
        assert resolved["unmapped_required"] == [] and {"dhw_tank", "threeway_valve"} <= resolved["rejected"].keys()
        assert all(s.boiler_heat_active for s in phase_states["cofire"] + phase_states["boiler_defrost"])

        for name in ("heating", "cofire", "defrost_start", "boiler_defrost", "recovery"):
            for snap in phase_states[name]:
                assert snap.state == "running" and snap.mode == "heating"
                assert snap.cycle_start_ts == baseline.cycle_start_ts
                assert snap.last_record is None
        assert not phase_states["recovery"][-1].boiler_active
        handoff = phase_states["gas_handoff"]
        assert all(s.state == "idle" and s.boiler_heat_active for s in handoff)
        assert [s.last_record["ended_by"] for s in handoff if s.last_record] == ["boiler"]

        cycles = await coord.db.async_fetch_cycles(days=1)
        assert len(cycles) == 1
        row = cycles[0]
        assert row["mode"] == "heating" and row["start_ts"] == baseline.cycle_start_ts
        assert row["duration_s"] >= sum(p["ticks"] for p in fixture["phases"][:-1]) * fixture["seconds_per_tick"]
        assert row["defrost_used"] == 1 and row["defrost_s"] > 0
        assert row["boiler_heat_samples"] > 0 and row["boiler_dhw_samples"] == 0
        assert row["is_transient"] == 0
        diag = await async_get_config_entry_diagnostics(hass, entry)
        assert diag["source_resolution"]["mode"] == SOURCE_TYPE_P1P2
        assert diag["coordinator"]["dhw_present"] is False
        assert diag["bivalent"]["boiler_signals_trusted"] is True
        assert diag["bivalent"]["boiler_heat_active"] is True
    finally:
        await _teardown(hass, entry)
