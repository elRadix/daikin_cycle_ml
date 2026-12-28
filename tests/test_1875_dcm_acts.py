"""#1875: one advice on every card, and no task for the user while DCM controls the room."""
from __future__ import annotations

import json
import shutil
from html import unescape
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.daikin_cycle_ml.const import (ATTR_INDOOR_AMBIENT_R1T, ATTR_INV_FREQUENCY_RPS, ATTR_LW_SETPOINT,
                                                     ATTR_OUTDOOR_AIR_R1T)
from custom_components.daikin_cycle_ml.engine.cop_analyzer import CopSample
from custom_components.daikin_cycle_ml.sensor import _attrs_today
from tests.test_42_efficiency_diagnosis import _text as _plain
from tests.test_574_control_card import _with_control
from tests.test_623_advice_dynamics import _coord, R1T as LWT
from tests.test_daily_summary_native_card import _defrost_case
from tests.test_daily_summary_native_card import _run as _run_daily
from tests.test_efficiency_native_card import _case, _run, _set, _settled

node = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
LANGS = ("en", "nl", "fr", "it", "de", "pl")
NOW = 1_800_000_000.0
SEC = {"unit_of_measurement": "s"}
DCM = {
    "en": "You do not need to do anything", "nl": "Je hoeft niets te doen", "fr": "Vous n'avez rien à faire",
    "it": "Non devi fare nulla", "de": "Du musst nichts tun", "pl": "Nie musisz nic robić"}


def _text(html: str) -> str:
    return unescape(_plain(html))


def _room(lang: str, room: float, mode: str = "act", lwt: float = 33.5) -> dict:
    """An hour of settled heating, target 30 °C, room target 21 °C, DCM's room function in ``mode``."""
    case = _settled(_case(lang), lwt_c=lwt, lwt_target_c=30.0, lw_setpoint_c=30.0, room_c=room, room_setpoint_c=21.0, inv_rps=20)
    _set(case, "heating_curve_advice", state="lower_lwt" if room > 21 else "raise_lwt", huidige_setpoint=30.0,
         doel_setpoint=28.0 if room > 21 else 32.0, reason="room_above_setpoint" if room > 21 else "room_below_setpoint")
    _set(case, "runtime_buh_today", state="0", total_s=0, defrost_s=0, outside_defrost_s=0)
    return _set(case, "control", native_control={"function_modes": {"room_temp_climate_start_stop": mode}})


@node
def test_dcm_corrects_the_room_itself():
    out = _run({**{f"{side}_{lang}": _room(lang, room) for lang in LANGS for side, room in (("warm", 22.6), ("ok", 21.1))},
                "cool": _room("en", 20.2, lwt=30.0), "advise": _room("en", 22.6, "advise"), "far": _room("en", 18.8, lwt=30.0)})["cases"]
    for lang in LANGS:
        for side in ("warm", "ok"):
            r = out[f"{side}_{lang}"]
            html = {tab: _text(h) for tab, h in r["html"].items()}
            assert r["v"]["tracker"] == ["info", "trk_far_above"], (lang, side)
            assert DCM[lang] in html["advice"], (lang, side, html["advice"][:900])
            assert "{" not in html["advice"] + html["live"], (lang, side)
        assert r["v"]["comfort"][0] == "good"
        assert out[f"warm_{lang}"]["v"]["comfort"] == ["info", "r_warm"]
        assert out[f"warm_{lang}"]["head"] == ["dcm_high", "info"]
    assert out["cool"]["v"]["comfort"] == ["info", "r_cool"]
    assert out["cool"]["head"] == ["dcm_low", "info"]
    assert out["far"]["v"]["comfort"] == ["bad", "r_cold"]                # more than 2 K short: something is wrong
    # only advice from DCM: the user is the one who acts
    advise = out["advise"]
    assert advise["v"]["comfort"] == ["watch", "r_warm"] and advise["head"] == ["curve_high", "watch"]
    assert DCM["en"] not in _text(advise["html"]["advice"])
    live = _text(out["warm_en"]["html"]["live"])
    assert "a lower curve does not change this" in live and "a lower curve or more open emitters" not in live


@node
def test_the_units_curve_is_already_the_advice():
    two = {"status": "ok", "ok": True, "low_ambient_c": -10.0, "low_lwt_c": 34.0, "high_ambient_c": 15.0, "high_lwt_c": 27.0,
           "days": 20}
    keys = ("low_ambient_c", "low_lwt_c", "high_ambient_c", "high_lwt_c")
    cases = {}
    for name, low in (("same", 34.0), ("other", 36.0)):
        case = _case("en")
        eid = next(k for k, v in case["entities"].items() if v["translation_key"] == "heating_curve_advice")
        base = case["states"][eid]["attributes"].get("curve_2pt") or {}
        cases[name] = _set(case, "heating_curve_advice",
                           curve_2pt={**base, **two, "current_curve": {**{k: two[k] for k in keys}, "low_lwt_c": low}})
    out = _run(cases)["cases"]
    same, other = (_text(out[k]["html"]["curve"]) for k in ("same", "other"))
    assert "already has these values: nothing to set" in same and "[1-00]..[1-03]" not in same
    assert "[1-00]..[1-03]" in other and "nothing to set" not in other


