"""#613: the room setpoint falls back to the home profile everywhere, and
the card says where to set it.

Tweakers feedback: a user on ESPAltherma v2 (leaving-water control, no
Daikin room thermostat, so no "RT setpoint") set a room temperature sensor
from ESPAltherma and from Onecta, and the card kept saying there is no room
setpoint. The option's help promises the home profile's reference indoor
temperature as the last fallback, but only the blueprints used it: the
card sensor (thermal_power_live) and the heating-curve advice had none.
The card's hint only named its own room_entity, where a sensor gives no
setpoint.
"""
from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import sensor as sensor_mod
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator, resolve_room_setpoint
from custom_components.daikin_cycle_ml.engine import cop_analyzer as coord_mod
from homeassistant.core import HomeAssistant
from tests.test_efficiency_native_card import _case, _run, _set, _text
from tests.test_native_cards_responsive import _playwright

# ESPAltherma v2 on leaving-water control: a room reading, no RT setpoint
V2_ATTRS = {"Indoor ambient temp. (R1T)": 21.4, "LW setpoint (main)": 33.0}


def test_resolver_order(hass: HomeAssistant) -> None:
    hass.states.async_set("input_number.room_sp", "21.5")
    own = {"room_setpoint_entity": "input_number.room_sp", "ref_indoor_c": 20.0}
    assert resolve_room_setpoint(hass, own, 19.0) == (21.5, "entity")
    assert resolve_room_setpoint(hass, {"ref_indoor_c": 20.0}, 19.0) == (19.0, "controller")
    assert resolve_room_setpoint(hass, {"ref_indoor_c": 20.0}, None) == (20.0, "profile")
    assert resolve_room_setpoint(hass, {"ref_indoor_c": "21"}, "nan") == (21.0, "profile")
    assert resolve_room_setpoint(hass, {"ref_indoor_c": 80}, None) == (None, None)   # outside 5-35 °C
    assert resolve_room_setpoint(hass, {}, None) == (None, None)
    assert resolve_room_setpoint(None, None, None) == (None, None)


def test_card_sensor_falls_back_to_the_profile() -> None:
    c = SimpleNamespace(indoor_temp_entity=None, hass=None, options={"ref_indoor_c": 20.5})
    t = sensor_mod._live_temps(SimpleNamespace(attrs=V2_ATTRS), c)
    assert t["room_c"] == 21.4
    assert t["room_setpoint_c"] == 20.5 and t["room_setpoint_source"] == "profile"   # was None
    c.options = {}
    t = sensor_mod._live_temps(SimpleNamespace(attrs=V2_ATTRS), c)
    assert t["room_setpoint_c"] is None and t["room_setpoint_source"] is None
    t = sensor_mod._live_temps(SimpleNamespace(attrs={**V2_ATTRS, "RT setpoint": 20.0}), c)
    assert t["room_setpoint_c"] == 20.0 and t["room_setpoint_source"] == "controller"


def test_blueprints_read_the_same_resolver() -> None:
    c = SimpleNamespace(indoor_temp_entity=None, hass=None, options={"ref_indoor_c": 20.5},
                        _heat_loss=None, stooklijn_advies=None)
    s = SimpleNamespace(attrs=V2_ATTRS, state="idle", mode="", cycle_start_ts=0.0)
    assert bs.live_flags(s, c)["room_setpoint_c"] == 20.5


async def test_curve_advice_falls_back_to_the_profile(hass: HomeAssistant) -> None:
    c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
    c.hass = hass
    c.db = MagicMock()
    c.db.async_fetch_cop_samples = AsyncMock(return_value=[
        {"cop": 3.0, "lwt": 32.0, "outdoor": 7.0, "flow_lmin": 12.0, "power_stable": 1}])
    c.options = {"ref_indoor_c": 20.5}
    c._stooklijn_cache, c._stooklijn_cache_ts, c._cop_today_cache = {}, 0.0, {}
    c.data = SimpleNamespace(attrs=dict(V2_ATTRS))
    seen: dict[str, Any] = {}
    real = coord_mod.analyze_stooklijn

    def spy(*a: Any, **k: Any) -> Any:
        seen.update(k)
        return real(*a, **k)

    with patch.object(coord_mod, "analyze_stooklijn", spy):
        await c._maybe_refresh_stooklijn(5000.0)
    assert seen["rt_setpoint"] == 20.5 and seen["indoor_avg"] == 21.4              # was None


@pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
def test_card_says_where_to_set_it() -> None:
    def case(lang: str, sp: Any, src: Any) -> dict[str, Any]:
        return _set(_case(lang), "thermal_power_live", room_c=21.4, room_setpoint_c=sp, room_setpoint_source=src)

    cases = {f"none_{lang}": case(lang, None, None) for lang in ("en", "nl", "fr", "it")}
    cases["profile"] = case("en", 20.5, "profile")
    cases["controller"] = case("en", 20.0, "controller")
    out = _run(cases)
    html = {k: v["html"]["advice"] for k, v in out["cases"].items()}
    t = _text(html["none_en"])
    assert 'data-sp-need="1"' in html["none_en"] and "room_entity" not in t        # the room is there
    assert "Configure → Device → Sensors → Room setpoint" in t and "it is not the setpoint" in t
    assert "Configureren → Apparaat → Sensoren → Gewenste kamertemperatuur" in _text(html["none_nl"])
    assert "Configurer → Appareil → Capteurs → Consigne de la pièce" in _text(html["none_fr"])
    assert "Configura → Dispositivo → Sensori → Setpoint stanza" in _text(html["none_it"])
    for k, h in html.items():
        assert not re.search(r"undefined|NaN|\{\w+\}", _text(h)), k
    assert 'data-sp-src="profile"' in html["profile"] and "Room setpoint 20.5 ° from your home profile" in _text(html["profile"])
    assert "data-sp-need" not in html["profile"]
    assert "data-sp-need" not in html["controller"] and "data-sp-src" not in html["controller"]
