"""Plan links are advisory, device-neutral and attached only to future actions."""
from copy import deepcopy
import re
import shutil

import pytest

from tests.test_652_planner_card import LANGS, _node, _states, _text

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


async def test_planner_contextual_native_links(hass, monkeypatch):
    base = await _states(hass, monkeypatch, savings=False)
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    a = base["states"][pid]["attributes"]
    now = a["ts"]
    a["now"] = now
    a["price_kind"] = "fixed"
    a["price_evidence"] = {"status": "confirmed", "currency": "EUR",
        "verified_price_ts": [row["ts"] for row in a["price"]], "cost_status": "confirmed"}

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
        assert "blueprint_import" not in html
        assert re.findall(r'data-plan-feature="([^"]+)"><button type="button" data-tab="control"', html) == [
            "cheap_hours_preheat", "cheap_hours_preheat", "solar_boost", "smart_hot_water",
        ]
    fixed = _text(render["en"]["html"]["plan"])
    assert "Efficient Heating Timing Open Control to review this function." in fixed
    assert "With a fixed tariff" in fixed
    assert "The rate stays the same." in fixed and "power is cheap" not in fixed
    assert "electricity price ÷ COP" in _text(render["dynamic"]["html"]["plan"])
    for case in ("stale", "none"):
        assert "data-plan-feature" not in render[case]["html"]["plan"]


async def test_dutch_plan_keeps_mild_weather_as_optional_context(hass, monkeypatch):
    base = await _states(hass, monkeypatch, savings=False)
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    a = base["states"][pid]["attributes"]
    now = a["ts"]
    a.update(now=now, price_kind="fixed", price_evidence={"status": "confirmed", "currency": "EUR",
                 "verified_price_ts": [row["ts"] for row in a["price"]], "cost_status": "confirmed"}, house={"ok": True}, next=None,
             actions=[{"kind": "mild", "start": now + 1800, "end": now + 5400}])
    missing = deepcopy(base)
    missing["states"][pid]["attributes"].update(price=[], price_kind=None, house=None)
    rendered = _node({"quiet": {**base, "lang": "nl"}, "missing": {**missing, "lang": "nl"}})["cases"]
    quiet = rendered["quiet"]["html"]["plan"]
    assert "Geen aanpassing aanbevolen" in quiet and "Laat je verwarming" in quiet
    assert '<details class="tlx plan-context"><summary>Verwachting bekijken</summary>' in quiet
    assert "Zacht buiten. Je warmtepomp draait mogelijk in kortere cycli." in quiet
    assert _text(quiet).count("deze kaart voert het plan niet uit.") == 1
    assert "data-plan-feature" not in quiet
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
