"""#1385: Cards follow Home Assistant's clock, not the browser's.

Replay: the browser runs on UTC while Home Assistant is set to another zone.
The Daily summary's "yesterday" savings line and the native Ask times in
Planner -> Control must use Home Assistant's calendar and clock.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import subprocess
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from tests.test_639_savings_card import SV_ID, _responses
from tests.test_daily_summary_native_card import CARD, RUNNER, _fixture, _text
from tests.test_native_cards_responsive import _playwright

FRONT = CARD.parent
UTC_BROWSER = {**os.environ, "TZ": "UTC"}


def _daily(cases: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          env=UTC_BROWSER, input=json.dumps({"card": str(CARD), "cases": cases}))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


async def test_daily_summary_yesterday_is_home_assistant_yesterday(hass: HomeAssistant) -> None:
    r = await _responses(hass, 0.12)
    attrs = {k: v for k, v in r["savings"].items() if k != "state"}
    day = dt.date.fromisoformat([d for d in attrs["days"] if d["reason"] is None][-1]["day"])

    def case(zone: str, now: dt.datetime) -> dict[str, Any]:
        c = _fixture("en")
        sid = "sensor.daikin_cycle_ml_" + SV_ID["en"]
        dev = next(v.get("device_id") for v in c["entities"].values() if v.get("translation_key") == "hp_specs")
        c["entities"][sid] = {"platform": "daikin_cycle_ml", "translation_key": "savings", "device_id": dev}
        c["states"][sid] = {"entity_id": sid, "state": "unknown", "attributes": attrs}
        c["hassConfig"] = {"time_zone": zone}
        c["now"] = now.isoformat()
        return c

    utc = dt.UTC
    out = await asyncio.to_thread(_daily, {
        # 00:30 in Auckland: the browser (UTC) is still on the judged day itself.
        "ahead": case("Pacific/Auckland", dt.datetime.combine(day, dt.time(11, 30), utc)),
        # 17:00 in Los Angeles: the browser (UTC) is already two days later.
        "behind": case("America/Los_Angeles", dt.datetime.combine(day + dt.timedelta(days=2), dt.time(1, 0), utc)),
        # Same day in Home Assistant and the browser: no change.
        "same": case("UTC", dt.datetime.combine(day + dt.timedelta(days=1), dt.time(12, 0), utc)),
    })
    for name in ("ahead", "behind", "same"):
        assert "Whole heat pump against your baseline: yesterday" in _text(out["cases"][name]["html"]["today"]), name


ASK = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const zone of ['Pacific/Auckland', 'UTC']) {
    const ctx = await b.newContext({ timezoneId: 'UTC', locale: 'en-GB' });
    const p = await ctx.newPage(); const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    await p.setContent('<div id="c"></div>');
    await p.addScriptTag({ content: fs.readFileSync(D.file, 'utf8') });
    await p.clock.install({time: new Date(1796999960000)});
    await p.clock.pauseAt(new Date(1796999970000));
    out[zone] = await p.evaluate(async (zone) => {
      const El = customElements.get('dcm-native-preferences'), el = new El(), parent = document.getElementById('c');
      el.ha = { config: { time_zone: zone }, states: {}, callWS: async () => ({ ticket: 'b'.repeat(32),
        service: 'number.set_value', returning: false, expires: 1797000000,
        payload: { entity_id: 'number.heating_offset', value: 2 } }) };
      document.body.append(el);
      el.append(parent);
      el.entry = 'e1';
      await el.proposal(parent, 'room_start_stop', 'en');
      return parent.textContent;
    }, zone);
    await p.clock.fastForward(30000);
    out[zone + '_expired'] = await p.locator('#c [role="status"]').innerText();
    out[zone + '_buttons'] = await p.locator('#c [data-answer]').count();
    out[zone + '_errors'] = errors;
    await ctx.close();
  }
  await b.close();
  process.stdout.write(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_native_ask_expiry_uses_the_home_assistant_clock() -> None:
    proc = subprocess.run(["node", "-e", ASK], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"file": str(FRONT / "dcm-native-commission.js")}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["Pacific/Auckland_errors"] == [] and out["UTC_errors"] == []
    # 1797000000 = 14:40 UTC = 03:40 in Auckland; the browser runs on UTC.
    assert "Answer before 03:40" in out["Pacific/Auckland"], out["Pacific/Auckland"]
    assert "Answer before 14:40" in out["UTC"], out["UTC"]
    for zone in ("Pacific/Auckland", "UTC"):
        assert out[zone + "_expired"].startswith("Request expired.")
        assert out[zone + "_buttons"] == 0
