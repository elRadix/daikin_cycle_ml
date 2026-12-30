"""#1921: the Savings page shows what a function that is off could have done."""
from __future__ import annotations

import datetime as dt
import json
import subprocess
from types import SimpleNamespace
from typing import Any

from custom_components.daikin_cycle_ml import solar_tracker
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.engine import dhw_move_log as ml
from custom_components.daikin_cycle_ml.engine import solar_share as ss
from tests import test_652_planner_card as card

H, DAY = 3600.0, 86400.0
USUAL, BEST = 100 * DAY + 5 * H, 100 * DAY + 12 * H


def _compare(best: float = BEST, sun: float = 2.5) -> dict[str, Any]:
    return {"usual_ts": USUAL, "best_ts": best, "starts": [{"ts": USUAL, "kwh": 3.0, "solar_kwh": 0.0},
                                                           {"ts": BEST, "kwh": 2.6, "solar_kwh": sun}]}


def test_a_run_keeps_the_last_comparison_before_its_best_start() -> None:
    log = ml.update({}, _compare(sun=1.0), None, USUAL - 6 * H)
    log = ml.update(log, _compare(), None, USUAL - H)                       # the forecast changed
    assert log == {str(round(USUAL)): {"usual_ts": USUAL, "best_ts": BEST, "moved": False, "kwh": 0.4, "solar_kwh": 2.5}}
    assert ml.summary(log, BEST - 1)["missed"]["runs"] == 0                  # not over yet
    assert ml.update(log, _compare(best=USUAL), None, BEST) == log           # the best start has passed: nothing to compare
    assert ml.summary(log, BEST)["missed"] == {"runs": 1, "kwh": 0.4, "solar_kwh": 2.5}
    moved = ml.update(log, None, (BEST, USUAL), BEST)
    assert ml.summary(moved, BEST)["gained"] == {"runs": 1, "kwh": 0.4, "solar_kwh": 2.5}
    assert ml.summary(moved, BEST)["missed"]["runs"] == 0
    assert ml.update(moved, None, (1.0, 2.0), BEST) == moved                 # another run
    assert ml.update(moved, None, None, USUAL + 31 * DAY) == {}              # 30 days are kept
    assert ml.update({}, {**_compare(), "starts": []}, None, 0) == {}
    # A moved run counts from the hour DCM chose, also when the forecast now points at another one.
    chosen = ml.update({}, _compare(best=USUAL), (BEST, USUAL), USUAL - H)[str(round(USUAL))]
    assert (chosen["best_ts"], chosen["moved"], chosen["solar_kwh"]) == (BEST, True, 2.5)
    # Nothing to gain any more today: the plan is about tomorrow, and today is not counted.
    tomorrow = {"usual_ts": USUAL + DAY, "best_ts": BEST + DAY, "starts": []}
    assert ml.update(log, tomorrow, None, USUAL - H) == {}
    assert ml.update(log, tomorrow, None, USUAL + H) == log                  # it ran at its usual time


async def test_the_log_survives_a_restart() -> None:
    stored: dict[str, Any] = {}
    writes: list[str] = []

    async def read(key: str) -> Any:
        return json.loads(json.dumps(stored.get(key)))

    async def write(key: str, value: Any) -> None:
        writes.append(key)
        stored[key] = value
    db = SimpleNamespace(async_get_model_state=read, async_set_model_state=write)

    def tank() -> Any:
        return SimpleNamespace(coordinator=SimpleNamespace(db=db), move_log=None, moved=None)
    first = tank()
    await DhwUsage._log_move(first, {"compare": _compare()}, USUAL - H)
    await DhwUsage._log_move(first, {"compare": _compare()}, USUAL - H)
    assert writes == [ml.KEY]                                                # only a change is written
    assert (await DhwUsage._log_move(tank(), {"compare": None}, BEST))["missed"]["solar_kwh"] == 2.5


def test_exported_solar_of_the_last_30_days() -> None:
    today = dt.date(2026, 12, 29)
    good = {"v": ss.SOLAR_VERSION, "hp_kwh": 10.0, "green_kwh": 2.0, "export_kwh": 6.0}
    days = {"2026-11-28": good, "2026-11-29": good, "2026-12-27": {**good, "export_kwh": 0.1}, "2026-12-28": ss.unknown(), "2026-12-29": good}
    assert solar_tracker._missed_30d(days, today, None) == {"days": 2, "solar_kwh": 6.0}
    assert solar_tracker._missed_30d(days, today, 2.0) == {"days": 2, "solar_kwh": 2.0}
    assert solar_tracker._missed_30d({}, today, None) is None


