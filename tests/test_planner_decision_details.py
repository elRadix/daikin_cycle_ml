"""Read-only interval explanations and independently recorded forecast outcomes."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from tests import test_652_planner_card as card
from tests.test_643_planner import H, _plan
from tests.test_1712_planner_tariff_display import _case


def test_model_exposes_exact_comparative_solution() -> None:
    hours = [k * H for k in range(24)]
    p = _plan(hours, lambda k: .12 if k < 4 else .30, lambda k: 3., cop_at=lambda _: 4.)
    assert p is not None and p['ok']
    assert p['hp_plan'][0]['kw'] > p['hp_plan'][0]['flat_kw'] and p['hp_plan'][0]['cop'] < 4.    # more heat, lower COP (#1839)
    assert p['hp_plan'][-1]['cop'] == 4.
    assert all(r['flat_kw'] >= 0 for r in p['hp_plan'])
    assert any(r['flat_kw'] != r['kw'] for r in p['hp_plan'])


def _render(monkeypatch, cases):
    monkeypatch.setattr(card, 'RUNNER', card.RUNNER.replace(
        'for (const tab of D.tabs) res.html[tab] = full(M.buildModel(hass, c.cfg || {}, { tab, clock }));',
        "for (const tab of D.tabs) { const ui = {tab,clock,hour:c.hour ?? 15,planDay:c.planDay}; "
        "const m = M.buildModel(hass,c.cfg||{},ui); if (m.status === 'ok') P.plan.prepare(m,m.planAttributes,ui); "
        "res.html[tab] = full(m); }").replace("language: c.lang, locale:", "connected: c.connected, language: c.lang, locale:"))
    return card._node(cases)['cases']


def _details_case(lang='en'):
    c = _case(lang, house={'ok': True, 'target_c': 21., 'band_k': [.5, 1.], 'cop': 'measured'})
    a = c['states']['sensor.daikin_cycle_ml_plan']['attributes']
    t = a['price'][15]['ts']
    a.update(hp_plan=[{'ts': t, 'kw': 1.6, 'cop': 4.2, 'flat_kw': .7}],
             room_plan=[{'ts': t + H, 'v': 21.3}],
             solar=[{'ts': t, 'kw': 2.4}], spare=[{'ts': t, 'kw': .8}],
             actions=[{'kind': 'preheat', 'start': t, 'end': t + H, 'basis': 'modelled'}])
    c['hw'] = hw_id = 'sensor.daikin_cycle_ml_dhw_usage'
    c['entities'][hw_id] = {'platform': 'daikin_cycle_ml', 'translation_key': 'dhw_usage', 'device_id': 'test'}
    c['states'][hw_id] = {'state': '4', 'attributes': {'learning_v2': {'prospective': {
        'basis': 'prospective_inferred_draws', 'current_epoch': {'days': 2, 'predictions': 3, 'draws': 4,
            'hits': 2, 'precision': .667, 'recall': .5, 'mae': 1.2}, 'maturation_days': 3,
        'pending': 1, 'missing': 0, 'source_changed': 0, 'unpersisted': 0}}}}
    return c


def test_plan_detail_interval_and_evidence(monkeypatch):
    c = _details_case()
    html = _render(monkeypatch, {'ok': c})['ok']['html']['plan']
    text = card._text(html)
    t = c['states']['sensor.daikin_cycle_ml_plan']['attributes']['price'][15]['ts']
    dt = datetime.fromtimestamp(t, ZoneInfo('Europe/Brussels'))
    assert f'{dt:%H}:00\u2013{(dt.hour+1)%24:02}:00' in text
    assert 'Why this interval?' in text
    assert '4.20' in text and '0.70 kW' in text and '21.3 °C' in text
    assert 'No command is implied' in text
    assert 'Saved before the target day' in text and '2/4' in text
    assert '1.20 kWh' in text


def test_selected_detail_is_full_interval_even_without_schedule(monkeypatch):
    c = _details_case()
    c['hour'] = 16
    a = c['states']['sensor.daikin_cycle_ml_plan']['attributes']
    a['actions'] = []
    html = _render(monkeypatch, {'ok': c})['ok']['html']['plan']
    assert '<div class="plan-hour"><b>16:00\u201317:00</b>' in html
    assert 'The current data do not establish a heating decision' in card._text(html)


def test_stale_historical_and_missing_inputs_are_not_decisions(monkeypatch):
    import copy
    c = _details_case()
    a = c['states']['sensor.daikin_cycle_ml_plan']['attributes']
    t = a['price'][15]['ts']
    c['clock'] = a['now'] = a['ts'] = t + H + 10
    missing = copy.deepcopy(c)
    missing['clock'] = missing['states']['sensor.daikin_cycle_ml_plan']['attributes']['now'] = t - 60
    missing['states']['sensor.daikin_cycle_ml_plan']['attributes']['ts'] = t - 60
    ma = missing['states']['sensor.daikin_cycle_ml_plan']['attributes']
    ma['price_evidence']['status'] = 'unconfirmed'
    ma['house'] = None
    missing['states'][missing['hw']]['attributes']['learning_v2']['prospective']['basis'] = 'retrospective'
    missing['states'][missing['hw']]['attributes']['learning_v2']['baseline'] = {'days': 14, 'mae': 41.5}
    res = _render(monkeypatch, {'past': c, 'missing': missing})
    for key in ('past', 'missing'):
        text = card._text(res[key]['html']['plan'].split('data-plan-decision')[1].split('</section>')[0])
        assert '4.20' not in text and '0.70 kW' not in text and '21.3 °C' not in text
        assert 'Data unavailable' in text
    assert 'Past interval:' in card._text(res['past']['html']['plan'])
    missing_html = res['missing']['html']['plan']
    assert 'Saved before the target day' not in missing_html and '41.5' not in card._text(missing_html)


def test_day_one_estimate_and_prospective_quality_all_locales(monkeypatch):
    cases = {}
    for lang in card.LANGS:
        c = _details_case(lang)
        a = c['states']['sensor.daikin_cycle_ml_plan']['attributes']
        now, end = a['now'], a['end']
        a['estimates'] = {'dhw_el_kwh': 2.3}
        a['house'] = None
        a['house_demand'] = {'basis': 'steady_heat_advice_only', 'solar_gains_included': False,
            'start': now, 'end': end, 'hours': (end-now)/H, 'complete': True, 'heat_kwh': 18.9,
            'cop': 4.2, 'heating_el_kwh': 4.5, 'heating_cost': 1.35, 'representative_room_c': 21., 'heat_loss_w_k': 195.}
        a['forecast_validation'] = {'heat': {'basis': 'recorded_day_ahead_space_heat', 'days': 7, 'mae_kwh': 1.4,
            'bias_kwh': -.3, 'predicted_kwh': 100.2, 'actual_kwh': 98.1},
            'electricity': {'basis': 'not_prospective', 'days': 17, 'mae_kwh': 999., 'bias_kwh': 0.},
            'room': {'basis': 'conditional_zero_measured_heat', 'scored': 3, 'horizon_s': 1800.,
                'immediate_mae_k': .4, 'delayed_mae_k': .3, 'active_delivery': 'withheld_no_verified_intervals'}}
        cases[lang] = c
    import copy
    wrong_currency = copy.deepcopy(cases['en'])
    wrong_currency['config']['currency'] = 'GBP'
    cases['currency'] = wrong_currency
    result = _render(monkeypatch, cases)
    for lang in card.LANGS:
        html = result[lang]['html']['plan']
        assert 'data-steady-heat' in html and 'data-forecast-outcomes' in html
        # All six versions are explicit about scope and evidence; no raw reason keys.
        text = card._text(html)
        assert 'steady_heat_advice_only' not in text and 'conditional_zero_measured_heat' not in text
        assert '999' not in text and 'undefined' not in text
        assert 'W/K' in text and '2/4' in text and '30 min' in text
        if lang == 'en':
            assert 'Steady heating estimate · advice only' in text
            assert '100.20 kWh' in text and '98.10 kWh' in text and '1.35 EUR' in text
            assert 'active-heating prediction is not yet validated' in text
            assert 'Bias (recorded minus predicted)' in text
            assert 'DCM energy accounting and may contain estimates' in text
        if lang == 'nl':
            assert 'Stationaire verwarmingsraming · alleen advies' in text
            assert 'Voorspeld totaal' in text
            assert 'vastgelegd min voorspeld' in text
    assert '1.35 GBP' not in card._text(result['currency']['html']['plan'])


def test_qualified_zero_and_pending_forecasts_remain_distinct(monkeypatch):
    c = _details_case()
    a = c['states']['sensor.daikin_cycle_ml_plan']['attributes']
    t = a['price'][15]['ts']
    a['hp_plan'] = [{'ts': t, 'kw': 0., 'flat_kw': 0., 'cop': 4.2}]
    a['spare'] = [{'ts': t, 'kw': 0.}]
    a['actions'] = []
    q = c['states'][c['hw']]['attributes']['learning_v2']['prospective']
    q['current_epoch'] = {'days': 0, 'hits': 0, 'draws': 0, 'predictions': 0, 'mae': None}
    q['pending'] = 1
    html = _render(monkeypatch, {'ok': c})['ok']['html']['plan']
    explanation = card._text(html.split('data-plan-decision')[1].split('</section>')[0])
    assert 'No change proposed' in explanation and '0.00 kW' in explanation
    outcome = card._text(html.split('data-forecast-outcomes')[1].split('</section>')[0])
    assert 'Scored days 0' in outcome and 'Pending days 1' in outcome
    assert 'Daily absolute energy error' not in outcome and 'Matched draws / detected draws' not in outcome


def test_plan_slot_accessibility_browser():
    import json
    import subprocess

    import pytest

    from tests.test_native_cards_responsive import _playwright

    if not _playwright():
        pytest.skip('Playwright unavailable')
    script = r"""
