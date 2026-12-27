"""#1617: the link of a notification opens the Planner card itself, on the tab it is about."""
from __future__ import annotations

import json
import os
import subprocess
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_notification_link as links
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine.native_action_facts import TRIM
from custom_components.daikin_cycle_ml.engine.native_advice_words import WORDS
from custom_components.daikin_cycle_ml.native_notification_center import Entry
from custom_components.daikin_cycle_ml.native_profiles import HOT, ROOM
from tests.test_1433_native_notification_center import NOW, _runtime
from tests.test_652_planner_card import FILES, FRONT, LANGS, _states
from tests.test_native_cards_responsive import _playwright

PLANNER = {"type": links.CARD}
REASONS = {"en": "The room was warm enough", "nl": "De kamer was warm genoeg", "fr": "La pièce était assez chaude", "it": "La stanza era abbastanza calda",
           "de": "Der Raum war warm genug", "pl": "W pomieszczeniu było wystarczająco ciepło"}


@pytest.fixture
def home(hass: Any) -> Any:
    entry = MockConfigEntry(domain=DOMAIN, entry_id="first-pump")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)}).id

    def boards(**found: Any) -> None:
        hass.data["lovelace"] = NS(dashboards={(None if key == "default" else key.replace("_", "-")): NS(async_load=AsyncMock(
            **{"side_effect" if isinstance(value, Exception) else "return_value": value if isinstance(value, Exception) else {"views": value}}))
            for key, value in found.items()})

    return NS(hass=hass, device=device, boards=boards)


async def test_dcm_finds_the_view_with_the_card(home: Any) -> None:
    assert await links.find(home.hass, "first-pump") is None                       # no dashboards at all
    home.boards(default=HomeAssistantError("never edited"), heat_pump=[{"title": "Start"}, {"path": "daikin", "sections": [{"cards": [
        {"type": "vertical-stack", "cards": [{"type": "conditional", "card": PLANNER}]}]}]}])
    assert await links.find(home.hass, "first-pump") == "/heat-pump/daikin"
    home.boards(heat_pump=[{"cards": [PLANNER]}], default=[{"cards": []}, {"cards": [PLANNER]}])
    assert await links.find(home.hass, "first-pump") == "/lovelace/1"              # the main dashboard first
    home.boards(default=[{"path": "één", "cards": [{**PLANNER, "device_id": "another pump"}]}, {"path": "één", "cards": [{**PLANNER, "device_id": home.device}]}])
    assert await links.find(home.hass, "first-pump") == "/lovelace/1"              # a name that does not fit a link
    home.boards(default=[{"cards": [{**PLANNER, "device_id": "another pump"}]}])
    assert await links.find(home.hass, "first-pump") is None
    # In multi-pump HA, an unbound card may show another installation.
    MockConfigEntry(domain=DOMAIN).add_to_hass(home.hass)
    home.boards(default=[{"path": "general", "cards": [PLANNER]}],
                heat_pump=[{"path": "selected", "cards": [{**PLANNER,"device_id":home.device}]}])
    assert await links.find(home.hass, "first-pump") == "/heat-pump/selected"
    home.boards(default=[{"cards":[PLANNER]}])
    assert await links.find(home.hass,"first-pump") is None


async def test_the_link_names_the_tab_and_keeps_a_chosen_path(home: Any) -> None:
    home.boards(default=[{"path": "heat", "cards": [PLANNER]}])
    assert await links.link(home.hass, "first-pump", "/lovelace/0", "today", NOW) == f"/lovelace/heat?dcm_tab=today&dcm_at={int(NOW)}"
    assert await links.link(home.hass, "first-pump", "/mine/2?kiosk=1", "water", NOW) == f"/mine/2?kiosk=1&dcm_tab=water&dcm_at={int(NOW)}"
    MockConfigEntry(domain=DOMAIN).add_to_hass(home.hass)
    assert (await links.link(home.hass, "first-pump", "/mine/2", "plan", NOW)).endswith("&dcm_entry=first-pump")
    home.boards()
    assert (await links.link(home.hass, "first-pump", "/lovelace/0", "plan", NOW)).startswith("/lovelace/0?")


