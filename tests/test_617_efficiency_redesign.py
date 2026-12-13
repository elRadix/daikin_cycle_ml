"""#617: Efficiency card redesign — rows that open and close, now / min / avg /
max under every Live graph, 6 h and 12 h ranges, the Control tab focused on
what is active, a log of the last 10 changes, links to each blueprint's
manual and to its automation, "Add a blueprint" just above Help.

The control sensor comes from the real integration (test_574's states), the
card renders under Node in EN / NL / FR / IT.
"""
from __future__ import annotations

import re
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from homeassistant.core import HomeAssistant
from tests.test_574_control_card import _control_states, _with_control
from tests.test_efficiency_native_card import _case, _run, _text

LANGS = ["en", "nl", "fr", "it"]
HEAD = {"en": "Now", "nl": "Nu", "fr": "Actuel", "it": "Ora"}


def test_control_log_merges_blueprints_and_changes_newest_first() -> None:
    st = ct.new_state()
    ct.record_action(st, now=100.0, automation="automation.trim", blueprint="damped_lwt_comfort_trim",
                     kind="step", entity="number.off", old=0, new=1, reason="room cold", source="forecast")
    ct.record_change(st, now=200.0, entity="number.off", old=1, new=2, by="user")
    ct.record_change(st, now=150.0, entity="number.off", old=2, new=3, by="pending")   # not resolved yet: left out
    ct.record_change(st, now=300.0, entity="select.q", old="Off", new="On", by="external")
    log = ct.control_log(st)
    assert [e["by"] for e in log] == ["external", "user", "blueprint"]
    bp = log[-1]
    assert bp == {"ts": 100.0, "by": "blueprint", "automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim",
                  "kind": "step", "entity": "number.off", "old": 0, "new": 1, "reason": "room cold", "source": "forecast"}
    for i in range(20):
        ct.record_change(st, now=400.0 + i, entity="number.off", old=i, new=i + 1, by="readback")
    log = ct.control_log(st)
    assert len(log) == ct.LOG_SIZE == 10 and log[0]["ts"] == 419.0
    assert ct.summary(st, 500.0)["log"] == log


def _full(lang: str, ctl: dict[str, Any]) -> dict[str, Any]:
    case = _with_control(lang, ctl)
    for eid, st in case["states"].items():
        if eid.startswith("automation."):
            st["attributes"]["id"] = "1700000000" + str(len(eid))       # UI automations carry an id
    return case


@pytest.mark.asyncio
async def test_control_tab_log_links_and_order(hass: HomeAssistant) -> None:
    first, _ = await _control_states(hass)
    assert len(first["attributes"]["log"]) == 4                         # step, hold, release, by hand
    cases = {lang: _full(lang, first) for lang in LANGS}
    cases["yaml"] = _with_control("en", first)                         # no id: edit in YAML only
    cases["fresh"] = _case("en")                                      # the fixture: no blueprint yet
    out = _run(cases)["cases"]
    for lang in LANGS:
        html = out[lang]["html"]["control"]
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html)), lang
        assert html.count("<li data-log=") == 4, lang
        assert html.index('data-log="user"') < html.index('data-log="blueprint"'), lang   # newest first
        assert 'data-act="bp-edit"' in html and "docs/blueprints/damped_lwt_comfort_trim/README.md" in html, lang
        order = [m.group(1) for m in re.finditer(r'data-sec="(ctl-[a-z]+)"', html)]
        # #641 PR5: the catalog gained smart_hot_water + solar_boost, not installed here -> the add row returns
        assert order == ["ctl-log", "ctl-all", "ctl-sugg", "ctl-upd", "ctl-add"], (lang, order)   # #625 updates
        assert html.index('data-sec="ctl-sugg"') < html.index("BLUEPRINTS.md"), lang                # the guide below

    en = _text(out["en"]["html"]["control"])
    assert "Active now" in en and "By hand LWT offset · 1 → 2" in en
    yaml = out["yaml"]["html"]["control"]
    assert 'data-act="bp-edit" data-bp="automation.comfort_trim"' not in yaml and "Made in YAML" in _text(yaml)
    assert 'data-act="bp-edit" data-bp="automation.comfort_trim"' in out["en"]["html"]["control"]
    fresh = out["fresh"]["html"]["control"]
    assert re.findall(r'data-sec="(ctl-[a-z]+)"', fresh)[-1] == "ctl-add" and 'data-act="bp-add"' in fresh
    assert '<details class="sec" data-sec="ctl-add" open>' in fresh                    # open on a fresh install


def test_live_stats_ranges_and_sections() -> None:
    cases = {lang: _case(lang) for lang in LANGS}
    cases["6h"] = _case("en", range="6h")
    cases["12h"] = _case("en", range="12h")
    out = _run(cases)["cases"]
    for lang in LANGS:
        live = out[lang]["html"]["live"]
        assert '<table class="stats">' in live and f"<th>{HEAD[lang]}</th>" in live, lang
        assert all(f'data-range="{r}"' in live for r in ("30m", "3h", "6h", "12h", "24h")), lang
        curve = out[lang]["html"]["curve"]
        assert all(f'data-sec="{s}"' in curve for s in ("curve-24h", "curve-eff", "curve-spec")), lang
        assert 'data-sec="eff-spf"' in out[lang]["html"]["eff"], lang
    row = re.search(r'<tr data-stat="[^"]*"><td>.*?Leaving water</td>(.*?)</tr>', out["en"]["html"]["live"]).group(1)
    nums = [float(x) for x in re.findall(r"<td[^>]*>([\d.]+)", row)]
    assert len(nums) == 4 and nums[1] <= nums[2] <= nums[3]               # min <= avg <= max
    assert {"Leaving water", "rps", "Room"} <= {m for m in re.findall(r"</i>([^<]+)</td>", out["en"]["html"]["live"])}
    assert out["6h"]["html"]["live"] != out["12h"]["html"]["live"]
