"""#1610: no later hot-water run is announced while the tank is too empty to wait for it."""
from __future__ import annotations

import copy
from unittest.mock import Mock

from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import day_plan
from tests.test_1581_best_time import H, plan
from tests.test_642_dhw_schedule import REAL, _setup, _with_onecta
from tests.test_1581_best_time_card import LANGS, pytestmark as node, render, text


def test_only_a_later_start_can_wait():
    assert du._later({"compare": {"usual_ts": 0.0, "best_ts": 3600.0, "minutes": 60}}) == (0.0, 7200.0)
    assert du._later({"compare": {"usual_ts": 0.0, "best_ts": 0.0}}) is du._later({"compare": None}) is None


def test_the_day_plan_keeps_the_usual_time():
    move = plan()
    usual, best = move["compare"]["usual_ts"], move["compare"]["best_ts"]
    assert best > usual

    def slot(found):
        hours = [usual - H + i * H for i in range(12)]
        rows = [{"v": 10.0, "kw": 0.0} for _ in hours]
        row, = day_plan.dhw_moves([usual], hours=hours, now=usual - 1800, price=rows, solar=rows, t_out=rows,
                                  cop_at=lambda _: 3.0, heat_kwh=8.0, loss_kw=0.0, export_price=None,
                                  best_time=pb._best_time({"move_plan": found}))
        return row["start"], row["moved"], row["saving_kwh"]
    assert slot(move)[:2] == (best, True)
    assert slot({**move, "wait": "tank_low"}) == (usual, False, 0.0)
    assert slot({**move, "wait": "no_use"})[:2] == (best, True)             # #1612


@node
def test_the_card_says_why():
    waiting = {**plan(), "wait": "tank_low"}
    out = render(*[(waiting, lang, False) for lang in LANGS], (plan(), "nl", False))["html"]
    for markup, lang in zip(out, LANGS, strict=False):
        assert "bt-wait" in markup and "{" not in text(markup).split("kWh")[0], lang
    assert "Deze keer blijft het 11:00: de tank is bijna leeg" in text(out[1])
    assert "bijna leeg" not in text(out[-1])
    allowed = render(*[({**plan(), "wait": "no_use"}, lang, False) for lang in LANGS])["html"]      # #1612
    assert all("bt-wait" in markup and "{" not in text(markup).split("kWh")[0] for markup in allowed)
    assert "Daarom mag hij wachten tot 12:00" in text(allowed[1])



async def test_the_schedule_check_marks_a_low_tank(hass, monkeypatch):
    c = (await _setup(hass)).runtime_data
    tank = c.dhw_tank
    await _with_onecta(hass, {"water_heater.altherma": REAL["water_heater.water_heater"]})
    er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "tank-1", suggested_object_id="altherma")
    hass.states.async_set("water_heater.altherma", "auto")
    found = plan()
    monkeypatch.setattr(du.best, "plan", lambda *_, **k: dict(found))

    async def judge(status):
        c.dhw_usage, c.plan_hint = {"comfort_plan": {"status": status}}, Mock()
        return (await tank.async_judge_schedule())["move_plan"].get("wait"), c.plan_hint.call_count
    await judge("enough")
    assert await judge("enough") == (None, 0)
    assert await judge("low") == ("tank_low", 1)             # and the day plan is made again
    # #1612: nobody uses hot water before the later run is done, so the run may wait.
    monkeypatch.setattr(du.comfort, "quiet", lambda *_: True)
    assert await judge("low") == ("no_use", 1)
    # DCM moved the run before the tank ran low: the plan shows the new time.
    monkeypatch.setattr(tank, "_original_raw", copy.deepcopy)
    assert await judge("low") == (None, 1)
