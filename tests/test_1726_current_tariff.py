"""The active provider interval is independent of every modelled hourly mean (#1726)."""
from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import plan_tariff_evidence as pe
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from tests import test_652_planner_card as card
from tests.test_652_plan_builder import NOON
from tests.test_zonneplan_2026_12 import rows


async def test_fixture(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    price = er.async_get(hass).async_get_or_create(
        "sensor", "zonneplan_one", "quarter_tariff", translation_key="current_quarter_hourly_electricity_tariff").entity_id
    start = datetime.fromtimestamp(NOON - 12 * 3600, UTC)
    rates = [2000000] * 192
    rates[48:52] = [1500000, 1800000, 2500000, 3300000]
    hass.states.async_set(price, "0.15", {"unit_of_measurement": "EUR/kWh", "forecast": rows(start, 900, rates)})

    async def hook(c: Any) -> None:
        c.energy_setup["lines"]["import_price"] = {"status": "found", "entity": price}
        monkeypatch.setattr(pb.time, "time", lambda: NOON)

    base = await card._states(hass, monkeypatch, hook=hook, savings=False)
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    plan = base["states"][pid]["attributes"]
    assert plan["price_kind"] == "dynamic"
    assert plan["price"][12]["v"] == .2275
    assert NOON in plan["price_evidence"]["verified_price_ts"]
    assert plan["rolling"]["price_now"] == .15
    current = plan["rolling"]["price_evidence"]
    assert current["current_status"] == "confirmed"
    assert current["current_valid_from"] == NOON
    assert current["current_valid_until"] == NOON + 900
    assert plan["price"][12]["v"] == .2275
    assert "price_now" not in plan["outlook"]

    # The current tile and hourly timeline must remain separate in all six locales.
    cases = {lang: {**base, "lang": lang, "clock": NOON + 60} for lang in card.LANGS}
    for key, clock in (("boundary", NOON + 900), ("older", NOON + 1801), ("future", NOON - 1)):
        cases[key] = {**base, "lang": "en", "clock": clock}
    for key in ("unconfirmed", "legacy", "mismatch", "tampered", "bad_bounds", "wrong_kind"):
        invalid = copy.deepcopy(base)
        proof = invalid["states"][pid]["attributes"]["rolling"]["price_evidence"]
        if key == "unconfirmed":
            proof["current_status"] = "unconfirmed"
        elif key == "legacy":
            proof.pop("current_valid_until")
        elif key == "mismatch":
            proof["currency"] = "GBP"
        elif key == "tampered":
            proof["current_rate"] = .99
        elif key == "bad_bounds":
            proof["current_valid_until"] = NOON + 999
        else:
            invalid["states"][pid]["attributes"]["rolling"]["price_kind"] = "entity"
        cases[key] = {**invalid, "lang": "en", "clock": NOON + 60}
    flat = copy.deepcopy(base)
    flat["states"][pid]["attributes"]["price_kind"] = "entity"
    flat["states"][pid]["attributes"]["rolling"]["price_kind"] = "entity"
    cases["flat"] = {**flat, "lang": "en", "clock": NOON + 60}
    cases["flat_expired"] = {**flat, "lang": "en", "clock": NOON + 900}
    rendered = card._node(cases)
    assert "15" in rendered["cases"]["flat"]["model"]["tiles"][2]["v"]
    assert "12:15" in rendered["cases"]["flat"]["model"]["tiles"][2]["sub"]
    for lang in card.LANGS:
        value = rendered["cases"][lang]["model"]["tiles"][2]
        assert "15" in value["v"] and "23" not in value["v"]
        assert "12:15" in value["sub"]
        td = rendered["i18n"][lang]["td"]
        assert td["price_until"].replace("{until}", "12:15") in card._text(rendered["cases"][lang]["html"]["today"])
    for key in set(cases) - set(card.LANGS) - {"flat"}:
        assert rendered["cases"][key]["model"]["tiles"][2]["v"] == "—", key
        assert "Price now —" in card._text(rendered["cases"][key]["html"]["today"]), key


@pytest.mark.parametrize("width", [900, 3600])
@pytest.mark.parametrize("value", [-.07, 0., .3])
async def test_bounded_provider_interval(hass: HomeAssistant, width: int, value: float) -> None:
    # The second real occurrence of 02:00: epoch intervals, not repeated wall labels.
    start = datetime(2026, 10, 25, 2, tzinfo=ZoneInfo("Europe/Brussels"), fold=1).timestamp()
    eid = er.async_get(hass).async_get_or_create("sensor", "zonneplan_one", "tariff").entity_id
    attrs = {"unit_of_measurement": "EUR/kWh", "forecast": rows(datetime.fromtimestamp(start, UTC), width,
                                                                  [int(value * 1e7), 1000000])}
    hass.states.async_set(eid, str(value), attrs)
    quote = pe.snapshot(hass, eid)
    assert quote is not None
    proof = pe.evidence(quote, {}, "EUR", [], {}, start + 1, dynamic=True)
    assert proof["current_rate"] == value and proof["current_status"] == "confirmed"
    assert proof["current_valid_from"] == start and proof["current_valid_until"] == start + width
    # Exactly the boundary: the old state cannot attest a different interval.
    for now in (start - 1, start + width, start + 2 * width):
        assert pe.evidence(quote, {}, "EUR", [], {}, now, dynamic=True)["current_status"] == "unconfirmed"
    hass.states.async_set(eid, "0.99", attrs)
    mismatch = pe.snapshot(hass, eid)
    assert mismatch is not None
    assert pe.evidence(mismatch, {}, "EUR", [], {}, start + 1, dynamic=True)["current_status"] == "unconfirmed"
    assert not pe.unchanged(hass, quote)


def test_quarter_expiry_in_chromium() -> None:
    """The mounted card retires the active quarter without any HA event."""
    import json
    import subprocess

    from tests.test_1712_planner_tariff_display import _case
    from tests.test_native_cards_responsive import _playwright

    if not _playwright():
        pytest.skip("Playwright unavailable")
    c = _case("en")
    attrs = c["states"]["sensor.daikin_cycle_ml_plan"]["attributes"]
    now = c["clock"]
    lo = now - 120
    attrs["rolling"] = {"start": now, "now": now, "end": now + 86400, "price_kind": "dynamic", "price_now": -.07,
                        "price_evidence": {"status": "confirmed", "currency": "EUR", "current_status": "confirmed",
                                           "current_rate": -.07, "current_valid_from": lo, "current_valid_until": lo + 900}}
    js = """
const assert=require('node:assert/strict'),fs=require('fs'),{chromium}=require('playwright');
const D=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{
  const b=await chromium.launch(process.env.DCM_TEST_CHROMIUM ? {executablePath:process.env.DCM_TEST_CHROMIUM,
    args:['--no-sandbox','--no-zygote','--single-process']} : {});
  try{
    const p=await b.newPage({viewport:{width:390,height:900}}), errors=[];
    p.on('pageerror',e=>errors.push(e.message));
    await p.clock.install({time:new Date(D.c.clock*1000)});
    await p.clock.pauseAt(new Date(D.c.clock*1000+1000));
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,'utf8')});
    await p.evaluate(c=>{
      const el=document.createElement('daikin-planner-card');el.setConfig({language:'en'});document.body.appendChild(el);
      el.hass={...c,connected:true,user:{is_admin:false,id:'fixture'}};
    },D.c);
    const card=p.locator('daikin-planner-card');
    const read=()=>card.evaluate(e=>({tile:e._m.today.detailsKpis[0], price:e._m.tl.price.find(r=>r.v!==null)?.v}));
    let before=await read();assert.match(before.tile.v,/-€0.07/);assert.match(before.tile.sub,/13:15/);assert.equal(before.price,.3);
    await p.clock.fastForward(780*1000);
    const after=await read();assert.equal(after.tile.v,'—');assert.equal(after.price,.3);assert.deepEqual(errors,[]);
  }finally{await b.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
    result = subprocess.run(["node", "-e", js],
                            input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES], "c": c}),
                            capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr


async def test_dynamic_other_provider_rejects_nonmatching_or_ambiguous_live_claim(hass: HomeAssistant) -> None:
    from tests.test_1494_plan_tariff_evidence import row

    eid = er.async_get(hass).async_get_or_create("sensor", "nordpool", "current_tariff").entity_id
    for state, prices in (("0.21", [row(0, .2)]), ("nan", [row(0, .2)]),
                          ("0.2", [row(0, .2), row(0, .3)])):
        hass.states.async_set(eid, state, {"unit_of_measurement": "EUR/kWh", "raw_today": prices})
        quote = pe.snapshot(hass, eid)
        assert quote is not None
        proof = pe.evidence(quote, {}, "EUR", [], {}, 60, dynamic=True)
        assert proof["current_status"] == "unconfirmed" and "current_rate" not in proof
