"""Area warnings use this home's saved area and a matching current estimate."""

import json
from html import unescape
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN
from tests.test_495_home_profile import BASE
from tests.test_571_building_profile_form import LANGS, _case, _run


@pytest.mark.parametrize(("area", "observed", "load", "warning"), [
    (0, 0, 807, ""), (None, None, 807, ""), (9, None, None, "**⚠ 9 m²**\n\n"),
    (9, 9, 807, "**⚠ 9 m² · 807 W/m²**\n\n"),
    (30, 30, 250, ""), (30, 30, 250.1, "**⚠ 30 m² · 250.1 W/m²**\n\n"),
    (120, 9, 807, ""), (120, 120, float("inf"), ""), (120, 120, 35, ""),
])
async def test_area_warning_in_options(hass, area, observed, load, warning):
    options = {} if area is None else {"floor_area_m2": area}
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": "sensor.room"}, options=options)
    entry.add_to_hass(hass)
    entry.runtime_data = SimpleNamespace(heat_loss={"specific": {"floor_area_m2": observed, "w_m2": load}})
    flow = hass.config_entries.options
    menu = await flow.async_init(entry.entry_id)
    form = await flow.async_configure(menu["flow_id"], user_input={"next_step_id": "home_profile"})
    assert form["description_placeholders"]["area_check"] == warning
    assert not form.get("errors")
    assert dict(entry.options) == options
    flow.async_abort(form["flow_id"])


def test_card_guidance_is_linked_and_localized():
    out = _run({lang: _case(lang, {"floor_area_m2": 9}) for lang in LANGS})
    for lang in LANGS:
        step = json.loads((BASE / "translations" / f"{lang}.json").read_text())["options"]["step"]["home_profile"]
        text = out["i18n"][lang]
        view = unescape(out["cases"][lang])
        assert text["p"]["floor_area_m2"] == step["data"]["floor_area_m2"]
        assert "{area_check}" in step["description"] and "15 °C" in step["data_description"]["floor_area_m2"]
        assert text["area_compare"] in step["description"] and text["area_compare"] in view
        assert text["area_guide"] in view and "15 °C" in view
        assert view.count('aria-describedby="pf-area-guide"') == view.count('id="pf-area-guide"') == 1
