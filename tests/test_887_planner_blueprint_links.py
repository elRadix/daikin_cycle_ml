"""Plan links are advisory, device-neutral and attached only to future actions."""
from copy import deepcopy
from urllib.parse import parse_qs, urlsplit
import re
import shutil

import pytest

from tests.test_652_planner_card import LANGS, _node, _states, _text

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


async def test_planner_contextual_blueprint_links(hass, monkeypatch):
    base = await _states(hass, monkeypatch, savings=False)
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    a = base["states"][pid]["attributes"]
    now = a["ts"]
    a["now"] = now
    a["price_kind"] = "fixed"

    def action(kind, offset, **kwargs):
        return {"kind": kind, "start": now + offset, "end": now + offset + 900, **kwargs}

    a["actions"] = [
        action("preheat", 120), action("coast", 1800), action("solar_boost", 3600),
        action("dhw_reheat", 5400, moved=True, planned=now + 7200),
        action("dhw_reheat", 7200, moved=False), action("cheap", 8100),
        action("preheat", -3600), action("dhw_reheat", 9000),  # history and unlabeled schedule
    ]
    variant = deepcopy(base)
    variant["states"][pid]["attributes"]["price_kind"] = "dynamic"
    none = deepcopy(base)
    none["states"][pid]["attributes"].update(actions=[], next=None)
    render = _node({**{lang: {**base, "lang": lang} for lang in LANGS},
                    "dynamic": variant, "stale": {**base, "clock": now + 86400}, "none": none})["cases"]
    for lang in LANGS:
        html = render[lang]["html"]["plan"]
        links = re.findall(r'data-plan-blueprint="([^"]+)"><a href="([^"]+)"', html)
        assert [x[0] for x in links] == [
            "cheap_hours_preheat", "cheap_hours_preheat", "solar_boost", "smart_hot_water",
        ]
        for slug, href in links:
            parsed = urlsplit(href)
            assert parsed.scheme == "https" and parsed.netloc == "my.home-assistant.io"
            assert parse_qs(parsed.query)["blueprint_url"] == [
                "https://github.com/elRadix/daikin_cycle_ml/blob/beta/blueprints/automation/daikin_cycle_ml/" + slug + ".yaml",
            ]
    fixed = _text(render["en"]["html"]["plan"])
    assert "Efficient Heating Timing Create an automation from this blueprint and start in Advise mode." in fixed
    assert "With a fixed tariff" in fixed
    assert "The rate stays the same." in fixed and "power is cheap" not in fixed
    assert "electricity price ÷ COP" in _text(render["dynamic"]["html"]["plan"])
    for case in ("stale", "none"):
        assert "data-plan-blueprint" not in render[case]["html"]["plan"]


async def test_dutch_plan_keeps_mild_weather_as_optional_context(hass, monkeypatch):
    base = await _states(hass, monkeypatch, savings=False)
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    a = base["states"][pid]["attributes"]
    now = a["ts"]
    a.update(now=now, price_kind="fixed", house={"ok": True}, next=None,
             actions=[{"kind": "mild", "start": now + 1800, "end": now + 5400}])
    missing = deepcopy(base)
    missing["states"][pid]["attributes"].update(price=[], price_kind=None, house=None)
    rendered = _node({"quiet": {**base, "lang": "nl"}, "missing": {**missing, "lang": "nl"}})["cases"]
    quiet = rendered["quiet"]["html"]["plan"]
    assert "Geen aanpassing aanbevolen" in quiet and "Laat je verwarming" in quiet
    assert '<details class="tlx plan-context"><summary>Verwachting bekijken</summary>' in quiet
    assert "Zacht buiten. Je warmtepomp draait mogelijk in kortere cycli." in quiet
    assert quiet.count("Daikin Cycle ML schakelt niets.") == 2  # header tooltip and one visible footer
    assert _text(quiet).count("Daikin Cycle ML schakelt niets.") == 1
    assert "data-plan-blueprint" not in quiet
    unknown = _text(rendered["missing"]["html"]["plan"])
    assert "Geen aanpassing aanbevolen" not in unknown and "Laat je verwarming" not in unknown


async def test_planner_coast_copy_uses_rate_evidence(hass, monkeypatch):
    base = await _states(hass, monkeypatch, savings=False)
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    a = base["states"][pid]["attributes"]
    now = a["ts"]
    h = now - now % 3600
    a.update(now=now, price_kind="dynamic", next=None,
             actions=[{"kind": "coast", "start": h + 3600, "end": h + 7200}],
             price=[{"ts": h + i * 3600, "v": 0.25, "level": None} for i in range(6)])
    variable = deepcopy(base)
    variable["states"][pid]["attributes"]["price"][1].update(v=0.4, level="expensive")
    en = _node({"flat": base, "variable": variable})["cases"]
    assert "Let stored heat" in _text(en["flat"]["html"]["plan"])
    assert "dear hours" not in _text(en["flat"]["html"]["plan"])
    assert "dear hours" in _text(en["variable"]["html"]["plan"])
