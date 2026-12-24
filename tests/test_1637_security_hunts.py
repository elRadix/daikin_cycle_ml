"""#1637: five gaps from a security review: card HTML, readings, diagnostics, services, datasheets."""
from __future__ import annotations

import json
import time
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import card_setup, dhw_target, dhw_target_set, dhw_usage
from custom_components.daikin_cycle_ml import diagnostics as diag
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import blueprint_tuning, energy_detect
from custom_components.daikin_cycle_ml.engine import model_datasheets as md
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry
from tests.test_427_cards_live_states import CARDS, FIXTURE, _render
from tests.test_574_blueprint_support import _setup

MARK = "<img src=x onerror=alert(1)>"
SHEET = {"family": "Split", "kw": 8, "lwt_min": 25, "lwt_max": 60, "nom_cop": 4.5,
         "points": [{"label": "A7/W35", "t_out": 7, "t_lwc": 35, "cop": 4.5}]}


# ---------- 1. the YAML cards show an attribute as text ----------

@pytest.mark.parametrize("dark", [False, True])
def test_yaml_cards_show_the_model_as_text(dark: bool) -> None:
    dump = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for state in dump["states"].values():
        for key in ("model", "configured_model", "family", "refrigerant"):
            if isinstance(state["attributes"].get(key), str):
                state["attributes"][key] = f"{key}{MARK}'\"&"
    cards = _render(dump, "nl", dark)
    assert set(cards) == {c.parent.name for c in CARDS}
    for name, blocks in cards.items():
        out = "".join(str(b) for b in blocks)
        assert "<img" not in out.lower(), name
        assert "family&#60;img src=x onerror=alert(1)&#62;&#39;&#34;&#38;" in out, name


# ---------- 2. "nan" and "inf" are no reading ----------

@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "1e999", float("nan"), float("inf"), 10**400])
def test_a_value_that_is_no_number_is_no_reading(value: Any) -> None:
    for parse in (dhw_usage._num, dhw_target_set._number, dhw_target._num, card_setup._num,
                  blueprint_tuning._num, energy_detect._num):
        assert parse(value) is None, parse.__module__
        assert parse(51) == 51.0


async def test_nan_confirms_no_tank_target(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    number, sensor = "number.target", "sensor.reported"
    monkeypatch.setattr(dhw_target_set, "_sources", lambda *_: {sensor: None})
    hass.states.async_set(number, "48")
    hass.states.async_set(sensor, "48")
    change = dhw_target_set.TargetChange(hass)
    seen = {"entity": number, "route": "espaltherma", "by": "set", "reason": None}
    change.begin(seen, 51.0, None, time.time() - 1)
    asked = change.request
    assert asked is not None
    hass.states.async_set(number, "51")
    hass.states.async_set(sensor, "nan")
    assert not change._confirmed(asked, seen, None)
    hass.states.async_set(sensor, "51")
    assert change._confirmed(asked, seen, None)


def test_a_price_without_a_value_is_no_price(hass: HomeAssistant) -> None:
    coord = SimpleNamespace(energy_setup={"lines": {"import_price": {"entity": "sensor.price"}}}, options={})
    hass.states.async_set("sensor.price", "nan")
    assert dhw_usage._price(hass, coord) is None
    hass.states.async_set("sensor.price", "0.31")
    assert dhw_usage._price(hass, coord) == 0.31


# ---------- 3. diagnostics are made to be shared ----------

async def test_diagnostics_hold_no_person_phone_or_chat(hass: HomeAssistant) -> None:
    private = {"native_notify_admin": "user-id-1234", "native_notify_mobile": "notify.mobile_app_anna",
               "native_notify_mobile_entry": "app-entry-1234", "native_notify_telegram_event": "event.anna_bot",
               "native_notify_telegram_entry": "bot-entry-1234", "native_notify_telegram_chat": "987654321",
               "native_notify_target": "notify.anna", "floor_heating_area_m2": 83.25}
    entry = await _setup(hass, {"compressor_rps_threshold": 3, "native_notify_path": "/lovelace/0", **private})
    entry.runtime_data.data.attrs.update({"IP": "10.1.2.3", "Link": "http://anna:geheim@10.1.2.3/x"})
    out = await diag.async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(out, default=str)
    for value in (*private.values(), "anna", "geheim"):
        assert str(value) not in text, value
    assert out["entry"]["options"]["native_notify_path"] == "/lovelace/0"
    assert out["coordinator"]["attrs_sample"].get("IP") in (None, "**REDACTED**")


# ---------- 4. a service works on a Daikin Cycle ML entry only ----------

async def test_an_entry_of_another_integration_is_refused(hass: HomeAssistant) -> None:
    await _setup(hass)
    other = MockConfigEntry(domain="other")
    other.add_to_hass(hass)
    calls: list[str] = []
    other.runtime_data = SimpleNamespace(store=SimpleNamespace(reset=lambda _c: calls.append("reset")))
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(DOMAIN, "reset_counters", {"entry_id": other.entry_id}, blocking=True)
    assert err.value.translation_key == "unknown_entry" and not calls


# ---------- 5. an imported datasheet is plain text of a sane size ----------

def _errors(spec: dict[str, Any], key: str = "MY08") -> list[str]:
    clean, errors = md.validate_user_payload({"schema_version": 1, "models": {key: spec}})
    assert bool(clean) is not bool(errors)
    return errors


def test_datasheet_import_refuses_markup_and_oversize() -> None:
    assert _errors(SHEET) == []
    point = SHEET["points"][0]                      # type: ignore[index]
    for bad in ({"family": MARK}, {"family": ["x"]}, {"family": ""}, {"family": "x" * 81}, {"note": MARK},
                {"note": "x" * 1001}, {"points": [point] * 201}, {"points": [{**point, "label": MARK}]},
                {"points": [{**point, "label": 5}]}):
        assert _errors({**SHEET, **bad}), bad
    assert _errors(SHEET, MARK) and _errors(SHEET, "x" * 65)
    assert md.load_bundled()                        # every shipped model passes the same rules


async def test_a_deeply_nested_file_is_an_import_error(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    answer = await hass.services.async_call(
        DOMAIN, "import_datasheet", {"entry_id": entry.entry_id, "payload": "[" * 200_000}, blocking=True, return_response=True)
    assert answer is not None and answer["imported"] == [] and "json parse error" in answer["errors"][0]


async def test_a_name_imported_before_is_cleaned(hass: HomeAssistant) -> None:
    await md.save_user(hass, "e1", {"MY08": {**SHEET, "family": f"Split{MARK}"}})
    assert (await md.load_user(hass, "e1"))["MY08"]["family"] == "Splitimg src=x onerror=alert(1)"
