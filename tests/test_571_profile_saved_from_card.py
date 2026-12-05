"""#571: a home profile saved from the Building card was not shown again.

The card saves through ``set_home_profile``; the service wrote the entry
options but nothing reloaded the integration (on HA 2026.11+ only the
Configure flow reloads, the options listener is not registered). The
coordinator kept its old options, so the peak-load sensor's ``profile``
attribute (what the card's Profile tab shows) stayed empty. Replay of the
reporter's diagnostics (corpus, 1 Dec, v1.36.1): options hold
``semi_detached`` / ``2015_later`` / ``underfloor``, the sensor all None.
"""
from __future__ import annotations

import json
from pathlib import Path

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN, HOME_PROFILE_KEYS

FIX = Path(__file__).parent / "fixtures/diagnostics/erga08evh7_1_36_1_00d1db6c66_202612011834.json"
DOC = json.loads(FIX.read_text())
SRC = "sensor.althermasensors"
PROFILE = {k: DOC["entry"]["options"][k] for k in ("home_type", "build_period", "heating_system", "room_source")}


def _peak(hass):
    st = next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("building_peak_load"))
    return st.attributes["profile"]


def test_report_had_the_options_but_not_the_sensor():
    peak = DOC["entities"]["sensor:building_peak_load"]
    assert PROFILE == {"home_type": "semi_detached", "build_period": "2015_later",
                       "heating_system": "underfloor", "room_source": "auto"}
    assert all(v is None for v in peak["attributes"]["profile"].values())


async def test_profile_saved_from_the_card_is_shown_again(hass, monkeypatch):
    # conftest stubs the reload out for unit tests: this one needs the real one
    cls = type(hass.config_entries)
    for name in ("async_reload", "async_schedule_reload"):
        monkeypatch.setattr(hass.config_entries, name, getattr(cls, name).__get__(hass.config_entries))
    hass.states.async_set(SRC, "Online", DOC["source"]["attributes"])
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": SRC, "model": "erga08evh7"},
                            options={"compressor_rps_threshold": 3})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert all(v is None for v in _peak(hass).values())
    # the card's request: the form's values and the entry id
    data = {**PROFILE, "floor_area_m2": 142.0, "design_temp_c": -7.0, "entry_id": entry.entry_id}
    out = await hass.services.async_call(DOMAIN, "set_home_profile", data, blocking=True, return_response=True)
    assert out["profile"]["home_type"] == "semi_detached"
    await hass.async_block_till_done()
    assert entry.options["floor_area_m2"] == 142.0 and entry.options["compressor_rps_threshold"] == 3
    # the integration reloaded: the coordinator and the sensor read the new profile
    assert entry.runtime_data.options["home_type"] == "semi_detached"
    shown = _peak(hass)
    assert set(shown) == set(HOME_PROFILE_KEYS)
    assert {k: shown[k] for k in PROFILE} == PROFILE and shown["floor_area_m2"] == 142.0
    # saving the same profile again changes nothing and does not reload
    coord = entry.runtime_data
    await hass.services.async_call(DOMAIN, "set_home_profile", data, blocking=True, return_response=True)
    await hass.async_block_till_done()
    assert entry.runtime_data is coord
    assert await hass.config_entries.async_unload(entry.entry_id)
