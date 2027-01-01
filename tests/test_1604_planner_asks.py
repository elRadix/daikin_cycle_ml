"""#1604: requests that wait for an answer, on the Today tab of the mounted Planner card."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from tests import test_652_planner_card as card
from tests.test_672_planner_settings_tab import _base
from tests.test_native_cards_responsive import _playwright

BROWSER = r"""
const fs = require('fs'), { chromium } = require('playwright');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(), out = {};
  for (const lang of D.langs) {
    const p = await b.newPage({ viewport: { width: 390, height: 900 }, deviceScaleFactor: 2 }), errors = [];
    p.on('pageerror', (e) => errors.push(e.message));
    // Keep script loading and screenshots out of the ticket countdown.
    await p.clock.install({ time: new Date((D.clock - 60) * 1000) });
    await p.clock.pauseAt(new Date(D.clock * 1000));
    await p.setContent('<body style="margin:0;font-family:sans-serif"></body>');
    for (const f of D.files) await p.addScriptTag({ path: f });
    const res = out[lang] = { errors };
    await p.evaluate(([D, lang]) => {
      const base = D.base, native = base.states[D.control].attributes.native_control;
      window.calls = []; window.ticket = 'a'; window.fail = false; window.version = 0;
      const el = window.el = document.createElement('daikin-planner-card');
      el.setConfig({ type: 'custom:daikin-planner-card' });
      document.body.append(el);
      window.push = (functions, more = {}, admin = true) => {
        const c = base.states[D.control], states = { ...base.states, 'climate.fixture': { entity_id: 'climate.fixture', state: 'heat', attributes: { friendly_name: 'Fixture heating' } } };
        states[D.control] = { ...c, last_updated: 'v' + (++window.version), attributes: { ...c.attributes, native_control: { ...native, functions,
          requested_modes: { room_temp_climate_start_stop: 'ask' }, ...more } } };
        el.hass = { states, entities: base.entities, devices: base.devices, config: base.config, language: lang, connected: true,
          locale: { language: lang }, user: { id: 'a', is_admin: admin },
          callWS: async (m) => { calls.push(m); if (window.fail && m.action === 'function_approve') throw new Error('no_current_proposal');
            if (m.action === 'planner_status') return { state: 'ready', configured: 'ask', ticket: 't', baseline: 0, requested: 1, unit: 'kelvin_delta', expires: D.clock + 9000 };
            return m.action === 'function_status' ? { ticket: window.ticket, service: 'climate.set_hvac_mode',
              payload: { entity_id: 'climate.fixture', hvac_mode: 'off' }, returning: false, expires: D.clock + (m.feature === 'cheap_hours_preheat' ? 11700 : 1800), feature: m.feature } : { ok: true }; } };
      };
      window.box = () => { const n = el.shadowRoot.querySelector('[data-asks]'); return n ? n.innerText : null; };
      window.hit = (what) => el.shadowRoot.querySelector(`[data-ask-answer="${what}"]`).click();
    }, [D, lang]);
    const box = () => p.evaluate(() => box()), wait = (ms = 60) => p.clock.runFor(ms);
    const ask = { room_temp_climate_start_stop: 'ask_pending' };
    const push = async (functions, more, admin) => { await p.evaluate((a) => push(...a), [functions, more, admin]); await wait(); };
    await push({}); res.none = await box();
    await push(ask, {}, false); res.guest = await box(); res.guestCalls = await p.evaluate(() => calls.filter((c) => String(c.action).startsWith('function_')).length);
    await push({ cheap_hours_preheat: 'ask_pending' }); res.plan = await box();
    if (lang === 'nl') await p.locator('daikin-planner-card').screenshot({ path: `${D.shots}/1845-timer.png` });
    await push(ask); res.asked = await box();
    if (lang === 'nl') await p.locator('daikin-planner-card').screenshot({ path: `${D.shots}/1604-asks.png` });
    await wait(65000); res.later = await box();
    res.fits = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
    await p.evaluate(() => { fail = true; hit('approve'); }); await wait(); res.failed = await box();
    await p.evaluate(() => { fail = false; hit('approve'); }); await wait(); res.approved = await box();
    res.sent = await p.evaluate(() => calls.filter((c) => c.action === 'function_approve'));
    await push(ask); res.refresh = await box();
    await wait(4100); res.done = await box();
    await push(ask); res.still = await box();
    await p.evaluate(() => { ticket = 'b'; }); await push(ask); res.fresh = await box();
    await p.evaluate(() => hit('decline')); await wait(); res.declined = await box();
    await p.evaluate(() => { ticket = 'c'; }); await push(ask); await wait(1800000); res.lapsed = await box();
    await push({}, { commissioning: { configured: 'ask', state: 'ready' } }); res.trim = await box();
    await p.evaluate(() => hit('approve')); await wait(); res.trimSent = await p.evaluate(() => calls.at(-1));
    res.timer = await p.evaluate(() => { el.remove(); return el._askTimer; });
    await p.close();
  }
  await b.close(); process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_answer_on_the_today_tab(hass, monkeypatch) -> None:
    # Do not keep the price-only Recorder fixture installed while Chromium runs.
    with monkeypatch.context() as setup_patch:
        base, setup = await _base(hass, setup_patch)
    ids = {row["translation_key"]: eid for eid, row in base["entities"].items()}
    base["states"][ids["control"]]["attributes"].setdefault("native_control", {})
    shots = card.SHOTS / "v2"
    shots.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=100, check=False, input=json.dumps({
        "files": [str(card.FRONT / f) for f in card.FILES], "base": base, "control": ids["control"], "langs": list(setup),
        "clock": card._clock(base), "shots": str(shots)}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    said = {"en": ("Approve", "On → Off", "30:00 left", "28:5"), "nl": ("Goedkeuren", "Aan → Uit", "Nog 30:00", "28:5"),
            "fr": ("Approuver", "Marche → Arrêt", "Encore 30:00", "28:5"), "it": ("Approva", "Acceso → Spento", "Ancora 30:00", "28:5"),
            "de": ("Genehmigen", "Ein → Aus", "Noch 30:00", "28:5"), "pl": ("Zatwierdź", "Włączone → Wyłączone", "Pozostało 30:00", "28:5")}
    assert set(out) == set(said)
    for lang, got in out.items():
        approve, change, left, later = said[lang]
        assert got["errors"] == [] and got["fits"], (lang, got)
        assert got["none"] is None and approve not in got["guest"] and got["guestCalls"] == 0
        assert all(text in got["asked"] for text in (approve, change, left, "Fixture heating")), got["asked"]
        assert later in got["later"] and approve in got["failed"]
        assert got["sent"][-1]["ticket"] == "a" and got["sent"][-1]["feature"] == "room_temp_climate_start_stop"
        assert approve + "\n" not in got["approved"] and got["approved"] == got["refresh"] != got["none"]
        assert got["done"] == got["still"] == got["none"]           # answered: it leaves the list and stays away
        assert approve in got["fresh"] and approve + "\n" not in got["declined"]
        assert got["lapsed"] == got["none"]    # half an hour has passed
        assert "3:15:00" in got["plan"] and "13:00–16:00 · " in got["plan"], got["plan"]      # #1845
        assert "0 K → 1 K" in got["trim"] and approve in got["trim"]
        assert (got["trimSent"]["action"], got["trimSent"]["ticket"]) == ("select_ask", "t")
        assert not got["timer"]


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
@pytest.mark.parametrize("switch_user", [False, True])
async def test_delayed_answer_does_not_hide_new_ask(hass, monkeypatch, tmp_path, switch_user):
    base, _ = await _base(hass, monkeypatch)
    ids = {row["translation_key"]: eid for eid, row in base["entities"].items()}
    script = r"""
const assert=require('node:assert/strict'),fs=require('fs'),{chromium}=require('playwright');
const D=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=> {
  const b=await chromium.launch();
  try {
    const p=await b.newPage({viewport:{width:390,height:900}});
    await p.clock.install({time:new Date(D.clock*1000)});
    const errors=[];p.on('pageerror', e=>errors.push(e.message));
    for(const f of D.files)await p.addScriptTag({path:f});
    await p.evaluate(D=>{
      const el=window.el=document.createElement('daikin-planner-card');el.setConfig({});document.body.append(el);
      window.calls=[];let version=0;const name='room_temp_climate_start_stop';
      window.push=(user,ticket)=>{
        const c=D.base.states[D.control], native=c.attributes.native_control||{};
        const states={...D.base.states,'climate.fixture':{state:'heat',attributes:{friendly_name:'Fixture heating'}}};
        states[D.control]={...c,last_updated:'v'+(++version),attributes:{...c.attributes,native_control:{...native,
          functions:{[name]:'ask_pending'},requested_modes:{[name]:'ask'}}}};
        el.hass={...D.base,states,language:'en',locale:{language:'en'},connected:true,user:{id:user,is_admin:true},
          callWS:async m=>{calls.push(m);if(m.action==='function_status')return {ticket,service:'climate.set_hvac_mode',
            payload:{entity_id:'climate.fixture',hvac_mode:'off'},returning:false,expires:D.clock+1800};
            if(m.action==='function_approve'&&m.ticket==='first')return new Promise(resolve=>window.finishOld=resolve);
            return {ok:true};}};
      };
      push('a','first');
    },D);
    const el=p.locator('daikin-planner-card');
    const approve=el.locator('[data-ask-answer="approve"]');
    await approve.waitFor();await approve.click();
    await p.waitForFunction(()=>typeof window.finishOld==='function');
    await p.evaluate(switchUser=>push(switchUser?'b':'a','second'),D.switch_user);
    await p.waitForFunction(()=>Object.values(el._asks.rows)[0]?.offer?.ticket==='second');
    await p.evaluate(()=>finishOld({ok:true}));
    await p.clock.runFor(100);
    assert.equal(await approve.count(),1,'new ticket must not inherit the old answer');
    assert.doesNotMatch(await el.locator('[data-asks]').innerText(),/Approved\. DCM/);
    await p.screenshot({path:D.shot,fullPage:true});
    await approve.click();
    await p.waitForFunction(()=>calls.some(c=>c.action==='function_approve'&&c.ticket==='second'));
    assert.deepEqual(await p.evaluate(()=>calls.filter(c=>c.action==='function_approve').map(c=>c.ticket)),['first','second']);
    assert.deepEqual(errors,[]);
  }finally{await b.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60, check=False,
        input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES], "base": base, "control": ids["control"],
                          "clock": card._clock(base), "switch_user": switch_user, "shot": str(tmp_path / "ask-race.png")}))
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_ask_click_drops_stale_queued_dispatch():
    script = r"""
const assert=require('node:assert/strict'); global.window=global; require(process.argv[1]);
const P=global.DaikinPlannerCardParts, name='room_temp_climate_start_stop';
let now=100000; Date.now=()=>now*1000; global.setTimeout=()=>0;
const el={getAttribute:()=> 'approve',closest:()=>({getAttribute:()=>name})};
(async()=> {
  for(const reason of ['entry','ticket','removed','offline','user','expired','detached','same']) {
    now=100000;const calls=[], offer={ticket:'one',expires:now+30};
    const ctx={rows:{[name]:{offer}}},pc={admin:true,entry:'first',user:'u'};
    const card={_pc:pc,_asks:ctx,isConnected:true,_hass:{connected:true,user:{id:'u',is_admin:true},
      callWS:async m=>calls.push(m)},_draw(){}};
    assert.equal(P.asks.click(card,el),true);
    if(reason==='entry')card._pc={...pc,entry:'second'};
    if(reason==='ticket')ctx.rows[name]={offer:{...offer,ticket:'two'}};
    if(reason==='removed')delete ctx.rows[name];
    if(reason==='offline')card._hass.connected=false;
    if(reason==='user')card._hass.user={id:'v',is_admin:true};
    if(reason==='expired')now+=30;
    if(reason==='detached')card.isConnected=false;
    if(reason==='same')ctx.rows[name]={offer,sending:true};
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(calls.length,reason==='same'?1:0,reason);
    if(reason==='same')assert.equal(ctx.rows[name].answered,'one');
  }
})().catch(err=>{console.error(err);process.exit(1)});
"""
    result = subprocess.run(["node", "-e", script, str(card.FRONT / "dcm-planner-asks.js")],
                            capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr
