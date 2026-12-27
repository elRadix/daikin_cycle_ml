"""Conservative full-reheat provenance and honest held-out learning evidence."""
import json
import shutil
import subprocess
from datetime import UTC, date, datetime, timedelta

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_learning as learning
from custom_components.daikin_cycle_ml.engine import dhw_stock as stock
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from tests.test_hotwater_advice_ui import FILES, NODE_LOADER


def test_a_lower_partial_reheat_cannot_relabel_stock_as_full():
    # Synthetic generalized stratification case: earlier ordinary reheats
    # reached the same hot level. A later lower end is not a comparable full
    # refill, even when it lasted an hour and has a positive heat estimate.
    runs = []
    samples = []
    for i, end_c in enumerate([54., 54., 54., 54., 54., 41.]):
        start = i * 7200.
        runs.append(dict(start_ts=start, end_ts=start + 3600, kwh=8., compressor_only=True))
        samples.extend([(start, 39., tank.OBSERVED), (start + 3600, end_c, tank.OBSERVED)])
    learned = stock.learn(samples, runs, 230.)
    assert learned and learned["reference_c"] == 54.
    full = stock.last_full(samples, runs, learned["reference_c"])
    assert full is None
    known = stock.last_full(samples, runs[:-1], learned["reference_c"])
    assert known == 54.
    partial = stock.of(230., {**learned, "full_c": full})
    assert partial.usable(41.) < stock.of(230., {**learned, "full_c": 41.}).usable(41.)
    # No missing end (or too-short partial run) may certify the previous run.
    assert stock.last_full(samples[:-1], runs, learned["reference_c"]) is None
    assert stock.last_full(samples, [*runs[:-1], dict(runs[-1], end_ts=runs[-1]["start_ts"] + 300)], 54.) is None
    assert stock.last_full(samples, [], 54.) is None


@pytest.mark.parametrize(("layout", "age", "upper"), [(False, 0, 52.), (True, 121, 52.), (True, -1, 52.), (True, 0, 999.)])
def test_only_fresh_known_upper_probe_can_explain_remaining_showers(layout, age, upper):
    day = date(2026, 12, 21)
    now = datetime.combine(day, datetime.min.time(), UTC).timestamp()
    r = dict(date=day.isoformat(), week=[[]], reserve_kwh=1.)
    usage = dict(draws=[], kwh_drawn=0., stock=dict(share=.5, typical=.6, full_c=53.))
    plan = dict(tank_c=36., heating=False, tank_layout_r8t_upper=layout,
                second_probe_display=dict(temp_c=upper, reported_ts=now-age))
    assert learning.live(r, usage, plan, now, UTC, 230., None)["showers"] == 0.
    assert "gradient_k" not in learning.live(r, usage, plan, now, UTC, 230., None)
    plan.update(tank_layout_r8t_upper=True, second_probe_display=dict(temp_c=52., reported_ts=now))
    assert learning.live(r, usage, plan, now, UTC, 230., None)["showers"] > 0.
    plan.update(tank_c=52., second_probe_display=dict(temp_c=45., reported_ts=now))
    colder = learning.live(r, usage, plan, now, UTC, 230., None)["showers"]
    del plan["second_probe_display"]
    assert colder < learning.live(r, usage, plan, now, UTC, 230., None)["showers"]


def test_only_genuine_recent_endpoint_can_certify_full_stock():
    start = 1_800_000_000.
    end = start + 3600
    runs = [dict(start_ts=start - 7200, end_ts=start - 3600), dict(start_ts=start, end_ts=end)]
    earlier = [(start - 3600, 54., tank.OBSERVED)]
    held = [*earlier, (end - 180, 54., tank.OBSERVED), (end - 120, 54., tank.HEATING),
            (end, 54., 0)]
    assert stock.last_full(held, runs, 54.) is None
    rebuilt = [*held, (end, 54., tank.OBSERVED | tank.HOURLY)]
    assert stock.last_full(rebuilt, runs, 54.) is None
    actual = [*held[:-1], (end - 60, 53., tank.OBSERVED | tank.HEATING), (end, 54., 0)]
    assert stock.last_full(actual, runs, 54.) == 53.


def test_subthreshold_draw_followed_by_partial_reheat_is_not_certified():
    # No tap-flow observations: a small fall could be a shower, cooling or
    # mixing. A later lower endpoint cannot identify its time or energy.
    start = 1_800_000_000.
    temps = [54.] * 30 + [53.8, 53.6, 53.4] + [53.4] * 90
    temps += [max(35., 53.4 - i) for i in range(1, 21)] + [35.] * 60
    series = [(start + i * 60, temp, tank.OBSERVED) for i, temp in enumerate(temps)]
    end = series[-1][0]
    series += [(end + i * 60, 35. + i / 10., tank.HEATING | tank.OBSERVED) for i in range(1, 61)]
    raw = tank.draws(series, 230.)
    runs = [dict(start_ts=start - 3600, end_ts=start, kwh=8., compressor_only=True),
            dict(start_ts=end, end_ts=series[-1][0], kwh=3., compressor_only=True)]
    assert len(raw) == 1 and raw[0]["onset_ts"] > start + 90 * 60
    # Conservative balance cannot fabricate a separate event for the earlier
    # fall using an incomplete refill as a measured energy replacement.
    assert balance.reconcile(raw, series, runs, 230., 1.) == raw
    assert stock.last_full(series, runs, 54.) is None


def test_variable_weekday_timing_uses_close_pooled_evidence_without_erasing_distinct_routine():
    day = date(2026, 12, 21)
    h = {day - timedelta(days=i): [(435, 1.)] for i in range(1, 29)}
    mondays = sorted(d for d in h if d.weekday() == 0)
    for d, when in zip(mondays, [400, 410, 440, 450], strict=True):
        h[d] = [(when, 1.)]
    assert learning.adaptive(day, h)[0] == [(435, 1., 1.)]
    for d in mondays:
        h[d] = [(410, 1.)]
    assert learning.adaptive(day, h)[0] == [(410, 1., 1.)]
    for d, when in zip(mondays, [380, 385, 400, 405], strict=True):
        h[d] = [(when, 1.)]
    assert learning.adaptive(day, h)[0][0][0] == 392


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_learning_card_distinguishes_historical_policy_from_recent_model_comparison():
    check = r'''() => {
      const P = window.DaikinPlannerCardParts;
      const now = Math.floor(Date.now()/1000), result = {};
      for (const language of ["en","nl","fr","it","de","pl"]) {
        const history = {days:5,predictions:0,draws:12,hits:0,precision:null,recall:0,mae:4};
        const comparison = {days:7,predictions:10,draws:12,hits:8,precision:.8,recall:.667,mae:1.2};
        const v = {days:14,adaptive:true,seven:history,thirty:history,baseline:history,candidate:comparison};
        const attrs = {tank_c:45,profile:{ready:true,weekdays:{}},learning_v2:v,comfort_plan:{mode:"advice",estimated:true,status:"enough",as_of:now,tank_sample_ts:now,tank_c:45}};
        const hass = {language,config:{time_zone:"UTC"},states:{"sensor.plan":{state:"ok",attributes:{start:now-3600,end:now+23*3600}},"sensor.water":{state:"1",attributes:attrs}},entities:{"sensor.plan":{platform:"daikin_cycle_ml",translation_key:"plan",device_id:"hp"},"sensor.water":{platform:"daikin_cycle_ml",translation_key:"dhw_usage",device_id:"hp"}}};
        const render = () => Object.values(P.water.parts(P.model.buildModel(hass,{device_id:"hp"},{}))).filter((x) => typeof x === "string").join(""); // #1828: the tab is built from parts
        const fresh = render();
        delete v.baseline; delete v.candidate;
        result[language] = [fresh, render()];
      }
      return result;
    }'''
    p = subprocess.run(["node", "-e", NODE_LOADER], input=json.dumps({"files": FILES, "check": check}),
                       capture_output=True, text=True, timeout=60, check=False)
    assert p.returncode == 0, p.stderr
    result = json.loads(p.stdout)
    for new, old in result.values():
        assert 'class="muted hw-learning-policy"' in new and 'class="muted hw-learning-models"' in new
        assert "80%" in new and "67%" in new and "80%" not in old
        assert "undefined" not in new and 'class="muted hw-learning-models"' not in old
