"""Tab-switching GIFs of the native cards (README and release promo).

Chromium mounts each card with the states of the real-integration fixtures
(the same as the card tests), clicks through its tabs and writes one GIF
per card into its folder: tabs.gif (the Daily summary keeps showcase.gif);
with it the Efficiency card's tabs-it.gif. The Performance card has no
tabs and keeps its screenshot. Run from the repository root:

    python tools/render_card_gifs.py          # English
    python tools/render_card_gifs.py it       # Italian Efficiency card

The Planner card joins when its states were dumped from the integration
fixture first (#672):

    DCML_DUMP_PLANNER=/tmp/planner.json pytest tests/test_672_planner_settings_tab.py -k node
    DCML_PLANNER_STATES=/tmp/planner.json python tools/render_card_gifs.py

Needs node + playwright and Pillow; nothing is committed automatically.
"""
import os
import asyncio
import json
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, ".")
from PIL import Image
from tests.test_daily_summary_native_card import _fixture as daily_fixture
from tests.test_efficiency_native_card import ORDER as EFF, _case as eff_case
from tests.test_467_performance_card import FILES as PERF, _with_profile
from tests import test_495_building_card as B, test_508_reports_card as RP

FRONT = pathlib.Path("custom_components/daikin_cycle_ml/frontend")
CARDS = pathlib.Path("dashboard/cards")
lang = sys.argv[1] if len(sys.argv) > 1 else "en"
NAME = {"daikin-daily-summary-card": "showcase.gif"}

loop = asyncio.new_event_loop()
reps = loop.run_until_complete(RP._reports(pathlib.Path(tempfile.mkdtemp())))
month = reps["month"]
cards = [
  {"tag": "daikin-efficiency-card", "files": [str(FRONT / f) for f in EFF], "case": eff_case(lang)},
] + ([] if lang == "it" else [
  {"tag": "daikin-daily-summary-card", "files": [str(FRONT / "daikin-daily-summary-card.js")], "case": daily_fixture(lang)},
  {"tag": "daikin-performance-card", "files": [str(FRONT / f) for f in PERF], "case": _with_profile(eff_case(lang))},
  {"tag": "daikin-building-card", "files": [str(FRONT / f) for f in B.FILES], "case": B._card_case(lang)},
  {"tag": "daikin-reports-card", "files": [str(FRONT / f) for f in RP.FILES], "case": RP._card_case(lang, reps["summary"]),
   "responses": {"month:newest": month, f"month:{month['key']}": month}},
])
if os.environ.get("DCML_PLANNER_STATES") and lang != "it":     # #672: all five tabs of the Planner card
    pl = json.loads(pathlib.Path(os.environ["DCML_PLANNER_STATES"]).read_text(encoding="utf-8"))
    from tests.test_652_planner_card import FILES as PLAN
    cards.append({"tag": "daikin-planner-card", "files": [str(FRONT / f) for f in PLAN], "setup": pl["setup"].get(lang),
                  "case": {**pl, "now": pl["now_ts"] * 1000}})
JS = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const card of D.cards) {
    const p = await b.newPage({ viewport: { width: 440, height: 900 }, deviceScaleFactor: 1.5 });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    await p.setContent('<html><body style="margin:0;background:#eef1f5;font-family:Roboto,Arial"><div id="c" style="padding:10px;width:420px"></div></body></html>');
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; this.style.background='#fff'; this.style.borderRadius='12px'; this.style.boxShadow='0 1px 4px rgba(0,0,0,.15)'; } });customElements.define('ha-form', class extends HTMLElement {});" });
    for (const f of card.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    const tabs = await p.evaluate(async (c) => {
      const N = typeof c.case.now === 'number' ? c.case.now : Date.parse(c.case.now || '2026-11-19T14:00:00+01:00'); Date.now = () => N;
      const el = document.createElement(c.tag); el.style.display = 'block'; el.setConfig({});
      document.getElementById('c').appendChild(el);
      el.hass = { states: c.case.states, entities: c.case.entities, devices: c.case.devices || { dev1: { config_entries: ['entry_9'] } },
        language: c.lang, locale: { language: c.lang }, config: c.case.config || {},
        callWS: async (msg) => { if (msg.type === 'call_service') { const sd = msg.service_data;
          if (sd.card && c.setup) return { response: c.setup };                   /* the Planner's get_card_setup */
          const r = (c.responses || {})[sd.period_type + ':' + (sd.period || 'newest')] || (c.responses || {})[sd.period_type + ':newest'] || {};
          return { response: Object.assign({}, r, { mode: sd.mode }) }; } return c.case.history || {}; },
        callService: async () => {} };
      await new Promise((r) => setTimeout(r, 300));
      return [...el.shadowRoot.querySelectorAll('[data-tab]')].filter((t) => t.getAttribute('role') === 'tab' || t.tagName === 'BUTTON').map((t) => t.dataset.tab)
        .filter((t, i, a) => a.indexOf(t) === i);
    }, { ...card, lang: D.lang });
    const shots = [];
    for (const t of tabs) {
      await p.evaluate((a) => { const R = document.querySelector(a.tag).shadowRoot; const b = R.querySelector(`[role="tab"][data-tab="${a.t}"]`) || R.querySelector(`button[data-tab="${a.t}"]`); b.click(); window.scrollTo(0, 0); }, { tag: card.tag, t });
      await p.waitForTimeout(250);
      const path = `${D.out}/${card.tag}-${t}.png`;
      await (await p.$('#c')).screenshot({ path }); shots.push(path);
    }
    out[card.tag] = { tabs, shots, errors }; await p.close();
  }
  await b.close(); process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
tmp = pathlib.Path(tempfile.mkdtemp())
p = subprocess.run(["node", "-e", JS], input=json.dumps({"cards": cards, "lang": lang, "out": str(tmp)}),
                   capture_output=True, text=True, timeout=600)
if p.returncode:
    sys.exit(p.stderr)
res = json.loads(p.stdout)
for tag, r in res.items():
    print(tag, r["tabs"], r["errors"])
    if not r["shots"]:
        continue
    frames = [Image.open(s).convert("RGB") for s in r["shots"]]
    MAXH = 1500
    w = max(f.width for f in frames)
    h = min(MAXH, max(f.height for f in frames))
    canvas = []
    for f in frames:
        c = Image.new("RGB", (w, h), (238, 241, 245))
        c.paste(f.crop((0, 0, f.width, min(f.height, h))), (0, 0))
        canvas.append(c.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE))
    path = CARDS / tag / ("tabs-it.gif" if lang == "it" else NAME.get(tag, "tabs.gif"))
    canvas[0].save(path, save_all=True, append_images=canvas[1:], duration=2200, loop=0, optimize=True)
    print(" ", path, w, h, path.stat().st_size // 1024, "KB")
