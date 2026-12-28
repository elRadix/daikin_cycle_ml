"""Round 700 regression contracts for EMHASS evidence and reviewed authority."""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import emhass_bridge as api
from custom_components.daikin_cycle_ml import emhass_setup as ui
from custom_components.daikin_cycle_ml import emhass_shared as shared
from custom_components.daikin_cycle_ml import emhass_validation as check
from custom_components.daikin_cycle_ml.emhass_history import History
from homeassistant.helpers import entity_registry as er
from tests.test_877_emhass_bridge import CFG, T, clock, evidence, iso, packets, prepare
from tests.test_emhass_shared import CONFIG, MODEL


async def test_same_interval_meter_refresh_is_idempotent(hass, freezer, monkeypatch):
    bridge = await prepare(hass, freezer, monkeypatch)
    clock(freezer, T + 1800)
    evidence(hass, value=.5)
    assert bridge.report(T + 1800)["paired_slots"] == 1
    clock(freezer, T + 1801)
    evidence(hass, value=.5, repeated=True)
    assert bridge.report(T + 1801)["paired_slots"] == 1


@pytest.mark.parametrize("retraction", [{"complete": False}, {"reset": True}])
async def test_meter_retraction_revokes_pair_and_history(hass, freezer, monkeypatch, retraction):
    bridge = await prepare(hass, freezer, monkeypatch)
    clock(freezer, T + 1800)
    evidence(hass, value=.5)
    assert bridge.report(T + 1800)["paired_slots"] == 1
    clock(freezer, T + 1801)
    evidence(hass, value=.5, **retraction)
    result = bridge.report(T + 1801)
    assert result["paired_slots"] == 0
    assert result["series"][0]["meter"] is None
    assert T not in bridge.history.rows


async def test_unrelated_complete_witness_does_not_retract_matching_study(hass, freezer, monkeypatch):
    bridge = await prepare(hass, freezer, monkeypatch, baseline="sensor.base", witness="sensor.proof")
    evidence(hass, role="base", value=.8)
    bridge.report(T - 60)
    clock(freezer, T + 1800)
    evidence(hass, value=.5)
    evidence(hass, role="proof", value=.5)
    assert bridge.report(T + 1800)["verified_slots"] == 1
    evidence(hass, role="proof", value=.5, study="other")
    assert bridge.report(T + 1800)["verified_slots"] == 1
    evidence(hass, role="proof", value=.5, generated_at=iso(T - 61))
    assert bridge.report(T + 1800)["verified_slots"] == 1
    evidence(hass, role="proof", value=.5, executed=False)
    assert bridge.report(T + 1800)["verified_slots"] == 0


async def test_fractional_meter_interval_cannot_alias_integer_plan(hass, freezer, monkeypatch):
    bridge = await prepare(hass, freezer, monkeypatch)
    clock(freezer, T + 1801)
    evidence(hass, t=T + .5, value=.5)
    result = bridge.report(T + 1801)
    assert result["paired_slots"] == 0
    assert result["series"][0]["meter"] is None
    assert T not in bridge.history.rows


async def test_yaml_derived_template_counter_not_exact_meter(hass, freezer, monkeypatch):
    bridge = await prepare(hass, freezer, monkeypatch, counter_id="derived")
    er.async_get(hass).async_get_or_create("sensor", "template", "derived", suggested_object_id="hp")
    for ts, val in ((T, 10), (T + 1800, 11)):
        clock(freezer, ts)
        hass.states.async_set(
            "sensor.hp", str(val),
            dict(state_class="total_increasing", device_class="energy",
                 sample_utc=iso(ts), unit_of_measurement="kWh"),
        )
        result = bridge.report(ts)
    assert result["paired_slots"] == 0


def test_period_estimate_does_not_replace_exact_hardware_boundary(hass):
    history = History(hass, "a", "r", 1800)
    history.add(T, 1, True)
    history.add(T, 2, False)
    assert history.rows[T] == (1, True)


async def test_history_storage_error_cannot_keep_old_active_report(hass, freezer, monkeypatch):
    bridge = await prepare(hass, freezer, monkeypatch)
    clock(freezer, T + 1800)
    evidence(hass, value=.5)
    run, plan = packets()
    monkeypatch.setattr(api, "request", AsyncMock(side_effect=[run, plan, run]))
    monkeypatch.setattr(bridge.history, "flush", AsyncMock(side_effect=OSError("disk unavailable")))
    result = await bridge.update(None)
    assert result["status"] == "unavailable"
    assert result["plan"] == []


@pytest.mark.parametrize("field,bad", [("unit_load_cost", float("nan")), ("P_grid_pos", float("inf"))])
def test_forecast_cost_requires_finite_inputs(field, bad):
    row = dict(timestamp=iso(T), unit_load_cost=.30, unit_prod_price=.04,
               P_Load=500, P_PV=0, P_grid_pos=1700, P_grid_neg=0)
    proposed = row | {field: bad}
    if field == "unit_load_cost":
        row = row | {field: bad}
    with pytest.raises(ValueError):
        check.costs([row], [proposed], 1800)


@pytest.mark.parametrize("changes", [
    {"timestamp": iso(T + 1800)},
    {"unit_load_cost": .31},
    {"unit_prod_price": .05},
    {"P_Load": 600},
    {"P_PV": 100},
])
def test_cost_comparison_rejects_different_valid_reference_inputs(changes):
    row = dict(timestamp=iso(T), unit_load_cost=.30, unit_prod_price=.04,
               P_Load=500, P_PV=0, P_grid_pos=1700, P_grid_neg=0)
    assert check.costs([row], [row | {"P_grid_pos": 1500}], 1800) == {
        "original": .255, "proposed": .225,
    }
    with pytest.raises(ValueError, match="unmatched inputs"):
        check.costs([row], [row | changes], 1800)


def test_empty_forecast_cost_is_not_zero_evidence():
    with pytest.raises(ValueError):
        check.costs([], [], 1800)


async def test_revocation_during_preview_store_write_cannot_reopen_authority(hass, freezer, monkeypatch):
    entry = MockConfigEntry(domain=ui.DOMAIN, entry_id="a", options={ui.LINK: "A"})
    entry.add_to_hass(hass)
    entry.runtime_data = SimpleNamespace(emhass_report=None)
    mapping = shared.discover(CONFIG, True)
    cfg = CFG | dict(counter_id="dedicated", shared=dict(
        mode="enrich", mapping=mapping, digest=shared.fingerprint(CONFIG), original={
            "house.thermal_mass": 4, "house.loss_coefficient": None,
            "source.carnot_efficiency": .38, "tank.volume": .19,
            "tank.thermal_loss": None, "tank.start_temperature": None,
        }))
    clock(freezer,T - 60)
    run, packet = packets()
    for r in packet["plan"]:
        r.update(P_deferrable3=1200, P_deferrable4=0, predicted_temp_heater3=20, predicted_temp_heater4=49)
    dry = run | dict(dry_run=True, errors=[], plan=packet["plan"])
    state = hass.data.setdefault(check.STATE, {})
    call = SimpleNamespace(data={
        "entry_id":"a","payload":{},"action":"dayahead-optim","rollback":False,
    })
    async def write(_proof):
        state["a"] = "inactive"
        # Another service call may arrive before the writer has unwound.
        assert (await ui.handle_runtime(hass, call))["status"] == "busy"
    proxy = SimpleNamespace(async_remove=AsyncMock(), async_save=write)
    monkeypatch.setattr(check,"store",lambda *a: proxy)
    monkeypatch.setattr(ui,"settings",AsyncMock(side_effect=[cfg,None]))
    monkeypatch.setattr(ui,"model",AsyncMock(return_value=MODEL))
    monkeypatch.setattr(ui,"unchanged",AsyncMock(return_value=CONFIG))
    monkeypatch.setattr(ui,"meters",lambda *_: {"sensor.hp":"dedicated"})
    monkeypatch.setattr(api,"request",AsyncMock(side_effect=[{},dry]))
    result = await ui.handle_runtime(hass, call)
    assert result["status"] == "inactive"
    assert state["a"] == "inactive"
    assert (await ui.handle_runtime(hass, call))["status"] == "inactive"


