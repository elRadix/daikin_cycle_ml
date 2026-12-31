"""#1616: which power heated the tank, from the energy meters."""
from __future__ import annotations

import json
import os
import subprocess
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import coordinator as coord
from custom_components.daikin_cycle_ml import dhw_sources as service
from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml import solar_tracker
from custom_components.daikin_cycle_ml.engine import dhw_sources as src
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from tests.test_1581_best_time import plan
from tests.test_508_period_reports_coordinator import _mk_db
from tests.test_652_planner_card import FILES, FRONT, LANGS, _clock, _hot_water, _states
from tests.test_native_cards_responsive import _playwright

DAY = 1_800_000_000.0 // 86400 * 86400
START, END = DAY + 11 * 3600, DAY + 12 * 3600


def meter(kw: float, step: float, start: float = DAY, end: float = DAY + 13 * 3600, first: float = 100.0) -> list[tuple[float, float | None]]:
    """A counter with the resolution ``step`` at a constant power."""
    count = int((end - start) / 3600 * kw / step)
    return [(start + i * step / kw * 3600, first + i * step) for i in range(count + 1)]


def test_a_coarse_counter_still_gives_the_power() -> None:
    found = src.steps(meter(4.0, 0.1))
    assert src.between(found, START, START + 300) * 12 == pytest.approx(4.0)
    assert src.between(found, END + 7200, END + 7300) == 0


def test_resets_silence_and_outages() -> None:
    assert src.steps([(0, 5.0), (60, 0.2), (120, 0.3)]) == [(0, 60, 0.2), (60, 120, pytest.approx(0.1))]
    assert src.steps([(0, 5.0), (60, 4.99), (120, 5.09)]) == [(60, 120, pytest.approx(0.1))]        # a small step back is no reset
    assert src.steps([(0, 5.0), (7200, 5.1)])[0][:2] == (5400, 7200)                                 # silent: it started recently
    assert src.steps([(0, 5.0), (60, None), (7200, 7.0)])[0][:2] == (0, 7200)                        # not known: spread over the gap
    assert src.steps([(0, 5.0), (0, 6.0)]) == [] == src.steps([])


@pytest.mark.parametrize(("row", "first", "expected"), [
    (dict(hp=1, solar=4, b_in=2), False, (1, 0, 0)),                    # solar for everything, the rest charges the battery
    (dict(hp=1, solar=1, b_out=.5, **{"import": .5}), False, (.5, .25, .25)),
    (dict(hp=1, **{"import": 3}, b_in=2), False, (0, 0, 1)),            # the grid charges the battery
    (dict(hp=1), False, (0, 0, 1)),
    (dict(hp=1, solar=2, export=1.4, b_out=.3), True, (.6, .3, .1)),
])
def test_the_heat_pump_gets_the_mix_of_the_house(row: dict[str, float], first: bool, expected: Any) -> None:
    assert src.split({**dict.fromkeys(src.NAMES, 0.0), **row}, first=first) == pytest.approx(expected)


def test_a_run_adds_up() -> None:
    found = {"hp": src.steps(meter(1.5, .01)), "solar": src.steps(meter(3.0, .1)), "import": src.steps(meter(.5, .001))}
    got = src.run(found, START, START + 3500, first=False)
    assert got
    kwh = got["kwh"]
    assert kwh["solar"] == pytest.approx(3.0 * 3500 / 3600, abs=.01)
    assert kwh["hp"] == pytest.approx(1.5 * 3500 / 3600, abs=.01) and kwh["direct"] == pytest.approx(kwh["hp"] * 6 / 7, abs=.02)
    assert src.run({}, START, END, first=False) is None


