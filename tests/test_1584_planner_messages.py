"""#1584 / #1585: the Logbook, Settings and Hot water tabs in the mounted Planner card."""
from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from custom_components.daikin_cycle_ml.engine.native_action_facts import FACTS, _WORDS, LABELS as FACT_LABELS
from tests import test_652_planner_card as card
from tests.test_672_planner_settings_tab import _base
from tests.test_native_cards_responsive import _playwright

BROWSER = r"""
const assert = require('node:assert/strict'), fs = require('fs'), { chromium } = require('playwright');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(), out = {};
  for (const lang of Object.keys(D.setup)) {
    const p = await b.newPage({ viewport: { width: 390, height: 900 }, deviceScaleFactor: 2 }), errors = [];
    p.on('pageerror', (e) => errors.push(e.message));
    await p.clock.setFixedTime(new Date(D.clock * 1000));
    await p.setContent('<body style="margin:0;font-family:sans-serif"></body>');
    for (const f of D.files) await p.addScriptTag({ path: f });
    out[lang] = await p.evaluate(async ([base, setup, lang]) => {
      const wait = (ms) => new Promise((r) => setTimeout(r, ms)), calls = [];
      const el = document.createElement('daikin-planner-card');
      el.setConfig({ type: 'custom:daikin-planner-card', default_tab: 'settings' });
      document.body.append(el);
      let ok = true;
      const hass = { states: base.states, entities: base.entities, devices: base.devices, config: base.config, language: lang,
        locale: { language: lang }, user: { id: 'a', is_admin: true }, services: { notify: { phone_bot: {} } },
        callWS: async (m) => { calls.push(m); return m.service === 'get_card_setup' ? { response: setup } : { response: { ok } }; } };
      el.hass = hass; await wait(200);
      const R = el.shadowRoot, q = (s) => R.querySelector(s), res = {};
      const tick = async (box, on) => { box.checked = on; box.dispatchEvent(new Event('change', { bubbles: true, composed: true })); await wait(30); };
      res.section = q('[data-settings-notify]').innerText;
      const send = async () => { q('[data-st="notify"]').click(); await wait(50); return q('[data-settings-notify] .smsg').textContent; };
      res.sent = await send(); ok = false; res.failed = await send();
      res.test = calls.filter((c) => c.service === 'send_test_notification').map((c) => c.service_data);
      await tick(q('[data-sf="native_notifications_enabled"]'), true);
      res.unsaved = await send();
      for (const box of Array.from(R.querySelectorAll('[data-choice]')).map((x) => x.id)) await tick(R.getElementById(box), false);
      await tick(q('[data-choice="act"]'), true); await tick(q('[data-choice="ask"]'), true);
      q('[data-st="save"]').click(); await wait(80);
      res.saved = calls.filter((c) => c.service === 'set_card_settings').map((c) => c.service_data.settings);
      res.fits = document.documentElement.scrollWidth <= innerWidth;
      q('[data-tab="advice"]').click(); await wait(50);
      const log = q('[data-notification-log]');
      res.closed = Array.from(log.querySelectorAll('.dp-lg')).filter((row) => !row.open).length;
      for (const row of log.querySelectorAll('details')) row.open = true;
      res.log = log.innerText; res.rows = log.querySelectorAll('.notice-row').length;
      q('[data-tab="water"]').click(); await wait(50); q('[data-dp-page="details"]').click(); await wait(50);
      for (const fold of R.querySelectorAll('details')) fold.open = true;
      res.water = R.querySelector('ha-card').innerText;
      res.tests = calls.filter((c) => c.service === 'send_test_notification').length;
      return res;
    }, [D.base, D.setup[lang], lang]);
    out[lang].errors = errors;
    if (lang === 'nl') for (const [tab, sel] of [['settings', '[data-settings-notify]'], ['advice', '[data-notification-log]'], ['water', 'ha-card']]) {
      await p.locator(`daikin-planner-card ${tab === 'settings' ? '.dp-gear' : `[data-tab="${tab}"]`}`).first().click(); await p.waitForTimeout(80);
      await p.locator(`daikin-planner-card ${sel}`).first().screenshot({ path: `${D.shots}/1584-${tab}.png` });
    }
    await p.close();
  }
  await b.close(); process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


def _message_history(base: dict[str, Any]) -> tuple[float, dict[str, str]]:
    clock = card._clock(base)
    assert clock is not None
    t = int(clock - 3060)  # 11:10 local on the simulated plan day.
    ids = {row["translation_key"]: eid for eid, row in base["entities"].items()}
    row = {"mode": "act", "feature": "room_temp_climate_start_stop", "command": "confirmed", "via": "onecta", "by": "espaltherma"}
    base["states"][ids["control"]]["attributes"]["notification_log"] = [
        {**row, "ts": t, "status": "confirmed", "action": "heating_off", "seconds": 60, "reason": "room_warm",
         "facts": {"room_c": 21.9, "room_target_c": 21.5, "outdoor_c": 9.4, "ran_min": 128}, "channels": {"notify": "sent"}},
        {**row, "ts": t - 60, "status": "return_confirmed", "action": "heating_on", "seconds": 45, "reason": "room_cold",
         "facts": {"room_c": 20.7, "room_target_c": 21.5, "outdoor_c": 9.9, "off_min": 46.1, "private": 1, "usual": 3}},
        {"ts": t - 90, "mode": "act", "feature": "smart_hot_water", "status": "blocked", "reason": "readiness_required", "command": "not_sent"},
        *({**row, "ts": t - 100 - i, "status": "sent", "command": "sent", "action": "future-private-action"} for i in range(5)),
        # Valid future record cannot be shown alongside confirmed historical actions.
        {**row, "ts": clock + 3600, "status": "confirmed", "action": "heating_on"}]
    return clock, ids


async def test_notification_history_uses_the_rendered_clock(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base, _ = await _base(hass, monkeypatch)
    clock, ids = _message_history(base)
    # The Node harness passes entities but not the devices registry used by HA.
    for role in ("control", "plan"):
        entity = base["entities"][ids[role]]
        entity["config_entry_id"] = base["devices"][entity["device_id"]]["config_entry_id"]
    output = card._node({"en": {**base, "lang": "en", "clock": clock}})
    log = output["cases"]["en"]["html"]["advice"]
    assert log.count('class="summary-log-row notice-row"') == 8
    assert "Space heating switched off" in log and "Confirmed by ESPAltherma after 60 s" in log
    assert "future-private" not in log


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_messages_logbook_and_provisional_draws(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base, setup = await _base(hass, monkeypatch)
    for lang in setup:
        for f in setup[lang]["fields"]:
            if f["key"] == "native_notify_target":
                f["value"] = "notify.phone_bot"
    clock, ids = _message_history(base)
    water = base["states"][ids["dhw_usage"]]
    water["state"] = "2.5"
    water["attributes"].update(kwh_drawn=1.92, draws_today=2, litres_40_today=29, draws_provisional=1, draws=[
        {"onset_ts": clock - 7200, "ts": clock - 7100, "k": 1.7, "kwh": .66, "litres_40": 19, "measured": True},
        {"onset_ts": clock - 3600, "ts": clock - 3500, "k": 1.2, "kwh": .34, "litres_40": 10}])
    shots = card.SHOTS / "v2"
    shots.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=100, check=False, input=json.dumps({
        "files": [str(card.FRONT / f) for f in card.FILES], "base": base, "setup": setup, "clock": clock, "shots": str(shots)}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    said = {"en": ("Space heating switched off", "Confirmed by ESPAltherma after 60 s", "Provisional", "Automatic actions"),
            "nl": ("Verwarming uitgeschakeld", "Bevestigd door ESPAltherma na 60 s", "Voorlopig", "Automatische acties"),
            "fr": ("Chauffage arrêté", "Confirmé par ESPAltherma après 60 s", "Provisoire", "Actions automatiques"),
            "it": ("Riscaldamento spento", "Confermato da ESPAltherma dopo 60 s", "Provvisorio", "Azioni automatiche"),
            "de": ("Heizung ausgeschaltet", "Bestätigt von ESPAltherma nach 60 s", "Vorläufig", "Automatische Aktionen"),
            "pl": ("Wyłączono ogrzewanie pomieszczeń", "Potwierdzone przez ESPAltherma po 60 s", "Wstępnie", "Działania automatyczne")}
    for lang, got in out.items():
        off, by, provisional, kind = said[lang]
        assert got["errors"] == [] and got["fits"], (lang, got)
        assert kind in got["section"]
        assert got["saved"] == [{"native_notifications_enabled": "on", "native_notify_modes": "ask,act"}], (lang, got["saved"])
        assert [t["target"] for t in got["test"]] == ["notify.phone_bot"] * 2 and got["tests"] == 2       # not with a draft
        assert "notify.phone_bot" in got["sent"] and got["sent"] != got["failed"] != got["unsaved"]
        assert off in got["log"] and by in got["log"] and "Onecta" in got["log"]
        assert got["rows"] == got["closed"] == 8 and "future-private" not in got["log"]
        words = FACT_LABELS[lang]
        decimal = "." if lang == "en" else ","
        assert f"{words['room_c']}\n21{decimal}9 °C" in got["log"] and f"{words['ran_min']}\n2 h 08 min" in got["log"], got["log"]
        assert f"{words['off_min']}\n46 min" in got["log"] and words["usual"] not in got["log"]
        assert provisional in got["water"], (lang, got["water"])


def test_the_card_and_the_message_use_the_same_facts() -> None:
    source = (card.FRONT / "dcm-planner-views.js").read_text(encoding="utf-8")
    table = source.split("const FACTS = ", 1)[1].split(";\n", 1)[0]
    assert json.loads(table) == {key: list(row) for key, row in FACTS.items()}
    for lang, words in _WORDS.items():
        assert f'{lang}: {json.dumps(words, ensure_ascii=False)}.split("|")' in source