def test_attach_draw_rejects_duplicate_consumer_identity():
    graph = deepcopy(CONFIG["heat_topology"])
    graph["consumers"] = [dict(id="dcm_dhw", type="profile", target="home", profile=[0] * 48)]
    mapping = shared.discover(CONFIG, True)
    with pytest.raises(ValueError):
        shared.attach_draw(graph, mapping, {"draw_profile":{"step_s":1800,"profile":[.1]*48}})


def test_start_cost_does_not_override_explicitly_configured_minimum():
    assert shared.start_cost(
        {"treat_as_semi_cont":False,"nominal_power":1800,"min_power":0},
        {"step_seconds":1800},
        {"heat_pump":{"observed_input_low_w":450}},
    ) == {}


async def test_guard_does_not_authorize_another_entry_or_retired_bridge(hass, freezer):
    clock(freezer, T)
    entry = MockConfigEntry(domain=ui.DOMAIN, entry_id="a", options={ui.LINK:"A",shared.GUARD:"A"})
    entry.add_to_hass(hass)
    bridge = SimpleNamespace(closed=False, cfg={"revision":"A"})
    report = dict(status="captured", shared_status="ready", validation="matched",
                  mapping=dict(entry_id="a",revision="A"),as_of=T,generated=T-60,
                  plan=[dict(start_utc=T-60,end_utc=T+1740,heating_watts=1000,watts=1000)])
    entry.runtime_data = SimpleNamespace(emhass_active_bridge=bridge, emhass_report=report)
    assert shared.permits(hass, "a", 1)
    report["mapping"]["entry_id"] = "other"
    assert not shared.permits(hass, "a", 1)
    report["mapping"]["entry_id"] = "a"
    bridge.closed = True
    assert not shared.permits(hass, "a", 1)
    bridge.closed = False
    report["plan"].append(report["plan"][0])
    assert not shared.permits(hass, "a", 1)
    report["plan"].pop()
    report["mapping"] = {}
    assert not shared.permits(hass, "a", 1)


async def test_history_load_bad_row_preserves_well_formed_measurements(hass):
    history=History(hass,"a","r",1800)
    await history.store.async_save(dict(revision="r", plans=[], rows={
        str(T): [1.2,True],str(T-1800): [None,True],"invalid": [5,False],
    }))
    await history.load()
    assert history.rows == {T: (1.2,True)}


def test_mixed_forecast_cost_overflow_cannot_be_reported():
    row = dict(timestamp=iso(T), unit_load_cost=1e300, unit_prod_price=.04,
               P_Load=500, P_PV=0, P_grid_pos=1e300, P_grid_neg=0)
    with pytest.raises(ValueError):
        check.costs([row], [row], 1800)


async def test_unsuccessful_reference_preview_does_not_publish_forecast_comparison(hass, freezer, monkeypatch):
    entry = MockConfigEntry(domain=ui.DOMAIN, entry_id="a", options={ui.LINK:"A"})
    entry.add_to_hass(hass)
    entry.runtime_data=SimpleNamespace(emhass_report=None)
    mapping=shared.discover(CONFIG,True)
    _,diff=shared.overlay(CONFIG["heat_topology"],mapping,MODEL)
    cfg=CFG | dict(counter_id="dedicated",shared=dict(mode="enrich",mapping=mapping,
        digest=shared.fingerprint(CONFIG),original={k:v[0] for k,v in diff.items()}))
    clock(freezer,T-60)
    run,packet=packets()
    for r in packet["plan"]:
        r.update(P_deferrable3=1200,P_deferrable4=0,predicted_temp_heater3=20,predicted_temp_heater4=49,
            unit_load_cost=.30,unit_prod_price=.04,P_Load=500,P_PV=0,P_grid_pos=1700,P_grid_neg=0)
    dry=run | dict(dry_run=True,errors=[],plan=packet["plan"])
    monkeypatch.setattr(ui,"settings",AsyncMock(return_value=cfg))
    monkeypatch.setattr(ui,"model",AsyncMock(return_value=MODEL))
    monkeypatch.setattr(ui,"unchanged",AsyncMock(return_value=CONFIG))
    monkeypatch.setattr(ui,"meters",lambda *_: {"sensor.hp":"dedicated"})
    # The reference's status contradicts its explicit infeasibility.
    monkeypatch.setattr(api,"request",AsyncMock(side_effect=[{},dry,dry | {"infeasible":True}]))
    result=await ui.handle_runtime(hass,SimpleNamespace(data={
        "entry_id":"a","payload":{},"action":"dayahead-optim","rollback":False,"compare":True,
    }))
    assert result["status"]=="review"
    assert "forecast_cost" not in result


