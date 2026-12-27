"""Contract identity, tariff source selection and native Planner switch."""
from __future__ import annotations

import json
import subprocess

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import card_setup
from custom_components.daikin_cycle_ml.energy_setup import _entities
from custom_components.daikin_cycle_ml.engine import be_price_sources as bs
from custom_components.daikin_cycle_ml.engine import energy_detect as ed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_672_planner_settings_tab import _base, _playwright, card


def _row(entry, role, **kwargs):
    return {"entity_id": f"sensor.{entry}_{role}", "platform": bs.DOMAIN, "translation_key": role,
            "unique_id": f"{entry}_{role}", "config_entry_id": entry, "device_id": f"dev_{entry}",
            "contract_device": True, **kwargs}


def test_select_exact_contract():
    assert ed.detect(None, [])["lines"]["import_price"]["status"] == "missing"
    a, ae = _row("a", "current_price", device_name="House"), _row("a", "injection_price")
    b, be = _row("b", "current_price"), _row("b", "injection_price")
    wrong = _row("b", "injection_price_peak")
    rows = [a, ae, b, be, wrong]
    assert len(bs.contracts(rows)) == 2
    assert ed.detect(None, rows)["lines"]["import_price"]["status"] == "missing"
    prefs = {"energy_sources": [{"type": "grid", "flow_from": [{"stat_energy_from": "sensor.grid",
             "entity_energy_price": a["entity_id"]}], "flow_to": [{"stat_energy_to": "sensor.export"}]}]}
    lines = ed.detect(prefs, rows)["lines"]
    assert lines["import_price"]["all_in"] is True
    assert lines["import_price"]["provider_domain"] == bs.DOMAIN
    assert lines["export_price"]["entity"] == ae["entity_id"]
    assert lines["export_price"]["from"] == "integration"
    lines = ed.detect(prefs, rows, overrides={"energy_import_price": b["entity_id"],
                                             "energy_export_price": be["entity_id"]})["lines"]
    assert lines["import_price"]["entity"] == b["entity_id"]
    assert lines["export_price"]["entity"] == be["entity_id"]
    assert lines["export_price"]["provider"] == bs.PROVIDER
    lines = ed.detect(prefs, rows, overrides={"energy_import_price": b["entity_id"],
                                             "energy_export_price": ae["entity_id"]})["lines"]
    assert lines["export_price"]["status"] == "missing" and "entity" not in lines["export_price"]
    lines = ed.detect(prefs, rows, overrides={"energy_import_price": b["entity_id"],
                                             "energy_export_price": "sensor.other"})["lines"]
    assert lines["export_price"]["entity"] == "sensor.other"
    lines = ed.detect(prefs, rows, overrides={"energy_import_price": wrong["entity_id"]})["lines"]
    assert lines["import_price"]["status"] == "missing" and "entity" not in lines["import_price"]
    lines = ed.detect(prefs, rows, overrides={"energy_not_used": ["export_price"]})["lines"]
    assert lines["export_price"]["status"] == "not_used"
    lines = ed.detect(prefs, [a], overrides={"energy_export_price": "sensor.other"})["lines"]
    assert lines["export_price"]["entity"] == "sensor.other"
    assert bs.contracts([a])[0]["export_entity"] is None


def test_reject_ambiguous_or_wrong_identity():
    a = _row("a", "current_price")
    for key, value in (("contract_device", False), ("config_entry_id", ""), ("config_entry_id", None),
                       ("device_id", None), ("device_id", ""), ("platform", "mqtt"), ("translation_key", None),
                       ("translation_key", "peak"), ("unique_id", "a_other"), ("entity_id", "number.price")):
        assert bs.contracts([{**a, key: value}]) == []
    ae = _row("a", "injection_price")
    assert bs.contracts([a, {**a, "entity_id": "sensor.duplicate"}]) == []
    assert bs.contracts([a, ae, {**ae, "entity_id": "sensor.duplicate"}]) == []
    assert bs.contracts([a, {**ae, "device_id": "wrong_device"}])[0]["export_entity"] is None


async def test_real_registry(hass):
    entry = MockConfigEntry(domain=bs.DOMAIN, title="Main contract", data={})
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id,
        identifiers={(bs.DOMAIN, entry.entry_id)}, name="Home", manufacturer="Supplier")
    registry = er.async_get(hass)
    for role in ("current_price", "injection_price"):
        registry.async_get_or_create("sensor", bs.DOMAIN, f"{entry.entry_id}_{role}", config_entry=entry,
                                     device_id=device.id, translation_key=role)
    disabled = registry.async_get_or_create("sensor", bs.DOMAIN, "bad", config_entry=entry,
                                             disabled_by=er.RegistryEntryDisabler.USER)
    missing = registry.async_get_or_create("sensor", bs.DOMAIN, "no_device", config_entry=entry)
    rows = _entities(hass)
    assert disabled.entity_id not in {r["entity_id"] for r in rows}
    assert next(r for r in rows if r["entity_id"] == missing.entity_id)["contract_device"] is False
    (contract,) = bs.contracts(rows)
    assert contract["name"] == "Home" and contract["supplier"] == "Supplier"
    assert contract["import_entity"] != contract["export_entity"]
    dr.async_get(hass).async_update_device(device.id, name_by_user="Renamed")
    assert bs.contracts(_entities(hass))[0]["name"] == "Renamed"
    unrelated = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id,
        identifiers={(bs.DOMAIN, "wrong-id")})
    wrong = registry.async_get_or_create("sensor", bs.DOMAIN, "wrong-uid", config_entry=entry,
                                        device_id=unrelated.id, translation_key="current_price")
    assert not next(r for r in _entities(hass) if r["entity_id"] == wrong.entity_id)["contract_device"]