SCRIPT = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert"); global.window = global;
for (const f of JSON.parse(fs.readFileSync(0, "utf8"))) vm.runInThisContext(fs.readFileSync(f, "utf8"));
const P = window.DaikinPlannerCardParts, M = P.model;
const ROOM = "room_temp_climate_start_stop", TRIM = "damped_lwt_comfort_trim", MILD = "mild_weather_turnover_guard";
const replay = (kwh_saved, extra = {}) => ({ kwh_saved, days: 30, reason: null, ...extra });
const page = ({ lang = "en", modes = {}, unsuitable = {}, control = {}, log = { missed: { runs: 30, kwh: -0.4, solar_kwh: 9.2 }, gained: { runs: 0, solar_kwh: 0 } }, native = true } = {}) => {
  P.control.nativeStatus = () => native ? { functions: modes, unsuitable } : null;
  const states = { c: { attributes: { backtest: { blueprints: { [ROOM]: replay(11.2), [TRIM]: replay(0.7), [MILD]: replay(5, { reason: "no_room" }) } }, ...control } },
    w: { attributes: { schedule: { move_log: log }, tank_target: { follow: { sun: { runs: 2, solar_kwh: 3.2 } } } } }, z: { attributes: { missed_30d: { days: 12, solar_kwh: 20 } } }, s: { attributes: { periods: {} } },
    h: { state: "1", attributes: { tariff: { currency: "EUR", currency_status: "confirmed", periods: { month: { price_paid: 0.25 } } } } } };
  const hass = { config: { currency: "EUR" }, states };
  const m = { lang, T: P.i18n[lang], hass, tabs: ["savings", "control"], ids: { control: "c", dhw_usage: "w", solar: "z", savings: "s", heat_cost_total: "h" }, cash: (v) => "€" + v.toFixed(2), planned: [], today: {}, savings: [] };
  m.sv = P.views.savingsModel(m, {}, { sp: "month" });
  return { rows: P.views.missedRows(m), html: P.pages.savings(m) };
};
const text = (o) => page(o).rows.map((r) => r.join(": "));
assert.deepEqual(text(), ["Room Temperature Start/Stop: 11 kWh · €2.80", "Water Temperature Comfort Trim: little to gain", "Smart Hot Water: 9 kWh more own solar", "Solar Boost: 20 kWh more own solar (days: 12)"]);
const html = page().html;
assert.match(html, /data-savings-missed/); assert.match(html, /You could have saved/); assert.match(html, /Not part of the savings above/); assert.match(html, /data-tab="control"/);
assert.ok(!/More own solar for hot water/.test(html));
assert.match(html, /Estimated solar electricity for higher tank targets, last 30 days \(forecast, not metered\)\. Runs: 2\./);
assert.doesNotMatch(html, /Own solar that made the tank warmer/);
assert.equal(text({ modes: { [ROOM]: "act", smart_hot_water: "ask", solar_boost: "advise" }, unsuitable: { [TRIM]: ["x"] } }).length, 1);   // what is on, or does not suit, is left out
assert.equal(text({ control: { active: ["automation.a"], controllers: { "automation.a": { blueprint: ROOM }, "automation.old": { blueprint: TRIM } } } }).length, 3);
const all = Object.fromEntries([ROOM, TRIM, "smart_hot_water", "solar_boost"].map((id) => [id, "act"]));
assert.ok(!/data-savings-missed/.test(page({ modes: all }).html));
assert.deepEqual(text({ native: false }), []);                                                       // the modes are unknown: no claim
assert.match(page({ modes: all, log: { missed: { runs: 0 }, gained: { runs: 6, solar_kwh: 7.4 } } }).html, /Runs moved: 6\.<[^]*?>7 kWh</);
for (const lang of ["nl", "fr", "it", "de", "pl"]) { const h = page({ lang }).html; assert.ok(!/You could|little to gain|\{[nv]\}/.test(h)); assert.match(h, /data-savings-missed/); }
"""


def test_the_card_shows_only_functions_that_are_off() -> None:
    files = [str(card.FRONT / name) for name in card.FILES if name.startswith("dcm-planner-")]
    done = subprocess.run(["node", "-e", SCRIPT], input=json.dumps(files), text=True, capture_output=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr[-1800:]
