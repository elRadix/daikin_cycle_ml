"""Measured electricity survives missing boiler demand; shared heat stays unknown."""
import asyncio
from datetime import datetime, UTC
from types import SimpleNamespace
import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_BIVALENT_OPERATION, ATTR_BOILER_OPERATION_DEMAND, ATTR_BOILER_DHW_DEMAND,
    ATTR_FLOW_SENSOR, ATTR_INLET_WATER_R4T, ATTR_LEAVING_WATER_AFTER_BUH,
)
from custom_components.daikin_cycle_ml.engine.thermal import boiler_active_from_attrs, boiler_signals_trusted
from custom_components.daikin_cycle_ml.storage import report_builder, report_query
from tests.test_508_period_reports_coordinator import _coord, _mk_db

async def hybrid_day_preserves_unattributed_mode(tmp_path, boiler_mode):
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.entry = SimpleNamespace(data={"model":"evlq08cv3"})
        c._energy_day_key = "2026-12-21"
        c._last_energy_tick_ts = datetime(2026,12,21,12,tzinfo=UTC).timestamp()
        c.detector = SimpleNamespace(state="running")
        assert c._is_hybrid_install()
        for mode in ("heating", "dhw"):
            attrs = {ATTR_FLOW_SENSOR:15, ATTR_LEAVING_WATER_AFTER_BUH:36,
                ATTR_INLET_WATER_R4T:28, ATTR_BOILER_OPERATION_DEMAND: boiler_mode == mode == "heating",
                ATTR_BOILER_DHW_DEMAND: boiler_mode == mode == "dhw"}
            if boiler_mode == "missing" and mode == "heating":
                attrs.pop(ATTR_BOILER_OPERATION_DEMAND)
            on = boiler_active_from_attrs(attrs) and boiler_signals_trusted(SimpleNamespace(is_hybrid=True))
            start = c._last_energy_tick_ts
            for i in range(1,121):
                c._tick_energy(attrs,start+i*30,mode,1000,None,boiler_on=on)
        await c._persist_energy_acc()
        await report_builder.build_reports(db,today="2026-12-22")
        row = await report_query.get_report(db._require(),period_type="day",key="2026-12-21",include_days=True)
        uncertain = "heating" if boiler_mode == "missing" else boiler_mode
        verified = "dhw" if uncertain == "heating" else "heating"
        assert row["by_mode"][uncertain]["th_kwh"] is None
        assert row["by_mode"][uncertain]["cop"] is None
        assert row["by_mode"][verified]["th_kwh"] == 8.37
        assert row["by_mode"][verified]["el_kwh"] == 1
        assert row["data"]["el_kwh"] == 2
    finally:
        await db.async_close()
        await asyncio.sleep(.05)




async def test_missing_space_boiler_report_does_not_certify_HP_heat(tmp_path):
    await hybrid_day_preserves_unattributed_mode(tmp_path, "missing")


@pytest.mark.parametrize("mode", ["heating","dhw"])
@pytest.mark.parametrize(("demand","known"),[
    (False,True),(0,True),(0.0,True),(" OFF ",True),("false",True),("0",True),("no",True),
    (True,False),(1,False),("ON",False),(None,False),("unknown",False),
    ("unavailable",False),("garbage",False),
])
def test_evlq_report_explicit_zero_is_distinct_from_unknown_or_active(mode,demand,known):
    c = _coord()
    c.entry = SimpleNamespace(data={"model":"evlq08cv3"})
    c.detector = SimpleNamespace(state="running")
    c._last_energy_tick_ts = 1000000.0
    role = ATTR_BOILER_OPERATION_DEMAND if mode == "heating" else ATTR_BOILER_DHW_DEMAND
    attrs = {ATTR_FLOW_SENSOR:15, ATTR_INLET_WATER_R4T:28, ATTR_LEAVING_WATER_AFTER_BUH:36,
        ATTR_BOILER_OPERATION_DEMAND:False, ATTR_BOILER_DHW_DEMAND:False, role:demand}
    on = boiler_active_from_attrs(attrs) and boiler_signals_trusted(SimpleNamespace(is_hybrid=True))
    c._tick_energy(attrs,1000030.0,mode,1000,None,boiler_on=on)
    acc = c._ensure_energy_acc()
    assert acc[mode]["el"] == pytest.approx(1/120)
    assert (acc[mode]["th"] > 0) is known
    assert (mode in c._unattributed_heat_modes()) is not known


@pytest.mark.parametrize(("model","bivalent","mode","unknown"),[
    ("epra12eav3",False,"heating",False),   # template drift does not create hybrid
    ("epra12eav3",True,"heating",True),     # explicit bivalent source, missing boiler report
    ("evlq08cv3",False,"heating",True),
    ("evlq08cv3",False,"dhw",True),
    ("evlq08cv3",False,"cooling",False),   # no new rule for cooling
])
def test_missing_demand_scope_preserves_all_electric_and_cooling(model,bivalent,mode,unknown):
    c = _coord()
    c.entry = SimpleNamespace(data={"model":model})
    c.detector = SimpleNamespace(state="running")
    c._last_energy_tick_ts = 1000000.0
    attrs = {ATTR_FLOW_SENSOR:15, ATTR_INLET_WATER_R4T:28, ATTR_LEAVING_WATER_AFTER_BUH:20 if mode=="cooling" else 36,
             ATTR_BIVALENT_OPERATION:bivalent}
    c._tick_energy(attrs,1000030.0,mode,1000,None,boiler_on=False)
    assert (mode in c._unattributed_heat_modes()) is unknown
    assert c._ensure_energy_acc()[mode]["el"] == pytest.approx(1/120)