def test_the_tab_follows_the_message() -> None:
    assert [links.tab(*row) for row in (("ask", "pending", ROOM), ("ask", "confirmed", ROOM), ("plan", "new", HOT), ("plan", "new", ROOM),
                                        ("advise", "new", HOT), ("act", "confirmed", ROOM))] == ["today", "advice", "water", "plan", "advice", "advice"]


async def test_the_message_carries_the_link(home: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    home.boards(default=[{"path": "heat", "cards": [PLANNER]}])
    center, _runtime_ = _runtime(home.hass, monkeypatch)
    await center.send(Entry("ask", "pending", NOW, ROOM, "consider_stop", deadline=NOW + 600), "a" * 32, False)
    assert center.channels.async_send.await_args.args[1].path == f"/lovelace/heat?dcm_tab=today&dcm_at={int(NOW)}"


BROWSER = r"""
const { chromium } = require("playwright"), fs = require("fs"), assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch(process.env.DCM_TEST_CHROMIUM ? { executablePath: process.env.DCM_TEST_CHROMIUM } : {});
  const p = await b.newPage({ viewport: { width: 420, height: 700 } }), errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  await p.route("http://home.test/**", (r) => r.fulfill({ contentType: "text/html", body: "<style>daikin-planner-card,ha-card{display:block}</style><div style='height:1500px'></div>" }));
  await p.goto("http://home.test/lovelace/heat?dcm_tab=advice&dcm_at=1");
  await p.addScriptTag({ content: "customElements.define('ha-card',class extends HTMLElement{});" });
  for (const f of [D.setup, ...D.files]) await p.addScriptTag({ content: fs.readFileSync(f, "utf8") });
  await p.evaluate((D) => {
    const card = document.createElement("daikin-planner-card");
    card.setConfig({ language: "en" });
    document.body.append(card);
    window.push = () => { card.hass = { ...D.base, language: "en", locale: { language: "en" }, connected: true, user: { is_admin: true }, callWS: async () => ({}) }; };
    window.push();
    window.go = (url) => { history.pushState(null, "", url); window.dispatchEvent(new Event("location-changed")); };
  }, D);
  const open = () => p.locator("daikin-planner-card .tab[aria-selected=true]").getAttribute("data-tab");
  const at = async (tab) => p.waitForFunction((t) => document.querySelector("daikin-planner-card").shadowRoot.querySelector(".tab[aria-selected=true]")?.dataset.tab === t, tab);
  await at("advice");
  assert.ok(await p.evaluate(() => scrollY) > 400);                       // the card is in view
  await p.locator("daikin-planner-card .tab[data-tab=today]").click();
  await p.evaluate(() => window.push());
  await p.waitForTimeout(50);
  assert.equal(await open(), "today");                                     // the user's own choice stays
  await p.evaluate(() => window.go("/lovelace/heat?dcm_tab=water&dcm_at=2"));
  await at("water");
  await p.evaluate(() => window.go("/lovelace/heat?dcm_tab=today&dcm_at=3&dcm_entry=another-pump"));
  await p.evaluate(() => window.go("/lovelace/heat?dcm_tab=nonsense"));
  await p.waitForTimeout(50);
  assert.equal(await open(), "water");
  assert.deepEqual(errors, []);
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_the_card_opens_on_the_tab_of_the_message(hass: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    base = json.loads(json.dumps(await _states(hass, monkeypatch, savings=False), default=str))
    row = {"mode": "advise", "feature": ROOM, "status": "new", "ts": NOW, "reason": "consider_stop", "proposal": "consider_stop"}
    for entity, item in base["entities"].items():
        item |= {"device_id": "pump", "config_entry_id": "first-pump", "platform": DOMAIN}
        if item["translation_key"] == "control":
            base["states"][entity]["attributes"]["notification_log"] = [row]
    run = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=100, check=False, input=json.dumps({
        "files": [str(FRONT / f) for f in FILES], "setup": str(FRONT / "dcm-setup.js"), "base": base}))
    assert run.returncode == 0, run.stderr[-3000:]


LOG = r"""
const { chromium } = require("playwright"), fs = require("fs");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch(process.env.DCM_TEST_CHROMIUM ? { executablePath: process.env.DCM_TEST_CHROMIUM } : {}), out = {};
  const p = await b.newPage({ viewport: { width: 390, height: 900 }, deviceScaleFactor: 2 }), errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  await p.setContent("<style>body{margin:0;font:15px sans-serif;--secondary-text-color:#5f6b76;--secondary-background-color:#f2f5f8;--divider-color:#d5dbe1;--card-background-color:#fff;--primary-text-color:#1b2733;--primary-color:#097cb1}daikin-planner-card,ha-card{display:block}</style>");
  await p.addScriptTag({ content: "customElements.define('ha-card',class extends HTMLElement{});" });
  for (const f of [D.setup, ...D.files]) await p.addScriptTag({ content: fs.readFileSync(f, "utf8") });
  for (const lang of D.langs) {
    await p.evaluate(([base, lang]) => {
      document.querySelector("daikin-planner-card")?.remove();
      const card = document.createElement("daikin-planner-card");
      card.setConfig({ language: lang, default_tab: "advice" });
      document.body.append(card);
      card.hass = { ...base, language: lang, locale: { language: lang }, config: { time_zone: "Europe/Brussels" }, connected: true, user: { is_admin: true }, callWS: async () => ({}) };
    }, [D.base, lang]);
    const log = p.locator("daikin-planner-card [data-notification-log]");
    await log.locator("details").evaluateAll((rows) => rows.forEach((row) => { row.open = true; }));
    out[lang] = await log.innerText();
    if (D.shots) await log.screenshot({ path: `${D.shots}/advice-${lang}.png` });
  }
  if (errors.length) throw new Error(errors.join());
  await b.close(); process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_the_logbook_says_what_is_new_and_what_is_the_same(hass: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """24 December: the same comfort advice at 10:52 and 13:24, with a hot-water run in between."""
    base = json.loads(json.dumps(await _states(hass, monkeypatch, savings=False), default=str))
    facts = {"room_c": 22.2, "room_target_c": 21.5, "comfort_low_c": 21.2, "comfort_high_c": 21.8, "outdoor_c": 14.4, "flow_target_c": 27.1, "flow_new_c": 26.1}
    row = {"mode": "advise", "feature": TRIM, "reason": "room_warm", "proposal": "room_warm", "facts": facts, "command": "not_sent", "source": "advice"}
    rows = [{**row, "ts": NOW + 9000, "status": "revised", "proposal": "room_cold", "reason": "room_cold", "prior_proposal": "room_warm", "prior_at": NOW},
            {**row, "ts": NOW + 8000, "status": "repeated", "prior_proposal": "room_warm", "prior_at": NOW}, {**row, "ts": NOW, "status": "new"}]
    for entity, item in base["entities"].items():
        item |= {"device_id": "pump", "config_entry_id": "first-pump", "platform": DOMAIN}
        if item["translation_key"] == "control":
            base["states"][entity]["attributes"]["notification_log"] = rows
    run = subprocess.run(["node", "-e", LOG], capture_output=True, text=True, timeout=100, check=False, input=json.dumps({
        "files": [str(FRONT / f) for f in FILES], "setup": str(FRONT / "dcm-setup.js"), "base": base, "langs": LANGS, "shots": os.environ.get("DCM_SHOTS")}))
    assert run.returncode == 0, run.stderr[-3000:]
    out = json.loads(run.stdout)
    for lang in LANGS:
        words = WORDS[lang]
        assert out[lang].count(words["room_warm"]) == 2 and out[lang].count(words["room_cold"]) == 1        # once as the previous advice
        assert out[lang].count(words["unchanged"]) == 2 and "2×" in out[lang] and "undefined" not in out[lang] and "{" not in out[lang]
        assert REASONS[lang] not in out[lang]                                                              # the proposal says it already
    for part in ("Zelfde advies", "Ander advies", "22,2", "21,5", "26,1"):
        assert part in out["nl"]
