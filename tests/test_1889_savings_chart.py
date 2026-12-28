"""#1889: the chart on the Savings page shows what each function saved, not the electricity cost."""
from __future__ import annotations

import json
import subprocess

from custom_components.daikin_cycle_ml import control_ledger as cl
from tests import test_652_planner_card as card


def test_the_sensor_has_the_days_and_months_of_a_function() -> None:
    rows = [{"day": d, "kwh_delta": v} for d, v in (("2025-11-30", 9.0), ("2026-11-30", 1.0), ("2026-12-01", 0.404),
                                                    ("2026-12-02", -1.5), ("2026-12-03", None))]
    assert cl._series(rows, "2026-12-01") == {"daily": {"2026-12-01": 0.4, "2026-12-02": -1.5},
                                              "monthly": {"2025-11": 9.0, "2026-11": 1.0, "2026-12": -1.1}}
    many = [{"day": f"{2025 + n // 12}-{n % 12 + 1:02d}-01", "kwh_delta": 1.0} for n in range(14)]
    assert list(cl._series(many, "2027-01-01")["monthly"]) == [r["day"][:7] for r in many[2:]]


SCRIPT = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert"); global.window = global;
for (const f of JSON.parse(fs.readFileSync(0, "utf8"))) vm.runInThisContext(fs.readFileSync(f, "utf8"));
const P = window.DaikinPlannerCardParts, M = P.model;
const T = P.i18n.en;
const old = { blueprint: "room_temp_climate_start_stop", daily: { "2026-12-23": 1, "2026-12-24": 2 }, monthly: { "2026-12": 3 }, total: { kwh_delta: 3 } };
const list = { "automation.room": old, room_temp_climate_start_stop: { ...old, daily: { "2026-12-24": 1 }, monthly: { "2026-12": 1 } },
  smart_hot_water: { blueprint: "smart_hot_water", daily: { "2026-12-24": -1.5, "2026-12-27": 0.5 }, monthly: { "2026-12": -1 }, total: { kwh_delta: -1 } } };
const page = (sp, controllers = list, week = "2026-W52") => {
  const hass = { config: { currency: "EUR" }, states: { "sensor.s": { attributes: { controllers, baseline: { freeze_day: "2026-12-05" },
    periods: { week: { key: week }, month: { key: "2026-12", days: 9, saved_kwh: 3 }, since_freeze: { days: 9, saved_kwh: 3 } } } } } };
  const m = { lang: "en", T, hass, ids: { savings: "sensor.s" }, cash: (v) => "€" + v, planned: [], today: {}, savings: M.savingsRows(hass.states["sensor.s"].attributes, hass).map((r) => ({ ...r, fmt: () => "" })) };
  m.sv = P.views.savingsModel(m, {}, { sp });
  return P.pages.savings(m);
};
const bars = (h) => [...h.matchAll(/<rect x="([\d.]+)" y="([\d.]+)" width="[\d.]+" height="([\d.]+)" rx="1.5" fill="(#\w+)"/g)].map((r) => ({ y: +r[2], h: +r[3], c: r[4] }));
const week = page("week"), titles = [...week.matchAll(/<title>(.*?)<\/title>/g)].map((r) => r[1]);
assert.equal(titles.length, 3);                                  // a day without a function has no bar
assert.match(titles[1], /24.*: 1.5 kWh\. .* 3.0 · .* -1.5/);     // the built-in function and its older blueprint are one block
const b = bars(week);
assert.deepEqual(b.map((x) => x.c), ["#f47230", "#f47230", "#257de0", "#257de0"]);      // one fixed colour per function
assert.ok(b[2].y > b[1].y + b[1].h - 0.01 && Math.abs(b[1].h - 2 * b[2].h - 1.5) < 0.2, JSON.stringify(b));   // the loss is below zero, to scale
assert.equal((week.match(/class="ax"[^>]*text-anchor="middle"/g) || []).length, 7);
assert.match(week, />Mon<[^]*>Sun</); assert.match(titles[2], /Dec 27|27 Dec/);
assert.match(page("week", { ...list, smart_hot_water: { ...list.smart_hot_water, daily: { "2027-01-03": 1 } } }, "2026-W53"), /<title>Jan 3:/);
assert.match(page("month"), /Saved per day, by function/);
const year = page("year");
assert.match(year, /Saved per month, by function/); assert.match(year, /<title>December: 3.0 kWh/);
assert.ok(!/data-savings-stack/.test(page("month", {})));
assert.ok(!/data-savings-stack/.test(page("year", { smart_hot_water: { blueprint: "smart_hot_water", daily: { "2026-12-24": 1 }, month: { kwh_delta: 1 } } })));
"""


def test_the_chart_stacks_the_saving_per_function() -> None:
    files = [str(card.FRONT / name) for name in card.FILES if name.startswith("dcm-planner-")]
    done = subprocess.run(["node", "-e", SCRIPT], input=json.dumps(files), text=True, capture_output=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr[-1800:]
