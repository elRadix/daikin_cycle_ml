"""Actual EMHASS 0.20.0 emitted thermal rows; synthetic lab only."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import emhass_bridge as api
from custom_components.daikin_cycle_ml import emhass_shared as shared
from custom_components.daikin_cycle_ml import emhass_validation as check
from tests.test_877_emhass_bridge import CFG, iso

# Exact first three rows of the winter 2027 synthetic EMHASS 0.20.0 solves.
REAL_UNGROUPED = [{'timestamp': '2027-01-15T00:00:00+00:00', 'P_deferrable0': 3000.0, 'P_deferrable1': 80.88494564335993, 'predicted_temp_heater0': 20.5, 'predicted_temp_heater1': 50.0}, {'timestamp': '2027-01-15T00:30:00+00:00', 'P_deferrable0': 3000.0, 'P_deferrable1': 0.0, 'predicted_temp_heater0': 20.95, 'predicted_temp_heater1': 50.39}, {'timestamp': '2027-01-15T01:00:00+00:00', 'P_deferrable0': 3000.0, 'P_deferrable1': 0.0, 'predicted_temp_heater0': 21.38, 'predicted_temp_heater1': 50.34}]
REAL_GROUPED = [{'timestamp': '2027-01-15T00:00:00+00:00', 'P_deferrable0': 3000.0, 'P_deferrable1': 0.0, 'predicted_temp_heater0': 20.5, 'predicted_temp_heater1': 50.0}, {'timestamp': '2027-01-15T00:30:00+00:00', 'P_deferrable0': 0.0, 'P_deferrable1': 81.35925190228761, 'predicted_temp_heater0': 20.95, 'predicted_temp_heater1': 49.94}, {'timestamp': '2027-01-15T01:00:00+00:00', 'P_deferrable0': 3000.0, 'P_deferrable1': 0.0, 'predicted_temp_heater0': 20.58, 'predicted_temp_heater1': 50.34}]


@pytest.mark.parametrize("grouped", [False, True])
async def test_real_solver_handoff(hass, monkeypatch, grouped):
    rows = REAL_GROUPED if grouped else REAL_UNGROUPED
    t = datetime.fromisoformat(rows[0]["timestamp"]).timestamp()
    graph = dict(sources=[dict(id="hp", type="heatpump", nominal_power=3000)],
                 storage=[dict(id="home", thermal_mass=5.5), dict(id="dhw", volume=.23)],
                 flows=[{"from":"hp", "to":"home"}, {"from":"hp", "to":"dhw"}])
    if grouped:
        graph["actuator_groups"] = [dict(flows=[["hp", "home"], ["hp", "dhw"]], mutual_exclusion=True, max_combined_power=3000)]
    config = dict(optimization_time_step=30, number_of_deferrable_loads=0, heat_topology=graph)
    mapping = shared.discover(config, dhw=True) | dict(follow_room=True)
    cfg = CFG | dict(sync=False, heating_only_meter=False, shared=dict(mode="enrich", nco=True, mapping=mapping, digest=shared.fingerprint(config)))
    run = dict(status="ok", timestamp=iso(t-60), action="dayahead-optim", emhass_version="0.20.0", schema_version="1.1", infeasible=False, error_message=None)
    packet = dict(status="ok", generated_at=iso(t-60), emhass_schema_version="1.1", plan=rows)
    dry = run | dict(dry_run=True, errors=[], plan=rows)
    proof = check.preview(dry, run["action"], cfg) | dict(previous=iso(t-120))
    monkeypatch.setattr(check, "store", lambda *_: SimpleNamespace(async_load=AsyncMock(return_value=proof)))
    monkeypatch.setattr(api, "request", AsyncMock(side_effect=[run, packet, run, config]))
    monkeypatch.setattr(api, "time", SimpleNamespace(time=lambda:t-20))
    obj = api.Bridge(hass, "sample", cfg)
    if grouped:
        await obj.capture(None,config)
        assert obj.validation=="matched"
        assert max(s.power_w for s in obj.latest.slots)<=3000.001
    else:
        with pytest.raises(ValueError,match="shared compressor"):
            await obj.capture(None,config)
        assert obj.validation!="matched"


def shared_config(power=3000, *, separate=False, explicit_group=False):
    graph = dict(sources=[dict(id="hp", type="heatpump", nominal_power=power)],
                 storage=[dict(id="home", thermal_mass=5.5), dict(id="dhw", volume=.23)],
                 flows=[{"from":"hp", "to":"home"}, {"from":"hp", "to":"dhw"}])
    if separate:
        graph["sources"].append(dict(id="booster", type="electric"))
        graph["flows"][1]["from"] = "booster"
    if explicit_group:
        graph["actuator_groups"] = [dict(flows=[["hp","home"],["hp","dhw"]], mutual_exclusion=True, max_combined_power=3000)]
    config = dict(optimization_time_step=30, number_of_deferrable_loads=0, heat_topology=graph)
    return config, dict(mode="enrich", nco=True, mapping=shared.discover(config, dhw=False))


@pytest.mark.parametrize("power", [None, True, 0, -1, "3000", float("nan"), float("inf")])
def test_shared_compressor_unknown_capacity(power):
    cfg, info = shared_config(power)
    with pytest.raises(ValueError,match="unverified shared compressor capacity"):
        check.require_shared_compressor_capacity(cfg, info, REAL_UNGROUPED)


@pytest.mark.parametrize(("power", "accept"), [(3000, True),(3000.009, True),(3000.011,False),(4000,False)])
def test_shared_compressor_rated_limit(power, accept):
    cfg, info = shared_config()
    rows = [dict(P_deferrable0=2000,P_deferrable1=power-2000)]
    if accept:
        # Without explicit group, a feasible time-shared mixed slot is accepted.
        check.require_shared_compressor_capacity(cfg, info, rows)
    else:
        with pytest.raises(ValueError,match="shared compressor"):
            check.require_shared_compressor_capacity(cfg, info, rows)


@pytest.mark.parametrize("mode,nco", [("monitor",False),("enrich",False),("append",True),("legacy",True)])
def test_passive_other_paths_unchanged(mode,nco):
    cfg, info = shared_config()
    info.update(mode=mode,nco=nco)
    check.require_shared_compressor_capacity(cfg,info,REAL_UNGROUPED)


def test_separate_electric_actuator_not_attributed_to_heatpump():
    cfg, info = shared_config(separate=True)
    check.require_shared_compressor_capacity(cfg,info,REAL_UNGROUPED)


def test_unverified_mapping_rejected():
    cfg, info = shared_config()
    info["mapping"]["other_hp_loads"]=[2]
    with pytest.raises(ValueError,match="unverified shared compressor mapping"):
        check.require_shared_compressor_capacity(cfg,info,REAL_UNGROUPED)


def test_explicit_group_does_not_override_source_rated_power():
    cfg, info = shared_config(explicit_group=True)
    check.require_shared_compressor_capacity(cfg,info,REAL_GROUPED)
    with pytest.raises(ValueError,match="shared compressor"):
        check.require_shared_compressor_capacity(cfg,info,REAL_UNGROUPED)
