"""#573: an Altherma 3 R ERGA08EVH7 with an EHBH08EF6V wall hydrobox,
set up as erga08evh7, got the "model does not match your unit" repair:
the 08 kW E-series indoor rule only listed ERGA06EAV3 / ERGA08EAV3.
Replay of the reporter's diagnostics (corpus, 3 Dec, v1.36.1).
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.engine.model_catalog import (
    model_check,
    resolve_model_text,
)

FIX = Path(__file__).parent / "fixtures/diagnostics/erga08evh7_1_36_1_29cb1dc3fb_202612032220.json"
DOC = json.loads(FIX.read_text())
ATTRS = DOC["source"]["attributes"]


def _hass(attrs):
    st = SimpleNamespace(state="on", attributes=attrs)
    return SimpleNamespace(states=SimpleNamespace(
        get={"sensor.althermasensors": st}.get, async_all=lambda domain: []))


def test_report_had_the_false_mismatch():
    assert ATTRS["Unit model"] == "EHBH08EF6V" and DOC["entry"]["data"]["model"] == "erga08evh7"


def test_ehbh08_lists_erga08evh7():
    m = resolve_model_text("EHBH08EF6V")
    assert m.kind == "ambiguous"
    assert m.candidates == ["erga06eav3", "erga08eav3", "erga08evh7"]


@pytest.mark.parametrize("model, ok", [
    ("erga08evh7", True), ("erga06eav3", True), ("erga08eav3", True),
    ("epra12eav3", False), ("erga04eav3", False),
])
def test_model_check_on_the_reporter_unit(model, ok):
    check = model_check(_hass(ATTRS), model)
    assert check["unit_model"] == "EHBH08EF6V" and check["matches"] is ok


@pytest.mark.asyncio
async def test_no_repair_for_erga08evh7(hass):
    from homeassistant.helpers import issue_registry as ir

    from custom_components.daikin_cycle_ml import repairs
    from custom_components.daikin_cycle_ml.const import DOMAIN
    hass.states.async_set("sensor.althermasensors", "on", ATTRS)
    entry = MockConfigEntry(domain=DOMAIN, entry_id="e1", data={"model": "erga08evh7"})
    entry.add_to_hass(hass)
    coord = SimpleNamespace(entry=entry)
    repairs._check_model_mismatch(hass, "e1", coord)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "model_mismatch_e1") is None
    entry = MockConfigEntry(domain=DOMAIN, entry_id="e2", data={"model": "epra12eav3"})
    entry.add_to_hass(hass)
    coord = SimpleNamespace(entry=entry)
    repairs._check_model_mismatch(hass, "e2", coord)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "model_mismatch_e2")
    assert issue is not None
    assert "ERGA08EVH7" in issue.translation_placeholders["candidates"]
