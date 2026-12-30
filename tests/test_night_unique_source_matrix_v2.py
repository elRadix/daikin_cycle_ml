"""Actual HA entry uniqueness across setup variations and reconfigure collisions."""
import pytest
from custom_components.daikin_cycle_ml.const import DOMAIN
from tests.test_ha_quality_full_lifecycle import (
    _disable_options_reload, A, B, SIB, MODEL, OTHER_MODEL, STEPS,
    source, wizard, loaded, registry,
)

async def attempt(hass, kind, entity, model, reconfigure=None):
    flow=hass.config_entries.flow
    if reconfigure:
        result=await flow.async_init(DOMAIN,context={"source":"reconfigure","entry_id":reconfigure})
        if result["type"]!="menu":return result
        result=await flow.async_configure(result["flow_id"],{"next_step_id":"reconfigure_full"})
    else:
        result=await flow.async_init(DOMAIN,context={"source":"user"})
    if result["type"]!="form" or result.get("errors"):return result
    assert result["step_id"]=="user"
    result=await flow.async_configure(result["flow_id"],{"family":"epra","source_type":kind})
    if result["type"]!="form" or result.get("errors"):return result
    assert result["step_id"]=="model"
    result=await flow.async_configure(result["flow_id"],{"source_sensor":entity,"model":model,"attribute_mode":"auto"})
    for _ in range(12):
        if result["type"]!="form" or result.get("errors"):break
        assert result["step_id"] in STEPS,result
        result=await flow.async_configure(result["flow_id"],STEPS[result["step_id"]])
    await hass.async_block_till_done()
    return result

@pytest.mark.parametrize("case", ["same_source_different_model","same_source_auto_family","reconfigure_existing_source","reconfigure_distinct_source"])
async def test_unique_physical_source_across_setup_and_reconfiguration(hass,case):
    for entity,temp in ((A,7.5),(B,13.25),(SIB,16.0)):
        source(hass,entity,temp)
    try:
        first=await wizard(hass,"monolithic",A,MODEL)
        second=await wizard(hass,"monolithic",B,MODEL)
        a=loaded(hass,first["result"].entry_id)
        b=loaded(hass,second["result"].entry_id)
        assert a.entry_id!=b.entry_id
        existing={e.entry_id:dict(e.data) for e in hass.config_entries.async_entries(DOMAIN)}
        first_registry=registry(hass,a.entry_id);second_registry=registry(hass,b.entry_id)
        if case=="same_source_different_model":
            result=await attempt(hass,"monolithic",A,OTHER_MODEL)
        elif case=="same_source_auto_family":
            result=await attempt(hass,"auto",A,MODEL)
        elif case=="reconfigure_existing_source":
            result=await attempt(hass,"monolithic",B,MODEL,reconfigure=a.entry_id)
        else:
            result=await attempt(hass,"monolithic",SIB,MODEL,reconfigure=a.entry_id)
        actual={e.entry_id:dict(e.data) for e in hass.config_entries.async_entries(DOMAIN)}
        assert registry(hass,b.entry_id)==second_registry and actual[b.entry_id]==existing[b.entry_id]
        if case=="reconfigure_distinct_source":
            # Scope to identity acceptance, not the independently reported
            # reconfigure live reload bug.
            assert result["type"]=="abort" and result["reason"]=="reconfigure_successful"
            assert actual[a.entry_id]["source_sensor"]==SIB and len(actual)==2
            assert registry(hass,a.entry_id)==first_registry
        else:
            rejected=(result["type"]=="abort" and result.get("reason")!="reconfigure_successful"
                      or result["type"]=="form" and bool(result.get("errors")))
            assert rejected and actual==existing, (case,result["type"],result.get("reason"),
                result.get("errors"),[d.get("source_sensor") for d in actual.values()])
            assert registry(hass,a.entry_id)==first_registry
    finally:
        for e in list(hass.config_entries.async_entries(DOMAIN)):
            await hass.config_entries.async_remove(e.entry_id)
        await hass.async_block_till_done()



async def test_concurrent_finalization_rejects_second_same_source(hass):
    """Two genuine wizards may coexist; only one may commit a source."""
    import asyncio
    source(hass,A,7.5)
    flow=hass.config_entries.flow

    async def finalize_form():
        r=await flow.async_init(DOMAIN,context={"source":"user"})
        r=await flow.async_configure(r["flow_id"],{"family":"epra","source_type":"monolithic"})
        r=await flow.async_configure(r["flow_id"],{"source_sensor":A,"model":MODEL,"attribute_mode":"auto"})
        while r["step_id"]!="finalize":
            r=await flow.async_configure(r["flow_id"],STEPS[r["step_id"]])
        return r["flow_id"]

    a,b=await finalize_form(),await finalize_form()
    try:
        outcomes=await asyncio.gather(flow.async_configure(a,{}),flow.async_configure(b,{}))
        await hass.async_block_till_done()
        assert sum(r["type"]=="create_entry" for r in outcomes)==1
        assert sum(r["type"]=="abort" for r in outcomes)==1
        entries=hass.config_entries.async_entries(DOMAIN)
        assert len(entries)==1 and entries[0].data["source_sensor"]==A
    finally:
        for entry in list(hass.config_entries.async_entries(DOMAIN)):
            await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()


@pytest.mark.parametrize("mapping,prefix,expected", [
    ({}, None, None),
    (None, None, None),
    ({"lwt": None}, None, None),
    ({"lwt": "sensor.bridge_lwt", "optional": None}, None, "p1p2-map:sensor.bridge_lwt"),
    ({}, 12, None),
    ({}, "", "p1p2:"),
])
def test_p1p2_identity_absent_mapping_or_prefix(mapping, prefix, expected):
    """Missing or unusable identity cannot alias a genuine manually mapped or unprefixed bridge."""
    from custom_components.daikin_cycle_ml.config_flow import _source_identity
    assert _source_identity({"source_type": "p1p2", "p1p2_map": mapping, "p1p2_prefix": prefix}) == expected


async def test_finalize_without_source_identity_does_not_invent_unique_id(hass):
    """Legacy partially populated wizard state can finish without a fabricated source key."""
    from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLConfigFlow
    flow = DaikinCycleMLConfigFlow()
    flow.hass = hass
    flow.context = {"source": "user"}
    flow._data = {"model": MODEL, "source_type": "monolithic", "source_sensor": ""}
    flow._options = {}
    result = await flow.async_step_finalize({})
    assert result["type"] == "create_entry"
    assert result["data"] == flow._data
    assert flow.context.get("unique_id") is None