def test_effective_start_must_agree_with_full_grid_duration():
    run, packet = packets(n=2)
    run["schema_version"] = packet["emhass_schema_version"] = "1.2"
    packet["plan"][0].update(step_duration_seconds=1800,step_effective_start=iso(T+300))
    with pytest.raises(ValueError):
        api.plan_from_packets(packet,run,scope=api.Scope("a",0,"A"),capture_ts=T-60,step_seconds=1800)


def test_comparison_cost_cannot_use_mismatched_effective_duration():
    row = dict(timestamp=iso(T), unit_load_cost=.30, unit_prod_price=.04,
               P_Load=500, P_PV=0, P_grid_pos=1700, P_grid_neg=0)
    with pytest.raises(ValueError):
        check.costs([row | {"step_duration_seconds": 900, "step_effective_start":iso(T+900)}],[row],1800)


@pytest.mark.parametrize("flow", [{"P_grid_pos": -100}, {"P_grid_neg":100}])
def test_forecast_cost_rejects_reversed_grid_flow(flow):
    row = dict(timestamp=iso(T), unit_load_cost=.30, unit_prod_price=.04,
               P_Load=500, P_PV=0, P_grid_pos=1700, P_grid_neg=0)
    with pytest.raises(ValueError):
        check.costs([row], [row | flow], 1800)


async def test_conflicting_unplanned_history_never_becomes_reference(hass, freezer):
    bridge=api.Bridge(hass,"a",api.CONNECTION(CFG))
    clock(freezer,T+1800)
    evidence(hass,value=.5)
    bridge.report(T+1800)
    assert bridge.history.rows[T] == (.5,True)
    clock(freezer,T+1801)
    evidence(hass,value=.8)
    bridge.report(T+1801)
    assert T not in bridge.history.rows
    bridge.report(T+1802)
    assert T not in bridge.history.rows


async def test_missing_history_snapshot_shape_is_ignored(hass):
    history=History(hass,"a","r",1800)
    await history.store.async_save(["bad"])
    await history.load()
    assert history.rows == {}


def test_full_grid_effective_start_metadata_is_accepted():
    run,packet=packets(n=2)
    run["schema_version"]=packet["emhass_schema_version"]="1.2"
    for row in packet["plan"]:
        row.update(step_duration_seconds=1800,step_effective_start=row["timestamp"])
    plan=api.plan_from_packets(packet,run,scope=api.Scope("a",0,"A"),capture_ts=T-60,step_seconds=1800)
    assert plan.slots[0].start==T
    row=dict(timestamp=iso(T), step_effective_start=iso(T),step_duration_seconds=1800,
             unit_load_cost=.30,unit_prod_price=.04,P_Load=500,P_PV=0,P_grid_pos=1700,P_grid_neg=0)
    assert check.costs([row],[row],1800)=={"original":.255,"proposed":.255}
    with pytest.raises(ValueError):
        check.costs([row],[row | {"step_effective_start":iso(T+300)}],1800)


@pytest.mark.parametrize("rows", [None, [], {"x":[1,True]}, {str(T):[1,2]}, {str(T):[True,True]},
                                          {str(T):[1001,True]}, {str(T):[1]}, {str(T):"bad"}])
async def test_history_load_invalid_row_shapes_are_not_used(hass,rows):
    history=History(hass,"a","r",1800)
    await history.store.async_save(dict(revision="r",plans="bad",rows=rows))
    await history.load()
    assert history.rows=={}


async def test_malformed_stored_plan_does_not_block_recovery_of_valid_interval(hass):
    bridge=api.Bridge(hass,"a",api.CONNECTION(CFG))
    await bridge.history.store.async_save(dict(revision="A",plans=[
        None, [T], [T,1000,T-90,T-30],[T+1800,"bad",T-90,T-30],
    ],rows={str(T):[.5,True]}))
    await bridge.history.load()
    bridge.restore_history(T+1800)
    assert bridge.report(T+1800)["paired_slots"]==1
