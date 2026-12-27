"""Stable Efficiency card regressions: #1786, #1788 and #1781."""

from __future__ import annotations

import json
import subprocess

import pytest

from tests.test_efficiency_native_card import FRONT, ORDER, _case, _playwright, _set

BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const p = await b.newPage();
  const errors = []; p.on('pageerror', e => errors.push(e.message));
  await p.setContent('<html><body></body></html>');
  await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});" });
  for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
  const result = await p.evaluate(async (c) => {
    const N = Date.parse(c.now); Date.now = () => N;
    const out = { calls: [] }, flush = () => new Promise(r => setTimeout(r, 20));
    const room = 'climate.room', ctrl = 'number.offset';
    const states = {...c.states, [room]: {state: 'unavailable', attributes: {current_temperature: 12, temperature: 30}, last_updated: c.now},
      [ctrl]: {state: '0', attributes: {min: -5, max: 5, step: 1}, last_updated: c.now}};
    const history = {...c.history, [room]: [
      {s: 'heat', a: {current_temperature: 21}, lu: N/1000 - 3600},
      {s: 'unavailable', a: {current_temperature: 12}, lu: N/1000 - 3300},
      {s: 'unknown', a: {current_temperature: 13}, lu: N/1000 - 3000},
    ]};
    let resolve, reject, syncThrow = false;
    const hass = {states, entities: c.entities, language: c.lang, locale: {language: c.lang},
      user: {id: 'admin-a', is_admin: true}, connected: true,
      callWS: async () => history, callService: (...args) => {
        out.calls.push(args);
        if (syncThrow) throw new Error('test synchronous failure');
        return new Promise((ok, no) => {resolve = ok; reject = no;});
      }};
    const el = document.createElement('daikin-efficiency-card');
    el.setConfig({default_tab: 'advice', climate_entity: ctrl, room_entity: room});
    document.body.appendChild(el); el.hass = hass; await flush();
    const q = s => el.shadowRoot.querySelector(s), tab = s => q('[data-tab="' + s + '"]').click();
    const feedback = () => q('[data-lwt-feedback]')?.textContent ?? null;
    const plus = () => q('[data-lwt-direction="1"]');
    const send = () => plus().click();
    const inject = (act, elAttrs = {}) => el._onClick({composedPath: () => [{disabled: false, getAttribute: k => k === 'data-act' ? act : elAttrs[k] ?? null}]});
    out.unavailable = [el._lastModel.live.room, el._lastModel.live.roomSp, el._lastModel.live.room1h];
    out.history = el._buf.room.map(r => r.room);
    const fresh = {...states, [room]: {state: 'heat', attributes: {current_temperature: 22, temperature: 23}, last_updated: c.now}};
    el.hass = {...hass, states: fresh}; await flush();
    out.available = [el._lastModel.live.room, el._lastModel.live.roomSp, el._lastModel.live.room1h];
    send(); out.pending = [plus().disabled, feedback()];
    inject('set-lwt', {'data-v': '1', 'data-lwt-direction': '1'}); out.whilePending = out.calls.length;
    resolve(); await flush(); out.sent = [plus().disabled, feedback()];
    send(); reject(new Error('test rejected')); await flush(); out.rejected = [plus().disabled, feedback()];
    syncThrow = true; send(); await flush(); out.thrown = feedback(); syncThrow = false;
    send(); const oldResolve = resolve;
    el.hass = {...hass, user: {id: 'user-b', is_admin: false}}; await flush();
    oldResolve(); await flush(); out.switched = feedback();
    tab('control');
    out.nonAdminButtons = !!q('[data-act^="fc-"]');
    const before = out.calls.length;
    inject('fc-on'); await flush();
    el.hass = {...hass, user: undefined}; await flush();
    out.unknownButtons = !!q('[data-act^="fc-"]');
    inject('fc-follow'); await flush();
    out.deniedCalls = out.calls.length - before;
    el.hass = hass; await flush(); out.adminButton = !!q('[data-act="fc-on"]');
    if (out.adminButton) { q('[data-act="fc-on"]').click(); resolve(); await flush(); }
    out.lastCall = out.calls.at(-1);
    tab('advice'); send(); const rebindResolve = resolve;
    const entities = {...c.entities, [ctrl]: {device_id: 'changed', config_entry_id: 'other'}};
    el.hass = {...hass, entities}; await flush(); rebindResolve(); await flush(); out.rebound = feedback();
    return out;
  }, D.case);
  result.errors = errors; process.stdout.write(JSON.stringify(result)); await b.close();
})().catch(e => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
@pytest.mark.parametrize(("lang", "pending", "sent", "uncertain"), [
    ("en", "Sending request", "Request sent", "It is not certain"),
    ("nl", "Verzoek versturen", "Verzoek verstuurd", "Het is niet zeker"),
    ("fr", "Envoi de la demande", "Demande envoyée", "La modification n\u2019est pas certaine"),
    ("it", "Invio della richiesta", "Richiesta inviata", "Non è certo"),
    ("de", "Anfrage wird gesendet", "Anfrage gesendet", "Es ist nicht sicher"),
    ("pl", "Wysyłanie polecenia", "Polecenie wysłane", "Nie ma pewności"),
])
def test_efficiency_stale_room_and_owner_scoped_actions(lang, pending, sent, uncertain):
    """Mount the actual card; retain backend evidence, no service call replay."""
    case = _set(_case(lang), "thermal_power_live", room_c=20, room_setpoint_c=21, room_setpoint_source="entity")
    proc = subprocess.run(
        ["node", "-e", BROWSER], capture_output=True, text=True, timeout=120, check=False,
        input=json.dumps({"files": [str(FRONT / f) for f in ORDER], "case": case}),
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["errors"] == []
    assert result["unavailable"] == [20, 21, None]
    assert result["history"] == [21, None, None]
    assert result["available"] == [22, 23, None]
    assert result["pending"][0] is True and pending in result["pending"][1]
    assert result["whilePending"] == 1
    assert result["sent"][0] is False and sent in result["sent"][1]
    assert result["rejected"][0] is False and uncertain in result["rejected"][1]
    assert uncertain in result["thrown"]
    assert result["switched"] is None and result["rebound"] is None
    assert result["nonAdminButtons"] is False and result["unknownButtons"] is False
    assert result["deniedCalls"] == 0 and result["adminButton"] is True
    assert result["lastCall"][:2] == ["daikin_cycle_ml", "set_card_settings"]
