"""#1918: hot water is judged per kWh of heat, and the card says what the figure counts."""
from __future__ import annotations

import datetime as dt
import json
import math
import subprocess
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine import control_savings as cs
from custom_components.daikin_cycle_ml.engine import savings as sv
from tests import test_652_planner_card as card
from tests.test_639_savings import VALUES, _base, _day, models_at

DHW = {"mean": 2.0, "cop": 3.5}


def _saved(dhw: dict[str, Any], el: float, th: float) -> float:
    return sv.judge(_day(dhw_el=el, dhw_th=th), _base(dhw=dhw), 1.0)["dhw_saved_kwh"]


def test_hot_water_is_compared_for_the_same_heat() -> None:
    assert _saved(DHW, 4.0, 18.0) == pytest.approx(18 / 3.5 - 4, abs=1e-3)      # much hot water at a good COP: a gain
    assert _saved({"mean": 2.0}, 4.0, 18.0) == -2.0                             # the weekday's kWh called it a loss
    assert _saved(DHW, 4.0, 14.0) == 0 and _saved(DHW, 1.0, 3.5) == 0           # more or less hot water: neither
    assert _saved(DHW, 4.0, 10.0) < 0                                           # a worse COP is a loss
    assert _saved(DHW, 0.0, 0.0) == 0                                           # a day without hot water saved nothing
    assert _saved(DHW, 1.5, 0.0) == 0.5                                         # no heat known: the weekday's kWh


def test_a_stored_baseline_gets_the_cop_of_its_own_days() -> None:
    new = sv.choose(None, VALUES, models_at, first_write_day=None, scheme="nl18", now=0)
    assert 3 < new["dhw"]["cop"] < 4.5
    old = {**new, "dhw": {k: v for k, v in new["dhw"].items() if k != "cop"}}
    later = [{**v, "dhw_th": v["dhw_th"] * 2} if v["day"] > new["last_day"] else v for v in VALUES]

    def again(stored: dict[str, Any], values: list[Any]) -> Any:
        return sv.choose(stored, values, models_at, first_write_day=None, scheme="nl18", now=9)
    assert again(old, later) == new                     # the days after the freeze do not count, all else stays
    assert again(new, later) == new
    assert again(old, []) == old                        # its days are gone: the weekday's kWh stays


def test_the_ledger_keeps_the_part_of_a_cooler_house() -> None:
    d0 = dt.datetime(2026, 12, 1, tzinfo=dt.UTC).timestamp()
    ctrls = cs.built_in({name: [(d0, math.inf)] for name in ("room_temp_climate_start_stop", "damped_lwt_comfort_trim", "smart_hot_water")})
    block = {"reason": None, "saved_kwh": 3.0, "less_heat_kwh": 1.0, "dhw_saved_kwh": 0.4}
    rows = {r["controller"]: r for r in cs.day_rows("2026-12-01", ctrls, block=block, heating={"el_kwh": 9.0}, t_out=5.0, price=None,
                                                    now=d0 + 86400, tz=dt.UTC)}
    room, water = rows["room_temp_climate_start_stop"], rows["smart_hot_water"]
    assert room["less_heat_kwh"] == 0.5 and "less_heat_kwh" not in water        # two heating functions: half each
    assert cs.aggregate([room, room])["less_heat_kwh"] == 1.0 and cs.aggregate([water])["less_heat_kwh"] is None


SCRIPT = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert"); global.window = global;
for (const f of JSON.parse(fs.readFileSync(0, "utf8"))) vm.runInThisContext(fs.readFileSync(f, "utf8"));
const P = window.DaikinPlannerCardParts, M = P.model;
const page = (lang, less, days = [{ day: "2026-12-27" }]) => {
  const controllers = { room: { blueprint: "room_temp_climate_start_stop", month: { kwh_delta: 12, less_heat_kwh: less } }, smart_hot_water: { blueprint: "smart_hot_water", month: { kwh_delta: 1, less_heat_kwh: null } } };
  const hass = { config: { currency: "EUR" }, states: { "sensor.s": { attributes: { controllers, days, baseline: {}, periods: { month: { key: "2026-12", days: 9, saved_kwh: 13 } } } } } };
  const m = { lang, T: P.i18n[lang], hass, ids: { savings: "sensor.s" }, cash: (v) => "€" + v, planned: [], today: {}, savings: M.savingsRows({ controllers }, hass).map((r) => ({ ...r, fmt: () => "" })) };
  m.sv = P.views.savingsModel(m, {}, { sp: "month" });
  return { sub: m.sv.energy.sub, parts: P.views.savingsParts(m) };
};
const en = page("en", 9);
assert.match(en.sub, /about 9.0 kWh comes from a cooler home\. Counted up to and including Sunday.*27/);
assert.equal((en.parts.functions.match(/cooler home/g) || []).length, 1);      // at the room only
assert.equal(en.parts.ledger.length, 2);
assert.match(page("en", -2).sub, /A warmer home cost about 2.0 kWh extra/);
assert.ok(!/home/.test(page("en", 0.04).sub) && !/home|Counted/.test(page("en", undefined, []).sub));
for (const lang of ["nl", "fr", "it", "de", "pl"]) { const s = page(lang, 9).sub; assert.match(s, /9,0 kWh/); assert.match(s, /27/); assert.ok(!/cooler|Counted|\{/.test(s), s); }
"""


def test_the_card_says_until_when_and_what_a_cooler_house_does() -> None:
    files = [str(card.FRONT / name) for name in card.FILES if name.startswith("dcm-planner-")]
    done = subprocess.run(["node", "-e", SCRIPT], input=json.dumps(files), text=True, capture_output=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr[-1800:]