@node
def test_control_tab_prints_no_internal_code():
    def ctl(reason):
        return {"state": "idle", "last_updated": "2026-11-18T12:00:00+00:00", "last_changed": "2026-11-18T12:00:00+00:00",
                "attributes": {"blueprints": {}, "advice": [{"id": "a1", "automation": "automation.unnamed", "blueprint": "solar_boost",
                                                             "action": "none", "reason_none": reason}]}}
    out = _run({k: _with_control("en", ctl(v)) for k, v in (("code", "no_spare"), ("text", "no spare solar"))})["cases"]
    assert "no_spare" not in out["code"]["html"]["control"]
    assert "Solar boost: " in _text(out["code"]["html"]["control"])       # its name, not the entity id
    assert "(no spare solar)" in _text(out["text"]["html"]["control"])


@node
def test_pulses_and_normal_defrosts():
    r = _run({"x": _set(_case("en"), "cycles_today", state="8", non_transient_cycles_today=7)})["cases"]["x"]
    assert "7 cycles" in _text(json.dumps(r["html"], ensure_ascii=False))

    def day(heater, outside, defrost_s):
        case = _defrost_case("en", "2", {"native_count": 2, "computed_count": 2})
        for role, value, attrs in (("runtime_buh_today", heater, {"outside_defrost_s": outside, **SEC}), ("cycles_today", "7", {}),
                                   ("quality_today", "80", {}),
                                   ("runtime_compressor_today", "42878", SEC), ("defrost_duration_today", defrost_s, SEC)):
            eid = next(e for e, item in case["entities"].items() if item["translation_key"] == role)
            case["states"][eid].update(state=value, attributes=attrs)
        return case
    out = _run_daily({"normal": day("120", 0, "780"), "often": day("120", 0, "7800"), "heater": day("900", 780, "780")})["cases"]
    assert {k: r["html"]["today"].count("data-daily-finding") for k, r in out.items()} == {"normal": 0, "often": 1, "heater": 1}


def test_average_run_of_today_skips_pulses():
    rows = [{"start_ts": NOW, "end_ts": NOW + d, "duration_s": d, "is_transient": t} for d, t in ((3600, 0), (7200, 0), (30, 1))]
    c = MagicMock()
    c.store.cycles_today.return_value = rows
    c.store.get.side_effect = lambda key, default=None: 0
    attrs = _attrs_today(MagicMock(), c)
    assert (attrs["avg_duration_min"], attrs["shortest_cycle_min"], attrs["longest_cycle_min"]) == (90.0, 60.0, 120.0)


async def test_curve_advice_waits_for_the_configured_room_sensor():
    """After a restart: the unit says 20.0 °C, the room sensor (21.6 °C) is not there yet."""
    attrs = {LWT: 30.0, ATTR_LW_SETPOINT: 30.0, ATTR_OUTDOOR_AIR_R1T: 11.0, ATTR_INV_FREQUENCY_RPS: 60,
             "Defrost Operation": "OFF", "RT setpoint": 21.5, ATTR_INDOOR_AMBIENT_R1T: 20.0}
    states: dict = {}
    c = _coord(attrs, hass=SimpleNamespace(states=SimpleNamespace(get=states.get)), ient="sensor.room")
    c.options = {}
    c.db = SimpleNamespace(async_fetch_cop_samples=AsyncMock(return_value=[vars(CopSample(
        cop=3.0, lwt=30.0, outdoor=11.0, flow_lmin=12.0, mode="heating", data_quality="Good", power_stable=True,
        ts=NOW - 30 * i)) for i in reversed(range(1, 21))]))
    await c._maybe_refresh_stooklijn(NOW)
    assert (c._stooklijn_cache["state"], c._stooklijn_cache["step_c"]) == ("keep", 0)
    assert c._stooklijn_cache["room_window"]["room_c"] is None
    await c._maybe_refresh_stooklijn(NOW + 30)                    # still away: the hourly pace
    assert c.db.async_fetch_cop_samples.await_count == 1
    states["sensor.room"] = SimpleNamespace(state="21.6", attributes={"unit_of_measurement": "°C"})
    await c._maybe_refresh_stooklijn(NOW + 60)                    # it reads: not an hour later
    assert c._stooklijn_cache["room_window"]["room_c"] == 21.6
    await c._maybe_refresh_stooklijn(NOW + 90)
    assert c.db.async_fetch_cop_samples.await_count == 2
