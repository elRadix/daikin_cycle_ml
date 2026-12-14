"""Planner advice log and non-measured potential, rendered in the actual card."""
from __future__ import annotations

import json
import subprocess
from copy import deepcopy
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import advice as adv
from homeassistant.core import HomeAssistant
from tests import test_652_planner_card as card
from tests.test_native_cards_responsive import _playwright

pytestmark = card.pytestmark


@pytest.fixture
async def example(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    base = await card._states(hass, monkeypatch)
    pid = next(eid for eid, e in base["entities"].items() if e["translation_key"] == "plan")
    device = base["entities"][pid]["device_id"]
    t = base["states"][pid]["attributes"]["ts"]
    state: dict[str, Any] = {"rooms": [[t - 7100, 20.5, 21.0]]}
    adv.record(state, now=t - 7200, automation="automation.cheap", blueprint="cheap_hours_preheat", role="lwt_offset",
               data={"action": "Preheat early", "comfort_k": 1.0, "expected_kwh": 0.7, "expires_h": 1},
               room_err_k=1.0)
    assert adv.followed(state, "automation.cheap", t - 7000)
    adv.record(state, now=t - 360, automation="automation.hot", blueprint="smart_hot_water", role="dhw",
               data={"action": "<reheat>", "expected_cost": 0.25, "expires_h": 1},
               room_err_k=None)
    adv.settle(state, t)

    for name, attrs in (("control", adv.view(state, t)), ("solar", {"missed": {"day": "2026-11-29", "could_kwh": 1.8}})):
        sid = next(eid for eid, e in base["entities"].items() if e["translation_key"] == name)
        base["entities"][sid] = {"translation_key": name, "platform": DOMAIN, "device_id": device}
        base["states"][sid] = {"state": "manual" if name == "control" else "unknown", "attributes": attrs}
    return base


def test_advice_and_solar_potential_in_four_locales(example: dict[str, Any]) -> None:
    out = card._node({lang: {**example, "lang": lang} for lang in card.LANGS})
    for lang in card.LANGS:
        case, labels = out["cases"][lang], out["i18n"][lang]
        assert case["model"]["tabs"] == ["today", "plan", "water", "savings", "advice", "settings"]
        assert set(labels["al"]) == set(out["i18n"]["en"]["al"])
        assert set(labels["al"]["status"]) == set(out["i18n"]["en"]["al"]["status"])
        log = case["html"]["advice"]
        rendered = card._text(log)
        assert labels["al"]["status"]["followed"] in rendered and labels["al"]["yes"] in rendered
        assert labels["al"]["status"]["open"] in rendered and labels["al"]["pending"] in rendered
        assert labels["al"]["expected"].split("{v}")[0] in rendered
        assert labels["al"]["roomError"].split("{v}")[0] in rendered
        assert "&lt;reheat&gt;" in log and "<reheat>" not in log
        assert log.index("&lt;reheat&gt;") < log.index("Preheat early")
        assert "bp-approve" not in log and "bp-dismiss" not in log
        assert labels["al"]["potential"] not in rendered
        savings = card._text(case["html"]["savings"])
        assert labels["al"]["potential"] in savings and f"{'1.8' if lang == 'en' else '1,8'} kWh" in savings
        assert "Preheat early" not in savings


def test_advice_and_potential_hide_without_matching_evidence(example: dict[str, Any]) -> None:
    inactive = deepcopy(example)
    foreign = deepcopy(example)
    for eid, e in example["entities"].items():
        if e["translation_key"] in {"control", "solar"}:
            inactive["states"][eid]["state"] = "unavailable"
            foreign["entities"][eid]["device_id"] = "other-heat-pump"
    invalid = deepcopy(example)
    solar = next(eid for eid, e in example["entities"].items() if e["translation_key"] == "solar")
    invalid["states"][solar]["attributes"]["missed"]["day"] = "2026-02-31"
    plan_device = next(e["device_id"] for e in example["entities"].values() if e["translation_key"] == "plan")
    out = card._node({s: {**d, "lang": "en", "cfg": {"device_id": plan_device}} for s, d in
                      (("inactive", inactive), ("foreign", foreign), ("invalid", invalid))})
    for key in ("inactive", "foreign", "invalid"):
        case = out["cases"][key]
        assert case["model"]["status"] == "ok"  # Hide only the extra data, not the selected heat pump's plan.
        assert "Potential, not measured" not in card._text(case["html"]["savings"])
        assert ("advice" in case["model"]["tabs"]) == (key == "invalid")


BROWSER = r"""
const { chromium } = require('playwright');
const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch();
  const out = [];
  for (const [width, lang] of [[390, 'en'], [880, 'fr']]) {
    const p = await b.newPage({ viewport: { width, height: 900 } });
    const errors = [];
    p.on('pageerror', (err) => errors.push(err.message));
    await p.setContent("<html><body></body></html>");
    for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    const res = await p.evaluate(([base, lang]) => {
      const role = (key) => Object.keys(base.entities).find((id) => base.entities[id].translation_key === key);
      const el = document.createElement('daikin-planner-card'); el.setConfig({ default_tab: 'advice' });
      document.body.append(el);
      const calls = [];
      const hass = { ...base, language: lang, user: { is_admin: true }, callWS: (v) => { calls.push(v); } };
      el.hass = hass;
      const R = el.shadowRoot, q = (s) => R.querySelector(s);
      const panel = () => q('[role="tabpanel"]').textContent;
      const first = panel().includes('Preheat early');
      const ctrl = role('control'), solar = role('solar');
      const replace = (id, patch) => {
        hass.states = { ...hass.states, [id]: { ...hass.states[id], ...patch } };
        el.hass = { ...hass };
      };
      replace(ctrl, { last_updated: 'changed', attributes: { advice_log: [
        { ...hass.states[ctrl].attributes.advice_log[0], action: 'Updated advice' },
      ] } });
      const reread = panel().includes('Updated advice') && !panel().includes('Preheat early');
      q('[data-tab="savings"]').click();
      const potential = panel().includes(lang === 'en' ? '1.8 kWh' : '1,8 kWh');
      replace(solar, { last_updated: 'changed', attributes: {} });
      const removed = !panel().includes(lang === 'en' ? '1.8 kWh' : '1,8 kWh');
      return { first, reread, potential, removed, calls: calls.length,
        fits: document.documentElement.scrollWidth <= window.innerWidth + 1 };
    }, [D.base, lang]);
    out.push({ ...res, errors });
    await p.close();
  }
  await b.close();
  process.stdout.write(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_planner_advice_and_potential_update_in_chromium(example: dict[str, Any]) -> None:
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES], "base": example}))
    assert proc.returncode == 0, proc.stderr
    for res in json.loads(proc.stdout):
        assert res == {"first": True, "reread": True, "potential": True, "removed": True,
                       "calls": 0, "fits": True, "errors": []}