@pytest.fixture
async def usage(hass: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Any:
    db = await _mk_db(tmp_path)
    await ds.migrate_v36(db._require())
    units = {"sensor.hp": ("Wh", meter(1500.0, 10.0)), "sensor.pv": ("kWh", meter(3.0, .1)), "sensor.grid": ("kWh", meter(.5, .001))}

    units["sensor.empty"] = ("kWh", [(DAY - 9 * 86400, 5.0)])           # a battery that was not used

    async def points(_h: Any, entity: str, attr: bool, start: float, end: float, *, energy_unit: str) -> Any:
        assert attr is False
        rows = [(t, v / 1000 if v is not None and energy_unit == "Wh" else v)
                for t, v in units.get(entity, ("", []))[1] if t <= end]
        return [p for p in rows if p[0] < start][-1:] + [p for p in rows if p[0] >= start]

    for entity, (unit, _) in units.items():
        hass.states.async_set(entity, "1", {"unit_of_measurement": unit})
    monkeypatch.setattr(du, "_recorder_points", points)
    found = {"hp": ["sensor.hp"], "solar": ["sensor.pv"], "import": ["sensor.grid"], "export": [], "b_in": [], "b_out": ["sensor.empty"]}
    monkeypatch.setattr(solar_tracker, "meters", lambda *_: found)
    monitor = du.DhwUsage(hass, NS(db=db, options={}, detector=None))
    monitor.found, monitor.units = found, units
    yield monitor
    await db.async_close()


async def _cycle(usage: Any, start: float, end: float) -> None:
    await usage._conn().execute("INSERT INTO cycles (start_ts, end_ts, duration_s, mode, thermal_kw_avg, buh_used, cop_avg, outdoor_temp) VALUES (?, ?, ?, 'dhw', 5, 0, 3.4, 12)",
                                (start, end, end - start))


async def test_todays_runs_and_the_one_that_goes_on(usage: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    sources = usage.sources
    assert await sources.async_update(END, DAY) is False and sources.result is None
    await _cycle(usage, START, END)
    await _cycle(usage, START - 600, START - 500)                       # too short to say anything
    assert await sources.async_update(END + 60, DAY) is False           # not before five minutes
    assert await sources.async_update(END + 600, DAY) is True
    run = sources.result["runs"][0]
    assert sources.result["today"] and run["live"] is False and run["cop"] == 3.4 and run["outdoor"] == 12.0
    assert run["kwh"]["hp"] == pytest.approx(1.5, abs=.01) and run["kwh"]["solar"] == pytest.approx(3.0, abs=.01)       # Wh and kWh together
    assert not sources.done                                             # a slow meter may still report
    await sources.async_update(END + 1900, DAY)
    assert list(sources.done) == [(START, END)]
    monkeypatch.setattr(sources, "_meter", AsyncMock(side_effect=AssertionError))
    assert await sources.async_update(END + 2500, DAY) is False         # nothing is read again
    assert await sources.async_update(END + 86400, DAY + 86400) is True and sources.result["today"] is False


async def test_a_run_that_still_goes_on(usage: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coord, "_open_cycle_from_detector", lambda _d: {"start_ts": START, "mode": "dhw"})
    await usage.sources.async_update(START + 1500, DAY)
    assert usage.sources.result["runs"][0]["live"] and not usage.sources.done
    monkeypatch.setattr(coord, "_open_cycle_from_detector", lambda _d: {"start_ts": START, "mode": "heating"})
    assert await usage.sources.async_update(START + 3000, DAY) is True and usage.sources.result is None


async def test_without_a_solar_meter_or_heat_pump_energy(usage: Any) -> None:
    await _cycle(usage, START, END)
    usage.found["hp"] = ["sensor.gone"]
    assert await usage.sources.async_update(END, DAY) is False
    usage.found["solar"] = []
    assert await usage.sources.async_update(END + 900, DAY) is False and usage.sources.result is None
    assert service.LEAD_S > src.SPREAD_S


async def test_the_minute_tick_shows_it(usage: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("async_sample", "async_judge_schedule", "_readvise", "async_learn", "_load_runs"):
        monkeypatch.setattr(usage, name, AsyncMock())
    monkeypatch.setattr(usage.room, "async_update", AsyncMock())
    monkeypatch.setattr(usage.one_off, "async_tick", AsyncMock())
    monkeypatch.setattr(usage.repair, "async_run", AsyncMock(return_value=False))
    monkeypatch.setattr(usage, "_maybe_backfill", AsyncMock(return_value=False))
    monkeypatch.setattr(usage.prefill, "async_run", AsyncMock(return_value=False))
    monkeypatch.setattr(usage.sources, "async_update", AsyncMock(return_value=True))
    shown: list[float] = []
    monkeypatch.setattr(usage, "refresh", shown.append)
    usage._runs_ts = usage.profile_ts = usage.schedule_ts = du.time.time()  # current, no rollback
    monkeypatch.setattr(du, "_day_of", lambda _ts: ("x", 0))
    await usage._on_interval()
    assert len(shown) == 1


async def _update(usage: Any, now: float, day: float = DAY) -> Any:
    usage.sources.next = 0.0
    await usage.sources.async_update(now, day)
    return usage.sources.result


async def test_a_solar_meter_without_readings_is_not_a_run_without_sun(usage: Any) -> None:
    await _cycle(usage, START, END)
    usage.units["sensor.pv"] = ("kWh", [])
    run = (await _update(usage, END + 600))["runs"][0]
    assert run["kwh"] == {"hp": pytest.approx(1.5, abs=.01), "solar": None, "direct": None, "battery": None, "grid": None}
    usage.units["sensor.pv"] = ("kWh", [(DAY, 7.0)])                    # the same value all day: really no sun
    run = (await _update(usage, END + 600))["runs"][0]
    assert run["kwh"]["solar"] == 0 and run["kwh"]["grid"] == pytest.approx(1.5, abs=.01)


@pytest.mark.parametrize("unit", [None, "W"])
async def test_a_meter_without_an_energy_unit_is_not_kwh(usage: Any, unit: str | None) -> None:
    await _cycle(usage, START, END)
    usage.hass.states.async_set("sensor.pv", "1", {"unit_of_measurement": unit} if unit else {})
    assert (await _update(usage, END + 600))["runs"][0]["kwh"]["solar"] is None
    usage.hass.states.async_set("sensor.hp", "1", {})
    assert await _update(usage, END + 900) is None


async def test_a_battery_meter_without_readings_leaves_the_panels_known(usage: Any) -> None:
    await _cycle(usage, START, END)
    usage.units["sensor.empty"] = ("kWh", [(DAY, 5.0), (START + 600, None)])
    kwh = (await _update(usage, END + 600))["runs"][0]["kwh"]
    assert kwh["solar"] == pytest.approx(3.0, abs=.01) and kwh["battery"] is None
    usage.found["export"], usage.found["b_out"] = [], []                # the battery is no longer configured
    assert (await _update(usage, END + 900))["runs"][0]["kwh"]["battery"] == 0


async def test_a_late_reading_completes_the_run_and_then_it_stays(usage: Any) -> None:
    await _cycle(usage, START, END)
    whole = usage.units["sensor.pv"][1]
    usage.units["sensor.pv"] = ("kWh", [p for p in whole if p[0] < START + 60] + [(START + 60, None)])
    assert (await _update(usage, END + 2000))["runs"][0]["kwh"]["direct"] is None and not usage.sources.done
    usage.units["sensor.pv"] = ("kWh", [p for p in whole if p[0] < START + 60] + [(START + 60, None), (START + 900, 133.75), (END + 60, 136.0)])
    done = (await _update(usage, END + 2300))["runs"][0]
    assert done["kwh"]["solar"] and done["kwh"]["direct"] and usage.sources.done
    usage.units["sensor.pv"] = ("kWh", [])
    assert (await _update(usage, END + 2600))["runs"][0] == done


async def test_a_meter_that_never_answers_is_not_read_for_ever(usage: Any) -> None:
    await _cycle(usage, START, END)
    usage.units["sensor.pv"] = ("kWh", [])
    await _update(usage, END + 3 * 3600)
    assert not usage.sources.done
    await _update(usage, END + 6 * 3600)
    assert usage.sources.done


async def test_another_meter_counts_again(usage: Any) -> None:
    await _cycle(usage, START, END)
    first = (await _update(usage, END + 1900))["runs"][0]
    usage.units["sensor.pv2"] = ("kWh", meter(1.0, .1))
    usage.hass.states.async_set("sensor.pv2", "1", {"unit_of_measurement": "kWh"})
    usage.found["solar"] = ["sensor.pv2"]
    second = (await _update(usage, END + 2300))["runs"][0]
    assert first["kwh"]["solar"] == pytest.approx(3.0, abs=.01) and second["kwh"]["solar"] == pytest.approx(1.0, abs=.01)


async def test_every_run_of_today_and_an_old_last_run(usage: Any) -> None:
    for hour in (1, 4, 7, 11):
        await _cycle(usage, DAY + hour * 3600, DAY + hour * 3600 + 1800)
    got = await _update(usage, END)
    assert got["today"] and [r["start_ts"] for r in got["runs"]] == [DAY + h * 3600 for h in (1, 4, 7, 11)]
    later = DAY + 5 * 86400
    await _cycle(usage, DAY + 86400, DAY + 90000)                        # the heat pump meter was silent then
    usage.units["sensor.hp"][1].append((DAY + 80000, None))
    got = await _update(usage, later + 600, later)
    assert got["today"] is False and [r["start_ts"] for r in got["runs"]] == [DAY + 11 * 3600]


def test_readings_during_the_run() -> None:
    assert src.covers([(0, 1.0)], 100, 5000) and not src.covers([], 100, 5000)
    assert not src.covers([(3000, 1.0)], 100, 5000) and src.covers([(700, 1.0)], 100, 5000)
    assert src.covers([(0, 1.0), (200, None), (500, 1.1)], 100, 5000)    # a restart
    assert not src.covers([(0, 1.0), (200, None), (2500, 1.1)], 100, 5000)
    assert src.covers([(0, 1.0), (6000, None)], 100, 5000)               # silent only after the run
    assert src.steps([(0, 5.0), (7200, None), (7500, 5.1)])[0][:2] == (5400, 7500)
    hp = {"hp": [(0.0, 600.0, 1.0)], "solar": [(0.0, 600.0, 1.0)]}
    got = src.run(hp, 0, 600, first=True, unknown={"import"})
    assert got and got["kwh"]["direct"] == 1.0 and src.run(hp, 0, 600, first=True, unknown={"hp"}) is None


BROWSER = r"""
const { chromium } = require("playwright"), fs = require("fs"), assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch(process.env.DCM_TEST_CHROMIUM ? { executablePath: process.env.DCM_TEST_CHROMIUM } : {});
  const p = await b.newPage({ viewport: { width: 420, height: 900 }, deviceScaleFactor: 2 }), errors = [], out = { text: {} };
  p.on("pageerror", (e) => errors.push(e.message));
  await p.setContent("<style>body{margin:0;font:15px sans-serif;--secondary-text-color:#5f6b76;--secondary-background-color:#f2f5f8;--divider-color:#d5dbe1;--card-background-color:#fff;--primary-text-color:#1b2733}body.dark{background:#111;color:#e1e1e1;--secondary-text-color:#a5adb5;--secondary-background-color:#222;--divider-color:#383838;--card-background-color:#1c1c1c;--primary-text-color:#e1e1e1}daikin-planner-card,ha-card{display:block}</style>");
  await p.addScriptTag({ content: "customElements.define('ha-card',class extends HTMLElement{});" });
  for (const f of [D.setup, ...D.files]) await p.addScriptTag({ content: fs.readFileSync(f, "utf8") });
  await p.clock.install({ time: new Date(D.clock * 1000) });
  await p.evaluate((D) => { window.mount = (lang, solar, plan) => {
    document.querySelector("daikin-planner-card")?.remove();
    const card = document.createElement("daikin-planner-card"), states = structuredClone(D.base.states), a = states[D.sensor].attributes;
    a.solar_runs = solar;
    a.schedule = { ...a.schedule, move_plan: plan };
    card.setConfig({ language: lang, default_tab: "water" }); card._ui.page = "details";   // #1828: "Details" under the first screen
    document.body.append(card);
    card.hass = { ...D.base, states, language: lang, locale: { language: lang }, connected: true, user: { is_admin: true }, callWS: async () => ({}), callService: async () => {} };
  }; }, D);
  const panel = p.locator("daikin-planner-card .hw-best");
  const show = (lang, solar, plan) => p.evaluate((a) => window.mount(...a), [lang, solar, plan]);
  for (const lang of D.langs) {
    await show(lang, D.solar, D.plan);
    assert.equal(await panel.count(), 1);                                  // one panel, one graph
    assert.equal(await panel.locator("svg").count(), 1);
    out.text[lang] = await panel.innerText();
    assert.ok(await panel.evaluate((e) => e.scrollWidth <= e.clientWidth + 1), lang);
    if (D.shots && lang === "nl") for (const dark of [false, true]) {
      await p.evaluate((d) => document.body.classList.toggle("dark", d), dark);
      await panel.screenshot({ path: `${D.shots}/best-${dark ? "dark" : "light"}.png` });
    }
  }
  assert.equal(await panel.locator(".bt-seen").count(), 2);
  assert.equal(await panel.locator(".bt-sides").count(), 1);
  // One time axis: the measured bar of 10:21 stands between the expected ones of 09:00 and 11:00, next to that of 10:00.
  const lefts = (sel) => panel.locator(sel).evaluateAll((all) => all.map((e) => e.getBoundingClientRect().left));
  const real = (await lefts(".bt-seen"))[1], hours = await lefts(".bt-plan");
  assert.ok(hours[0] < real && real < hours[1] && hours[1] < hours[2]);
  const last = { today: false, runs: [{ ...D.solar.runs[1], live: true, cop: null, outdoor: null, kwh: { hp: 2, solar: 1.5, direct: 1, battery: 0, grid: 1 } }] };
  await show("en", last, null);
  out.last = await panel.innerText();
  for (const bad of [null, { runs: "x" }, { runs: [{ start_ts: 5 }] }, { runs: [{ ...D.solar.runs[0], kwh: { hp: 1, solar: null } }] }]) {
    await show("en", bad, null);
    assert.equal(await panel.count(), 0);
  }
  const unknown = { hp: 2, solar: null, direct: null, battery: null, grid: null };
  await show("nl", { today: true, runs: [0, 1, 2, 3].map((i) => ({ ...D.solar.runs[1], start_ts: D.solar.runs[1].start_ts + i * 600, ...(i === 3 ? { kwh: unknown } : {}) })) }, D.plan);
  assert.equal(await panel.locator(".bt-seen").count(), 4);
  assert.equal(await panel.locator(".bt-seen .bt-unknown").count(), 1);
  assert.ok(await panel.evaluate((e) => e.scrollWidth <= e.clientWidth + 1));
  out.unknown = await panel.innerText();
  if (D.shots) await panel.screenshot({ path: `${D.shots}/best-unknown.png` });
  await show("en", null, D.plan);
  assert.equal(await panel.locator(".bt-seen, .bt-measured").count(), 0);
  assert.deepEqual(errors, []);
  await b.close();
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_the_measured_run_is_in_the_graph_of_the_best_time(hass: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    async def hook(c: Any) -> None:
        await _hot_water(hass, c, monkeypatch)

    base = json.loads(json.dumps(await _states(hass, monkeypatch, savings=False, hook=hook), default=str))
    sensor = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    assert "solar_runs" in base["states"][sensor]["attributes"]
    now = _clock(base)
    facts = {"live": False, "cop": 3.5, "outdoor": 12.0}
    # The shares of a real winter run: sun with clouds, a little battery and grid.
    solar = {"today": True, "runs": [
        {"start_ts": now - 18000, "end_ts": now - 16200, "kwh": {"hp": .8, "solar": .3, "direct": .2, "battery": .25, "grid": .35}, **facts},
        {"start_ts": now - 6000, "end_ts": now, "kwh": {"hp": 2.73, "solar": 4.9, "direct": 2.62, "battery": .06, "grid": .05}, **facts}]}
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=100, check=False, input=json.dumps({
        "files": [str(FRONT / f) for f in FILES], "setup": str(FRONT / "dcm-setup.js"), "base": base, "sensor": sensor,
        "solar": solar, "plan": plan(), "langs": LANGS, "clock": now, "shots": os.environ.get("DCM_SHOTS")}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    nl = out["text"]["nl"]
    assert "ongeveer 98% van de 2,7 kWh kwam van je eigen zon en batterij" in nl and "Panelen maakten" in nl and "4,9 kWh" in nl and "Vandaag, gemeten" in nl
    assert "Het best om 12:00" in nl and "Maandag, verwacht" in nl
    assert len(set(out["text"].values())) == len(LANGS) and not any("{" in t or "undefined" in t or "NaN" in t for t in out["text"].values())
    assert "about 50% of the 2.0 kWh came from your own solar." in out["last"] and "Still running" in out["last"] and "day, measured" in out["last"]
    assert "Waar die vandaan kwam is niet bekend" in out["unknown"] and "Onbekend" in out["unknown"] and "NaN" not in out["unknown"]


def test_every_language_has_every_text() -> None:
    code = ("const fs=require('fs'),vm=require('vm'),window={};vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),{window,Math,Number,Array,Intl});"
            "process.stdout.write(JSON.stringify(window.DaikinPlannerCardParts.besttime.WORDS))")
    words = json.loads(subprocess.run(["node", "-e", code, str(FRONT / "dcm-planner-besttime.js")], capture_output=True, text=True, check=True).stdout)
    assert set(words) == set(LANGS) and all(set(words[k]["measured"]) == set(words["en"]["measured"]) for k in LANGS)


@pytest.mark.parametrize("outage", [[], [(START - 1, None)]])
async def test_short_run_with_no_solar_reading_remains_unknown(usage: Any, outage) -> None:
    usage.units["sensor.pv"] = ("kWh", outage)
    await _cycle(usage, START, START + 600)
    await usage.sources.async_update(START + 2400, DAY)
    row = usage.sources.result["runs"][0]
    assert row["kwh"]["hp"] == pytest.approx(.25, abs=.01)
    assert row["kwh"]["solar"] is None
    assert row["kwh"]["direct"] is None and row["kwh"]["grid"] is None
    assert not usage.sources.done


def test_short_meter_interval_requires_any_positive_duration_of_valid_coverage() -> None:
    assert not src.covers([], 100, 700)
    assert not src.covers([(700, 1.0)], 100, 700)
    assert not src.covers([(0, 1.0), (100, None)], 100, 700)
    assert src.covers([(0, 1.0)], 100, 700)
    assert src.covers([(0, 1.0), (200, None), (400, 1.2)], 100, 700)
    assert not src.covers([(0, 1.0)], 700, 700)