@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_mounted_contract_selector(hass, monkeypatch):
    # Real mounted card and actual setup response, with three registered synthetic contracts.
    for tag, name in (("a", "First"), ("b", "Second"), ("c", "<Third>")):
        entry = MockConfigEntry(domain=bs.DOMAIN, title=name, data={})
        entry.add_to_hass(hass)
        dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id,
            identifiers={(bs.DOMAIN, entry.entry_id)}, name=name, manufacturer=f"Supplier {tag.upper()}")
        for key, prefix in (("current_price", "tariff"), ("injection_price", "injection")):
            if key == "injection_price" and tag == "c":
                continue
            er.async_get(hass).async_get_or_create("sensor", bs.DOMAIN, f"{entry.entry_id}_{key}", config_entry=entry,
                device_id=dev.id, translation_key=key, suggested_object_id=f"{prefix}_{tag}")
    former_field = card_setup.field_value
    previous_exports = iter(("sensor.injection_a", None, "sensor.other"))
    def field(coord, key):
        return next(previous_exports, None) if key == "energy_export_price" else former_field(coord, key)
    monkeypatch.setattr(card_setup, "field_value", field)
    base, setup = await _base(hass, monkeypatch)
    assert any(r["rules"].get("be_price_previous_export") == "sensor.injection_a" for r in setup.values())
    assert any("be_price_previous_export" not in r["rules"] for r in setup.values())
    choices = setup["en"]["rules"]["be_price_contracts"]
    assert {c["import_entity"] for c in choices} == {"sensor.tariff_a", "sensor.tariff_b", "sensor.tariff_c"}
    for response in setup.values():
        assert response["rules"]["be_price_contracts"] == choices
        for f in response["fields"]:
            if f["key"] == "energy_import_price":
                f.update(value="sensor.tariff_a", set=True)
            if f["key"] == "energy_export_price":
                f.update(value="sensor.injection_a", set=True)
    for c in choices:
        for eid in (c["import_entity"], c["export_entity"]):
            if eid:
                base["states"][eid] = {"entity_id": eid, "state": "0.12", "attributes": {"unit_of_measurement": "€/kWh"}}
    run = r"""
const {chromium}=require('playwright'), fs=require('fs');
const D=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{ const b=await chromium.launch(), out={};
for(const lang of Object.keys(D.setup)){
  const p=await b.newPage({viewport:{width:390,height:1600}});
  await p.clock.setFixedTime(new Date(D.clock*1000));
  await p.setContent('<html><body style="margin:0"><div id="mount"></div></body></html>');
  await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement{});customElements.define('ha-form',class extends HTMLElement{});"});
  for(const src of D.files) await p.addScriptTag({content:fs.readFileSync(src,'utf8')});
  out[lang]=await p.evaluate(async ({base,setup,lang})=>{
    const wait=ms=>new Promise(r=>setTimeout(r,ms)), calls=[], response=setup[lang];
    const el=document.createElement('daikin-planner-card');el.setConfig({language:lang});
    document.querySelector('#mount').append(el);
    window.DaikinPlannerCardParts.settings.RELOAD_MS.splice(0,99,10,20,30);
    el.hass={...base,language:lang,locale:{language:lang},user:{is_admin:true},callWS:async(m)=>{
      if(m.service==='get_card_setup')return {response:JSON.parse(JSON.stringify(response))};
      if(m.service==='set_card_settings'){
        calls.push(m.service_data.settings);
        for(const f of response.fields)if(f.key in m.service_data.settings){f.value=m.service_data.settings[f.key];f.set=f.value!==null;}
      }return {response:{changed:[]}};
    }};
    await wait(100);const q=s=>el.shadowRoot.querySelector(s);
    q('[data-planner-settings]').click();await wait(100);
    const select=()=>q('[data-sf="be_contract"]');
    const surchargeDisabled=q('[data-sf="price_adder"]').disabled; const first=select().value, options=Array.from(select().options).map(o=>o.textContent);
    const choose=async value=>{const s=select();s.value=value;s.dispatchEvent(new Event('change',{bubbles:true,composed:true}));await wait(20)};
    await choose('sensor.tariff_b');const unsaved=calls.length;
    q('[data-st="save"]').click();await wait(160);
    await choose('sensor.tariff_c');q('[data-st="save"]').click();await wait(160);
    return {first,options,unsaved,calls,surchargeDisabled,selected:select().value};
  },{base:D.base,setup:D.setup,lang});await p.close();
}await b.close();process.stdout.write(JSON.stringify(out));})().catch(e=>{console.error(e);process.exit(1)});
"""
    result = subprocess.run(["node", "-e", run], capture_output=True, text=True, timeout=100, check=False,
        input=json.dumps({"files": [str(card.FRONT / "dcm-setup.js"), *[str(card.FRONT / f) for f in card.FILES]],
                          "clock": card._clock(base), "base": base, "setup": setup}))
    assert result.returncode == 0, result.stderr
    for case in json.loads(result.stdout).values():
        assert case["first"] == "sensor.tariff_a"
        assert any("Supplier C · <Third>" in name for name in case["options"])
        assert case["unsaved"] == 0 and case["surchargeDisabled"]
        assert case["calls"] == [{"energy_import_price": "sensor.tariff_b", "energy_export_price": "sensor.injection_b"},
                                 {"energy_import_price": "sensor.tariff_c", "energy_export_price": None}]
        assert case["selected"] == "sensor.tariff_c"
