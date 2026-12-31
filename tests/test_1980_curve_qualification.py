"""Model fit qualification never upgrades a live control decision."""
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import curve_advice as ca

BASE = {"low_lwt_c": 35, "high_lwt_c": 29, "confidence": {"low": "measured", "high": "interpolated"},
        "target_c": 22.5, "target_source": "entity", "delta_at": {"low": 1, "high": 2}}
LIVE = {"state": "raise_lwt", "room_target_c": 22.5}


@pytest.mark.parametrize(("res", "live", "expected"), [
    ({}, LIVE, "learning"),
    ({**BASE, "confidence": {"low": "extrapolated"}}, LIVE, "extrapolated"),
    ({**BASE, "target_source": "comfort_floor"}, LIVE, "target_unknown"),
    (BASE, {"state": "no_data"}, "live_unavailable"),
    (BASE, {**LIVE, "reason": "dhw_active"}, "live_unavailable"),
    (BASE, {**LIVE, "reason": "buh_active"}, "live_unavailable"),
    (BASE, {**LIVE, "room_target_c": 21.5}, "target_mismatch"),
    ({**BASE, "delta_at": {}}, LIVE, "current_unknown"),
    (BASE, {**LIVE, "state": "keep"}, "live_disagreement"),
    (BASE, {**LIVE, "state": "lower_lwt"}, "live_disagreement"),
    (BASE, LIVE, "consistent"),
])
def test_qualification(res, live, expected):
    assert ca.qualification(res, live) == expected
    assert ca.presented(res, live)["qualification"] == expected
    assert "qualification" not in res
    assert ca.presented(None, live) is None


async def test_non_actionable_never_notifies(hass):
    for status in ("extrapolated", "live_disagreement", "target_mismatch"):
        assert not await ca.async_notify_change(hass, SimpleNamespace(), {**BASE, "qualification": status}, 0)


def test_target_reads_controller_with_same_precedence(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import coordinator
    monkeypatch.setattr(coordinator, "_stooklijn_room", lambda attrs: {"room_setpoint_c": 21.5})
    c = SimpleNamespace(options={"ref_indoor_c": 22.5}, data=SimpleNamespace(attrs={}))
    assert ca.target_with_source(hass, c) == (21.5, "controller")
    c.options = {"room_setpoint_c": 20.5, "ref_indoor_c": 22.5}
    assert ca.target_with_source(hass, c) == (20.5, "entity")


def test_model_card_has_no_action_language():
    from tests.test_efficiency_native_card import _case, _run, _set, _text
    # Real curve fixture from the existing test corpus; not a fabricated sensor payload.
    # pytest fixtures cannot be called directly; the underlying engine supplies this data.
    from tests.test_660_curve_2pt import _rows, HOUSE
    from custom_components.daikin_cycle_ml.engine import curve_2pt as c2
    pts = ca.points(_rows())
    cur = {"low_ambient_c": -10, "low_lwt_c": 34, "high_ambient_c": 15, "high_lwt_c": 27}
    res = c2.advise(pts, house=HOUSE, target_c=22.5, heating_system="fan_coils", current=cur)
    res.update(target_c=22.5, qualification="extrapolated",
               points=[{"day": p["day"], "t_out": p["t_out"], "t_in": p["t_in"], "lwt": p["lwt"],
                        "room": "ok" if abs(p["t_in"]-22.5) <= .5 else "cool" if p["t_in"] < 22.5 else "warm"} for p in pts])
    cases = {lang: _set(_case(lang), "heating_curve_advice", curve_2pt=res) for lang in ("en", "nl", "fr")}
    out = _run(cases)["cases"]
    for lang in cases:
        html = out[lang]["html"]["curve"]
        assert 'data-mmi="adv"' in html
        assert 'class="mmi-l"' not in html
        assert 'data-c2-line="1"' not in html
    assert "Modelindicatie" in _text(out["nl"]["html"]["curve"])
    assert "RMS-fitfout" in _text(out["nl"]["html"]["curve"])
