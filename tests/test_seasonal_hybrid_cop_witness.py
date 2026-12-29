"""Hybrid COP samples cannot label missing boiler demand as heat-pump-only."""
from types import SimpleNamespace
import time
import pytest
from custom_components.daikin_cycle_ml.const import (
    ATTR_BOILER_OPERATION_DEMAND, ATTR_BOILER_DHW_DEMAND, ATTR_IU_OPERATION_MODE,
)
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_697_cop_sample_regressions import _coord, _snap, ATTRS


@pytest.mark.parametrize("mode",["heating","dhw"])
async def test_interval_cop_does_not_insert_unqualified_gas_contribution(mode):
    db=CycleDB(":memory:")
    try:
        await db.async_initialize()
        now=time.time()-1000
        c=_coord(db)
        c.entry=SimpleNamespace(data={"model":"evlq08cv3"})
        attrs=dict(ATTRS)
        role=ATTR_BOILER_OPERATION_DEMAND if mode=="heating" else ATTR_BOILER_DHW_DEMAND
        attrs[ATTR_BOILER_DHW_DEMAND if mode=="heating" else ATTR_BOILER_OPERATION_DEMAND]=False
        unknown=_snap(now,is_hybrid=True,mode=mode,attrs=attrs)
        await c._maybe_collect_cop_sample(now,unknown)
        assert not await db.async_fetch_cop_samples(), "unqualified gas contribution stored as pure heat pump COP"
        known=_snap(now+301,is_hybrid=True,mode=mode,attrs=attrs|{role:False})
        await c._maybe_collect_cop_sample(now+301,known)
        rows=await db.async_fetch_cop_samples()
        assert len(rows)==1 and rows[0]["cop"]==4.0 and rows[0]["boiler_active"]==0
        # Confirmed cofire retains its historical flags (not a pure COP row).
        active=_snap(now+602,is_hybrid=True,mode=mode,attrs=attrs|{role:True},boiler_active=True,
                     boiler_heat_active=mode=="heating",boiler_dhw_active=mode=="dhw")
        await c._maybe_collect_cop_sample(now+602,active)
        rows=await db.async_fetch_cop_samples()
        assert len(rows)==2 and any(r["boiler_active"]==1 for r in rows)
    finally:
        await db.async_close()


@pytest.mark.parametrize("mode",["heating","dhw"])
def test_cycle_weighted_cop_does_not_use_unknown_gas_contribution(mode):
    c=_coord(None)
    c.entry=SimpleNamespace(data={"model":"evlq08cv3"})
    c.indoor_temp_entity=None
    c.detector.snapshot=lambda:{"mode":mode}
    c._cycle_lwt_count=c._cycle_lwt_sum=0
    c._cycle_indoor_count=c._cycle_indoor_sum=0
    c._cycle_cop_count=c._cycle_cop_w_sum=c._cycle_cop_weight_sum=c._cycle_cop_sq_w_sum=0
    c._read_power_w=lambda:1000
    now=time.time()
    role=ATTR_BOILER_OPERATION_DEMAND if mode=="heating" else ATTR_BOILER_DHW_DEMAND
    attrs=dict(ATTRS)|{ATTR_IU_OPERATION_MODE:"Heating" if mode=="heating" else "DHW",
        ATTR_BOILER_DHW_DEMAND if mode=="heating" else ATTR_BOILER_OPERATION_DEMAND:False}
    unknown=_snap(now,is_hybrid=True,mode=mode,attrs=attrs,cop_source="cop_sensor",cop_sensor_report_ts=now)
    c._accumulate_cycle_samples(attrs,boiler_on=False,snap=unknown)
    assert c._cycle_cop_count==0, "unknown boiler demand contaminates cycle power-weighted COP"
    known=_snap(now+30,is_hybrid=True,mode=mode,attrs=attrs|{role:False},cop_source="cop_sensor",cop_sensor_report_ts=now+30)
    c._accumulate_cycle_samples(attrs|{role:False},boiler_on=False,snap=known)
    assert c._cycle_cop_count==1 and c._cycle_cop_w_sum==4000
    c._accumulate_cycle_samples(attrs|{role:True},boiler_on=True,snap=known)
    assert c._cycle_cop_count==1



async def test_unknown_dhw_gap_write_failure_breaks_live_continuity(monkeypatch):
    db=CycleDB(":memory:")
    try:
        await db.async_initialize()
        now=time.time()-1000
        c=_coord(db)
        c.entry=SimpleNamespace(data={"model":"evlq08cv3"})
        attrs=dict(ATTRS)|{ATTR_BOILER_OPERATION_DEMAND:False}
        c._cop_power_prev=("old",1,2)
        c._ml_shadow_dhw_endpoint=object()
        seen=[]
        async def fail(row):
            seen.append(row)
            return "failed"
        monkeypatch.setattr(db,"async_store_cop_sample",fail)
        await c._maybe_collect_cop_sample(now,_snap(now,is_hybrid=True,mode="dhw",attrs=attrs))
        assert seen==[{"ts":now,"dhw_meter_gap":True}]
        assert c._cop_power_prev is None and c._ml_shadow_dhw_endpoint is None
        assert c._observed_dhw_meter_gap_ts==now and c._last_cop_sample_ts==0
    finally:
        await db.async_close()
