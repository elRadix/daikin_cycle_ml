"""Half-hour DST civil-day boundaries belong to the display, not the solver."""
import json
import shutil
import subprocess
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from tests import test_652_planner_card as card
from tests.test_native_cards_responsive import _playwright


CASES = (
    ("Australia/Lord_Howe", date(2026, 10, 4), 23.5, 23),
    ("Australia/Lord_Howe", date(2026, 4, 5), 24.5, 24),
    ("Europe/Brussels", date(2026, 3, 29), 23, 23),
    ("Europe/Brussels", date(2026, 10, 25), 25, 25),
)


@pytest.mark.parametrize(("zone", "day", "elapsed", "count"), CASES)
def test_civil_timeline_keeps_remainder_out_of_the_full_hour_plan(zone, day, elapsed, count):
    tz = ZoneInfo(zone)
    start = datetime.combine(day, time(), tz).timestamp()
    end = datetime.combine(day + timedelta(days=1), time(), tz).timestamp()
    hours = dp.day_hours(day, tz)
    assert end - start == elapsed * dp.H
    assert len(hours) == count
    assert hours[-1] + dp.H <= end < hours[-1] + 2 * dp.H
    out = dp.build(day=day, tz=tz, now=start, inp={
        "prices": [(start, 0.30)], "price_kind": "fixed", "forecast_t": lambda _: 3.0,
        "house": {"fit": {"published": True, "ua_w_k": 190.0, "gains_w": 250.0},
                  "cooldown": {"published": True, "capacity_kwh_k": 9.0},
                  "room_c": 20.4, "target_c": 20.5},
        "dhw": {"reheats": [end - dp.H / 4], "cop_at": lambda _: 3.0},
    })
    assert out["start"] == start and out["end"] == end
    assert [r["ts"] for r in out["price"]] == hours
    assert [r["ts"] for r in out["hp_plan"]] == hours
    if elapsed != count:
        assert not any(a["kind"] == "dhw_reheat" for a in out["actions"])