const assert = require('node:assert/strict'), fs = require('node:fs');
const { chromium } = require('playwright');
const { files, fixture }= JSON.parse(fs.readFileSync(0,'utf-8'));
(async()=> {
  const b = await chromium.launch({args:['--no-sandbox']});
  try {
    const p = await b.newPage({viewport:{width:360,height:900},hasTouch:true});
    await p.clock.install({time:new Date(fixture.clock*1000)});
    const errors=[]; p.on('pageerror', e => errors.push(e.message));
    await p.setContent('<html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head><body style="margin:0"></body></html>');
    for (const f of files) await p.addScriptTag({path:f});
    await p.evaluate(f => {
      window.writes=[];
      const el = document.createElement('daikin-planner-card');
      el.setConfig({default_tab:'plan'}); document.body.append(el);
      el.hass={...f,language:'en',locale:{language:'en'}, user:{id:'readonly',is_admin:false}, callService:(...a)=>window.writes.push(a)};
    },fixture);
    const el = p.locator('daikin-planner-card'), picker = el.locator('[data-plan-hour]').first();
    await picker.selectOption('15');
    await el.locator('[data-plan-decision]').waitFor();
    assert.match(await el.locator('[data-plan-decision]').innerText(),/4\.20/);
    assert.match(await el.locator('.plan-hour').innerText(), /15:00\u201316:00/);
    await picker.focus(); await picker.press('ArrowDown');
    if (await picker.inputValue() !== '16') await picker.press('Enter');
    assert.equal(await picker.inputValue(),'16');
    assert.match(await el.locator('.plan-hour').innerText(), /16:00\u201317:00/);
    await el.locator('.plan-plot [data-h="15"]').tap();
    assert.equal(await picker.inputValue(),'15');
    assert.match(await el.locator('[data-plan-decision]').innerText(),/4\.20/);
    const sizes=await p.evaluate(()=>{const root=document.querySelector('daikin-planner-card').shadowRoot;
      return [...root.querySelectorAll('.plan-decision')].map(e=>[e.scrollWidth,e.clientWidth]);});
    assert.ok(sizes.every(([scroll,client])=>scroll<=client+2));
    assert.deepEqual(await p.evaluate(()=>window.writes),[]);
    assert.deepEqual(errors,[]);
  } finally { await b.close(); }
})().catch(err=>{console.error(err);process.exit(1)});
"""
    result = subprocess.run(['node', '-e', script],
        input=json.dumps({'fixture': _details_case(), 'files': [str(card.FRONT / f) for f in card.FILES]}),
        capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr


def test_source_expiry_and_offline_snapshot_do_not_justify_current_choice(monkeypatch):
    import copy
    case = _details_case()
    plan_id = 'sensor.daikin_cycle_ml_plan'
    a = case['states'][plan_id]['attributes']
    t = a['price'][15]['ts']
    a['input_freshness'] = {'weather': {'status': 'cached', 'covered_until_ts': t - 60}}
    a['estimates'] = {'heat_kwh': 25.8, 'heating_el_kwh': 5.3, 'cop': 4.2, 'heating_cost': 1.71}
    valid = copy.deepcopy(case)
    valid['states'][plan_id]['attributes']['input_freshness']['weather']['covered_until_ts'] = t + H
    offline = copy.deepcopy(valid)
    offline['connected'] = False
    unavailable = copy.deepcopy(valid)
    unavailable['states'][plan_id]['state'] = 'unavailable'
    no_price = copy.deepcopy(valid)
    no_price['states'][plan_id]['attributes']['price_evidence']['status'] = 'unconfirmed'
    out = _render(monkeypatch, {'expired': case, 'valid': valid, 'offline': offline, 'unavailable': unavailable, 'no_price': no_price})
    for key in ('expired', 'no_price'):
        text = card._text(out[key]['html']['plan'].split('data-plan-decision')[1].split('</section>')[0])
        assert 'earlier proposal is not current advice' in text
        assert '4.20' not in text and '0.70 kW' not in text and '21.3 °C' not in text
    assert '25.8 kWh' not in card._text(out['expired']['html']['plan'])
    assert '25.8 kWh' in card._text(out['valid']['html']['plan'])
    good = card._text(out['valid']['html']['plan'].split('data-plan-decision')[1].split('</section>')[0])
    assert '4.20' in good and 'saved or partial forecasts' in good
    for key in ('offline', 'unavailable'):
        assert 'data-plan-decision' not in out[key]['html']['plan']
        text = card._text(out[key]['html']['plan'])
        assert 'Plan needs an update' in text or (key == 'unavailable' and 'No usable plan yet' in text)


def test_today_withholds_expired_input_proposals_and_savings(monkeypatch):
    import copy
    case = _details_case()
    plan_id = 'sensor.daikin_cycle_ml_plan'
    a = case['states'][plan_id]['attributes']
    t = a['price'][15]['ts']
    a['house']['saving_cost'] = 1.23
    a['saving_cost'] = 1.23
    a['actions'][0]['saving_cost'] = 1.23
    a['input_freshness'] = {'weather': {'status': 'cached', 'covered_until_ts': t - 60}}
    valid = copy.deepcopy(case)
    valid['states'][plan_id]['attributes']['input_freshness']['weather']['covered_until_ts'] = t + H
    pv = copy.deepcopy(valid)
    pv['states'][plan_id]['attributes']['input_freshness']['pv'] = {'status': 'partial', 'covered_until_ts': t + H - 60}
    price = copy.deepcopy(valid)
    price['states'][plan_id]['attributes']['input_freshness']['price'] = {'status': 'stale'}
    pv_irrelevant = copy.deepcopy(pv)
    pv_irrelevant['states'][plan_id]['attributes']['spare'] = []
    mixed = copy.deepcopy(case)
    ma = mixed['states'][plan_id]['attributes']
    ma['input_freshness']['weather']['covered_until_ts'] = t
    ma['actions'].insert(0, {'kind': 'coast', 'start': t-H, 'end': t, 'basis': 'modelled'})
    next_only = copy.deepcopy(case)
    na = next_only['states'][plan_id]['attributes']
    na['next'] = na['actions'].pop()
    locales = {lang: {**copy.deepcopy(case), 'lang': lang} for lang in card.LANGS}
    result = _render(monkeypatch, {**locales, 'valid': valid, 'pv_expired': pv, 'price_expired': price,
                                 'pv_irrelevant': pv_irrelevant, 'mixed': mixed, 'next_only': next_only})
    for key in (*card.LANGS, 'pv_expired', 'price_expired', 'next_only'):
        h = result[key]['html']
        assert 'today-summary decision-uncertain' in h['today']
        assert 'savings-opportunity' not in h['savings']
    assert 'No current recommendation' in card._text(result['en']['html']['today'])
    assert '€1.23' not in card._text(result['en']['html']['today'])
    assert '€1.23' not in card._text(result['en']['html']['savings'])
    for key in ('valid', 'pv_irrelevant'):
        assert 'today-summary k-preheat' in result[key]['html']['today']
        assert '€1.23' in card._text(result[key]['html']['savings'])
    assert 'today-summary k-coast' in result['mixed']['html']['today']
    assert 'today-up' not in result['mixed']['html']['today']
    assert 'savings-opportunity' not in result['mixed']['html']['savings']
    # Expanded Plan must preserve a valid neighboring proposal.
    mixed_plan = result['mixed']['html']['plan']
    legacy = mixed_plan.split('data-plan-more', 1)[-1]
    assert 'k-coast' in legacy and 'data-plan-history' in legacy
    current, history = legacy.split('data-plan-history', 1)
    assert 'k-coast' in current and 'k-preheat' not in current
    assert 'k-preheat' in history


def test_today_retires_expired_proposal_in_mounted_card(tmp_path):
    import json
    import subprocess

    import pytest

    from tests.test_native_cards_responsive import _playwright

    if not _playwright():
        pytest.skip('Playwright unavailable')
    fixture = _details_case()
    a = fixture['states']['sensor.daikin_cycle_ml_plan']['attributes']
    a['actions'][0]['saving_cost'] = 1.23
    a['input_freshness'] = {'weather': {'status': 'cached', 'covered_until_ts': a['actions'][0]['end']}}
    script = r"""
const assert = require('node:assert/strict'), fs = require('node:fs');
const { chromium } = require('playwright');
const { files, fixture, shot } = JSON.parse(fs.readFileSync(0,'utf-8'));
(async()=> {
  const b = await chromium.launch({args:['--no-sandbox']});
  try {
    const p = await b.newPage({viewport:{width:390,height:900}});
    await p.clock.install({time:new Date(fixture.clock*1000)});
    const errors=[]; p.on('pageerror', e => errors.push(e.message));
    for (const f of files) await p.addScriptTag({path:f});
    await p.evaluate(f => {
      window.writes=[];
      const el = document.createElement('daikin-planner-card');
      el.setConfig({default_tab:'today'}); document.body.append(el);
      el.hass={...f,language:'en',locale:{language:'en'}, user:{id:'readonly',is_admin:false}, callService:(...a)=>window.writes.push(a)};
    },fixture);
    const el = p.locator('daikin-planner-card');
    await el.locator('.dp-more[data-tab="plan"]').click();       // #1828
    await el.locator('.today-summary.k-preheat').waitFor();
    await p.evaluate(() => {
      const el=document.querySelector('daikin-planner-card'), h=el.hass, id='sensor.daikin_cycle_ml_plan', old=h.states[id];
      const a=old.attributes;
      const attributes={...a,input_freshness:{weather:{status:'cached',covered_until_ts:a.actions[0].start-60}}};
      el.hass={...h, states:{...h.states,[id]:{...old,attributes,last_updated:'changed'}}};
    });
    await el.locator('.today-summary.decision-uncertain').waitFor();
    assert.match(await el.locator('.today-summary').innerText(),/No current recommendation/i);
    await p.screenshot({path:shot,fullPage:true});
    await el.locator('[data-plan-hour]').first().selectOption('15');
    assert.match(await el.locator('[data-plan-decision]').innerText(),/earlier proposal is not current advice/);
    const more=el.locator('[data-plan-more]');
    await more.locator('summary').first().click();
    assert.match(await more.locator('.plan-summary').innerText(),/No current recommendation/i);
    assert.equal(await more.locator('[data-plan-history] article.k-preheat').count(),1,
      "expired proposal belongs to previous plan history");
    assert.doesNotMatch(await more.innerText(),/€1.23/,"no current savings from expired proposal");
    assert.deepEqual(await p.evaluate(()=>window.writes),[]);
    assert.deepEqual(errors,[]);
  } finally { await b.close(); }
})().catch(err=>{console.error(err);process.exit(1)});
"""
    result = subprocess.run(['node', '-e', script],
        input=json.dumps({'fixture': fixture, 'files': [str(card.FRONT / f) for f in card.FILES],
                          'shot': str(tmp_path / 'today-expired.png')}),
        capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr
