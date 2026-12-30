"""Regression: the same EMHASS generation cannot mutate price/PV inputs."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from tests.test_877_emhass_bridge import CFG, T, clock, iso, packets
from tests.test_emhass_shared import CONFIG

from custom_components.daikin_cycle_ml import emhass_bridge as api
from custom_components.daikin_cycle_ml import emhass_energy
from custom_components.daikin_cycle_ml import emhass_shared as sh


def monitor_fixture():
    config=deepcopy(CONFIG)
    mapping=sh.discover(config,False)
    mapping["use_inputs"]=True
    for store,lo,hi in zip(config["heat_topology"]["storage"],(18,42),(22,52)):
        store.update(min_temperatures=[lo]*48,max_temperatures=hi)
    cfg=CFG | dict(sync=False,load_index=3,shared=dict(mode="monitor",mapping=mapping,digest=sh.fingerprint(config)))
    run,packet=packets()
    for r in packet["plan"]:
        r.update(P_deferrable3=900,P_deferrable4=20,predicted_temp_heater3=20,predicted_temp_heater4=48,
                 min_temp_heater3=18,max_temp_heater3=22,min_temp_heater4=42,max_temp_heater4=52,
                 unit_load_cost=.30,unit_prod_price=.04,P_PV=1000.,P_Load=500.)
    return config,cfg,run,packet

@pytest.mark.parametrize("changes",[{"unit_load_cost":.85,"P_PV":0.0},{"P_PV":None},{"P_PV":"invalid"}])
async def test_same_generation_mutated_energy_rows_must_not_stay_authoritative(hass,freezer,monkeypatch,changes):
    config,cfg,run,packet=monitor_fixture()
    changed=deepcopy(packet)
    changed["plan"][0].update(changes)
    next_packet=deepcopy(packet)
    next_packet["generated_at"]=iso(T+10)
    next_run=run|{"timestamp":iso(T+10)}
    next_packet["plan"][0].update(unit_load_cost=.60,P_PV=2000.)
    wire=AsyncMock(side_effect=[config,run,packet,run,config,config,run,deepcopy(packet),run,config,config,run,changed,run,config,
                                config,next_run,next_packet,next_run,config])
    monkeypatch.setattr(api,"request",wire)
    clock(freezer,T-20)
    obj=api.Bridge(hass,"sample",cfg)
    first=await obj.update(None)
    assert first["status"]=="captured" and first["validation"]=="monitored"
    found=emhass_energy.read(SimpleNamespace(emhass_active_bridge=obj,emhass_report=first),T-20)
    assert found and found.prices[0]==(float(T),.30) and found.spare[float(T)]==.5
    unchanged=await obj.update(None)
    assert unchanged["status"]=="captured"
    clock(freezer,T+10)
    bad=await obj.update(None)
    assert bad["status"]=="unavailable", "same EMHASS generation changed tariff/PV but old values still marked captured"
    assert not bad["plan"]
    assert emhass_energy.read(SimpleNamespace(emhass_active_bridge=obj,emhass_report=bad),T+10) is None
    clock(freezer,T+20)
    recovered=await obj.update(None)
    assert recovered["status"]=="captured" and recovered["validation"]=="monitored"
    context=SimpleNamespace(emhass_active_bridge=obj,emhass_report=recovered)
    new_found=emhass_energy.read(context,T+20)
    assert new_found and new_found.prices[0]==(float(T),.60) and new_found.spare[float(T)]==1.5
    assert emhass_energy.read(context,T+20+emhass_energy.MAX_AGE_S+1) is None

@pytest.mark.parametrize("absent",[None,"invalid"])
async def test_new_generation_without_usable_energy_can_still_monitor_thermal(hass,freezer,monkeypatch,absent):
    config,cfg,run,packet=monitor_fixture()
    packet["plan"][0]["P_PV"]=absent
    wire=AsyncMock(side_effect=[config,run,packet,run,config,config,run,deepcopy(packet),run,config])
    monkeypatch.setattr(api,"request",wire)
    clock(freezer,T-20)
    obj=api.Bridge(hass,"sample",cfg)
    for _ in range(2):
        report=await obj.update(None)
        assert report["status"]=="captured" and report["validation"]=="monitored"
        assert report["plan"]
        assert emhass_energy.read(SimpleNamespace(emhass_active_bridge=obj,emhass_report=report),T-20) is None