_BROWSER = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const { chromium } = require("playwright");
const d = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch({args:["--no-sandbox"]});
  try {
    const p = await b.newPage({viewport:{width:360,height:900}});
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    await p.clock.install({time:new Date((d.before.now+60)*1000)});
    for (const f of d.files) await p.addScriptTag({path:f});
    await p.evaluate(({base,pid,before,zone}) => {
      const el = document.createElement("daikin-planner-card");
      el.setConfig({default_tab:"plan"}); document.body.append(el);
      base.config.time_zone=zone;
      base.states[pid].attributes=before;
      el.hass={...base,language:"en"};
    },d);
    const el = p.locator("daikin-planner-card");
    await el.locator("[data-plan-day='tomorrow']").click();
    const plot=el.locator(".plan-plot");
    const slots=plot.locator(".plan-hit");
    assert.equal(await slots.count(), d.count);
    assert.equal(await plot.locator(".plan-axis[text-anchor=end]").last().textContent(),"00:00");
    const last=await slots.last().evaluate(n=>{
      const end=n.ownerSVGElement.viewBox.baseVal.width-11;
      return (end-Number(n.getAttribute("x"))-Number(n.getAttribute("width")))/Number(n.getAttribute("width"));
    });
    assert.ok(Math.abs(last-(d.elapsed-d.count)) < 1e-6);
    assert.equal(await el.locator(".plan-partial").count(),Number(d.elapsed!==d.count));
    await p.clock.setSystemTime(new Date((d.during.now+60)*1000));
    await p.evaluate(({pid,during})=>{
      const el=document.querySelector("daikin-planner-card"), h=el.hass, p=h.states[pid];
      el.hass={...h,states:{...h.states,[pid]:{...p,attributes:during,last_updated:"today"}}};
    },d);
    await el.locator("[data-plan-day='today']").click();
    assert.equal(await slots.count(), d.count);
    assert.equal(await el.locator("[data-plan-day='tomorrow']").count(),1);
    assert.equal(await el.locator(".plan-partial").count(),Number(d.elapsed!==d.count));
    assert.deepEqual(errors,[]);
  } finally { await b.close(); }
})().catch(err=>{console.error(err); process.exit(1);});
"""


@pytest.mark.skipif(not shutil.which("node") or not _playwright(), reason="Playwright unavailable")
@pytest.mark.parametrize(("zone", "day", "elapsed", "count"), CASES)
async def test_live_civil_boundaries_show_tomorrow_and_mount_without_a_phantom_slot(
    hass, monkeypatch, zone, day, elapsed, count,
):
    tz = ZoneInfo(zone)
    results = []

    async def plans(c):
        await hass.config.async_set_time_zone(zone)
        for d in (day - timedelta(days=1), day):
            now = datetime.combine(d, time(12), tz).timestamp()
            results.append(await pb.async_refresh(hass, c, now=now))

    base = await card._states(hass, monkeypatch, savings=False, hook=plans)
    pid = next(eid for eid, value in base["entities"].items() if value["translation_key"] == "plan")
    before, during = results
    assert before["end"] == before["outlook"]["start"] == during["start"]
    assert before["outlook"]["end"] == during["end"] == during["outlook"]["start"]
    assert during["end"] - during["start"] == elapsed * dp.H
    assert len(before["outlook"]["price"]) == len(during["price"]) == count
    assert during["rolling"]["end"] - during["rolling"]["start"] == 24 * dp.H
    result = subprocess.run(
        ["node", "-e", _BROWSER],
        input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES], "base": base,
                          "pid": pid, "before": before, "during": during, "elapsed": elapsed,
                          "count": count, "zone": zone}),
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr


def _today_price_case(zone, day, count):
    from tests.test_1712_planner_tariff_display import _case

    tz = ZoneInfo(zone)
    start = datetime.combine(day, time(), tz).timestamp()
    end = datetime.combine(day + timedelta(days=1), time(), tz).timestamp()
    hours = dp.day_hours(day, tz)
    now = hours[-1] + dp.H  # all modeled slots ended, possibly before midnight
    c = _case("en")
    c["clock"] = now
    c["config"]["time_zone"] = zone
    a = c["states"]["sensor.daikin_cycle_ml_plan"]["attributes"]
    a.update(start=start, end=end, now=now, ts=now, hours=count,
             price=[{"ts": h, "v": 0.30, "level": "normal"} for h in hours],
             price_evidence={"status": "confirmed", "currency": "EUR", "cost_status": "confirmed",
                             "verified_price_ts": [], "verified_history_ts": hours})
    return c


@pytest.mark.parametrize(("zone", "day", "elapsed", "count"), CASES)
def test_today_price_chart_shares_civil_time_axis(zone, day, elapsed, count):
    import re

    c = _today_price_case(zone, day, count)
    html = card._node({"case": c})["cases"]["case"]["html"]["today"]
    svg = html.split('<svg class="pc"', 1)[1].split('</svg>', 1)[0]
    bars = re.findall(r'<rect x="([0-9.]+)" y="[0-9.]+" width="([0-9.]+)"[^>]+opacity="([0-9.]+)"', svg)
    assert len(bars) == count
    assert all(opacity == "0.35" for _, _, opacity in bars)
    gap = 480 - 14 - (float(bars[-1][0]) + float(bars[-1][1]) + .6)
    assert gap == pytest.approx((480 - 28) * (elapsed-count)/elapsed, abs=.2)


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_today_price_chart_leaves_partial_tail_in_mounted_card(tmp_path):
    zone, day, elapsed, count = CASES[0]
    script = r"""
const assert = require('node:assert/strict'), fs = require('node:fs');
const { chromium } = require('playwright');
const D = JSON.parse(fs.readFileSync(0,'utf-8'));
(async()=> {
  const b = await chromium.launch({args:['--no-sandbox']});
  try {
    const p = await b.newPage({viewport:{width:390,height:900}});
    await p.clock.install({time:new Date(D.fixture.clock*1000)});
    const errors=[]; p.on('pageerror', e => errors.push(e.message));
    for (const f of D.files) await p.addScriptTag({path:f});
    await p.evaluate(f => {
      const el = document.createElement('daikin-planner-card');
      el.setConfig({default_tab:'today'}); document.body.append(el);
      el.hass={...f,language:'en',locale:{language:'en'}, user:{id:'readonly',is_admin:false}};
    },D.fixture);
    const el = p.locator('daikin-planner-card');
    await el.locator('.dp-more[data-tab="plan"]').click();
    const plot=el.locator('.today-prices svg.pc');
    const bars=plot.locator('rect[opacity="0.35"]');
    assert.equal(await bars.count(),D.count);
    const gap=await bars.last().evaluate(n=>{
      const w=n.ownerSVGElement.viewBox.baseVal.width;
      return (w-14-Number(n.getAttribute('x'))-Number(n.getAttribute('width'))-.6)/(w-28);
    });
    assert.ok(Math.abs(gap-(D.elapsed-D.count)/D.elapsed)<.001);
    await p.screenshot({path:D.shot,fullPage:true});
    assert.deepEqual(errors,[]);
  } finally { await b.close(); }
})().catch(err=>{console.error(err);process.exit(1)});
"""
    result = subprocess.run(["node", "-e", script],
        input=json.dumps({"fixture": _today_price_case(zone, day, count), "files": [str(card.FRONT / f) for f in card.FILES],
                          "count": count, "elapsed": elapsed, "shot": str(tmp_path / "today-tariff-tail.png")}),
        capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr
