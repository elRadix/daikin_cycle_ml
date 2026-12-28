"""#1885: the Planner shows what DCM saves in kWh and money, names every function and warns for an empty tank."""
from __future__ import annotations

import json
import subprocess

from tests import test_652_planner_card as card

SCRIPT = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert"); global.window = global;
for (const f of JSON.parse(fs.readFileSync(0, "utf8"))) vm.runInThisContext(fs.readFileSync(f, "utf8"));
const P = window.DaikinPlannerCardParts, M = P.model, hass = { config: { currency: "EUR" } };
const span = (kwh, cost = null, extra = {}) => ({ kwh_delta: kwh, cost_delta: cost, currency: "EUR", ...extra });
const row = (blueprint, month) => ({ blueprint, month });
const month = (list, prices) => M.savingsRows({ controllers: Object.fromEntries(list.map((c, i) => ["c" + i, c])) }, hass, prices).map((r) => r.month);
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, a + " " + b), paid = { month: { price_paid: 0.3 } };

near(month([row("room", span(10))], paid)[0].cost, 3);                                        // no price in the ledger
near(month([row("room", span(10, 5, { cost_days: 4, days_judged: 4 }))], paid)[0].cost, 5);   // the ledger wins
near(month([row("room", span(10, 1, { cost_days: 1, days_judged: 4 }))], paid)[0].cost, 3);   // a part of the days is no total
near(month([row("room", span(10)), row("room", span(-4, -2))], paid)[0].cost, 1);             // built-in + older blueprint
assert.equal(month([row("room", span(10))], undefined)[0].cost, null);
assert.equal(month([row("room", span(null))], paid)[0].cost, null);

const model = (list, periods, tariff = paid, sp = "month") => P.views.savingsModel({ lang: "en", T: { s2: {} }, cash: (v) => "€" + v.toFixed(2), planned: [], today: {},
  ids: { savings: "sensor.s", heat_cost_total: "sensor.c" }, hass: { config: { currency: "EUR" }, states: { "sensor.s": { attributes: { periods, baseline: { freeze_day: "2026-12-05" } } },
    "sensor.c": { state: "1", attributes: { tariff: { currency: "EUR", currency_status: "confirmed", periods: tariff } } } } },
  savings: M.savingsRows({ controllers: Object.fromEntries(list.map((c, i) => ["c" + i, c])) }, hass, tariff) }, {}, { sp }).energy;
const whole = { month: { key: "2026-12", days: 9, saved_kwh: 50, shown: false } };
let e = model([row("room", span(12)), row("water", span(-2))], whole);
assert.ok(e.title.startsWith("About 10.0 kWh less electricity") && e.title.endsWith("€3.00") && e.good && /All functions/.test(e.sub) && /can shift/.test(e.sub), JSON.stringify(e));
e = model([row("room", span(-12))], { month: { ...whole.month, shown: true } });
assert.ok(e.title.startsWith("About 12.0 kWh more electricity") && !e.good && !/can shift/.test(e.sub));       // a loss is never hidden
e = model([], whole);
assert.ok(e.title.startsWith("About 50.0 kWh less") && e.title.endsWith("€15.00") && /Days compared: 9/.test(e.sub));
assert.ok(!/€/.test(model([], whole, {}).title));
e = model([row("room", span(12))], { ...whole, since_freeze: { days: 20, saved_kwh: 7 } }, paid, "year");
assert.ok(e.title.startsWith("About 7.0 kWh less"));
assert.equal(model([], { month: { days: 0 } }), null);

const say = (tankC, second, extra = {}) => P.day.emptyTank({ lang: "en", tabs: ["water"], hhmm: (ts) => "T" + ts, tl: { end: 100 }, today: { live: { mode: 5 } }, waterComfort: { tankC, secondProbe: second, ...extra } });
const next = (start) => ({ normal: { start, time: "Fri 12:00" } });
assert.equal(say(15, { current: true, celsius: 29 }, next(50)), "Almost no hot water left. Next run: T50.");
assert.match(say(15, null, next(150)), /tomorrow T150/);
assert.match(say(15, null, next(100 + 90000)), /Fri 12:00/);
assert.equal(say(15, null), "Almost no hot water left.");
assert.equal(say(15, { current: true, celsius: 45 }), "");       // hot at the top: enough for now
assert.equal(say(null, null), "");
assert.equal(say(15, null, { heating: true }), "");
"""


def test_saved_kwh_amount_and_empty_tank():
    files = [str(card.FRONT / name) for name in card.FILES if name.startswith("dcm-planner-")]
    done = subprocess.run(["node", "-e", SCRIPT], input=json.dumps(files), text=True, capture_output=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr[-1800:]
