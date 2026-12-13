"""#646 §8: the season the blueprints work in.

Summer (the last complete days all above the heating limit) means hot
water only: the space-heating blueprints are held back (reason
``season``) and the values they hold are put back. While the unit cools,
the same: a start / stop that sets ``heat`` or a trim that raises the water
would work against cooling. Safety guards and hot water keep running.
"""
from __future__ import annotations

from types import SimpleNamespace
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import control_budget as cb
from custom_components.daikin_cycle_ml.engine import control_hold as ch
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.engine import season as se
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _eid, _fake_component, _refresh
from tests.test_646_control_budget import BACKENDS, NOW, OFFSET, TRIM, _inst, _write

WARM = {"2026-07-01": 19.4, "2026-07-02": 21.0}
DHW = "smart_hot_water"
GUARD = "learning_phase_guard"


# ---------- engine ----------

def test_heating_limit_from_the_turnover_or_the_default() -> None:
    assert se.heating_limit(14.26) == (14.3, "turnover")
    for bad in (None, "x", True, float("nan"), float("inf"), 5.0, 30.0):
        assert se.heating_limit(bad) == (se.DEFAULT_LIMIT_C, "default")


def test_classify_heating_summer_cooling() -> None:
    summer = se.classify(WARM, 18.0, None)
    assert summer == {"season": "summer", "reason": "warm_days", "limit_c": 16.0,
                      "limit_source": "default", "days": {"2026-07-01": 19.4, "2026-07-02": 21.0}}
    # today may be up to 3 K colder than the limit; colder ends summer at once
    assert se.classify(WARM, 13.0, None)["season"] == "summer"
    assert se.classify(WARM, 12.9, None)["reason"] == "cold_day"
    assert se.classify(WARM, None, None)["season"] == "summer"
    # one cold complete day keeps the heating season
    assert se.classify({"a": 19.0, "b": 15.9}, 20.0, None)["reason"] == "cold_day"
    # the learned turnover sets the limit
    assert se.classify({"a": 15.0, "b": 15.5}, None, 14.0)["season"] == "summer"
    # too few complete days (fresh install, or missing means)
    assert se.classify({"a": 25.0, "b": None, "c": "x"}, 25.0, None)["reason"] == "too_few_days"
    assert se.classify(None, None, None)["reason"] == "too_few_days"
    # the unit cools: by its live mode or a climate set to cool, whatever the days say
    assert se.classify(None, None, None, live_mode="cooling")["reason"] == "unit_cooling"
    assert se.classify({"a": 2.0, "b": 3.0}, 1.0, None, "heating", ["heat", "COOL"])["season"] == "cooling"
    assert se.classify({"a": 2.0, "b": 3.0}, 1.0, None, "heating", ["", "heat"])["season"] == "heating"


def test_paused_only_space_heating_outside_heating() -> None:
    for s in ("summer", "cooling"):
        assert se.paused({"season": s}, TRIM) and se.paused({"season": s}, "solar_boost")
        assert not se.paused({"season": s}, DHW) and not se.paused({"season": s}, GUARD)
    assert not se.paused({"season": "heating"}, TRIM)
    assert not se.paused(None, TRIM)


# ---------- budget, release, store ----------

def test_held_back_for_the_season_before_priority_and_budget() -> None:
    st = ct.new_state()
    inst = _inst(trim=TRIM, dhw=DHW, guard=GUARD)
    _write(st, "automation.trim", TRIM, OFFSET)
    _write(st, "automation.guard", GUARD, OFFSET, kind="hold")
    assert cb.held_back(st, NOW, inst, BACKENDS)["automation.trim"]["reason"] == "priority"
    st["season"] = {"season": "summer"}
    back = cb.held_back(st, NOW, inst, BACKENDS)
    assert back == {"automation.trim": {"reason": "season", "by": ["summer"], "until": None}}
    st["season"] = {"season": "heating"}
    assert cb.held_back(st, NOW, inst, BACKENDS)["automation.trim"]["reason"] == "priority"


def test_values_held_by_a_paused_blueprint_are_due() -> None:
    assert "season" in ch.REASONS
    st = ct.new_state()
    _write(st, "automation.trim", TRIM, OFFSET)
    _write(st, "automation.dhw", DHW, "water_heater.tank", kind="hold")
    assert ch.due(st, NOW) == []
    st["season"] = {"season": "cooling"}
    assert ch.due(st, NOW) == [(OFFSET, "season")]


def test_the_season_survives_a_restart() -> None:
    kept = ct.normalize({"season": {"season": "summer", "reason": "warm_days"}})
    assert kept["season"] == {"season": "summer", "reason": "warm_days"}
    assert "season" not in ct.normalize({"season": {"season": "spring"}})
    assert "season" not in ct.normalize({"season": "summer"})


# ---------- live values ----------

def test_season_of_a_coordinator_without_home_assistant() -> None:
    c = SimpleNamespace(_degree_day_summary={"prev_means": WARM}, _outdoor_s=2.0, _outdoor_sum=40.0,
                        _heat_loss={"turnover_c": 15.0}, data=SimpleNamespace(mode="heating"))
    out = bs.season_of(c)
    assert out["season"] == "summer" and out["limit_c"] == 15.0
    bare = bs.season_of(SimpleNamespace(_degree_day_summary=["x"], _heat_loss="x"))
    assert bare["reason"] == "too_few_days" and bare["limit_source"] == "default"
    odd = bs.season_of(SimpleNamespace(_degree_day_summary={"prev_means": "x"}, _outdoor_s=0))
    assert odd["days"] == {}


@pytest.fixture
def _onecta(monkeypatch: pytest.MonkeyPatch) -> None:
    bs._cache.clear()
    monkeypatch.setattr(bs, "controls_cached", lambda hass, entry: {
        "p1p2": {"lwt_offset": OFFSET}, "onecta": {"room_climate": "climate.hp_room"},
        "backends": ["p1p2", "onecta"]})


async def test_summer_and_cooling_on_a_real_setup(hass: HomeAssistant, _onecta: None) -> None:
    entry = await _setup(hass)
    coord = entry.runtime_data
    tracker = control.tracker_of(coord)
    _fake_component(hass, "automation", {"automation.trim": f"elRadix/{TRIM}.yaml",
                                         "automation.dhw": f"elRadix/{DHW}.yaml"})
    hass.states.async_set("automation.trim", "on", {"friendly_name": "Comfort trim"})
    hass.states.async_set("automation.dhw", "on", {"friendly_name": "Smart hot water"})
    hass.states.async_set("climate.hp_room", "heat")
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": TRIM, "kind": "step", "entity": OFFSET,
        "old": 0, "new": 1}, blocking=True)
    await tracker._on_hold_check()
    assert tracker.state["season"]["season"] == "heating" and OFFSET in tracker.state["held"]

    # two warm days: summer, the trim is paused and its value put back
    calls = async_mock_service(hass, "number", "set_value")
    coord._degree_day_summary = {"prev_means": WARM}
    coord._outdoor_s, coord._outdoor_sum = 3600.0, 3600.0 * 18.0     # today so far: 18 °C
    await tracker._on_hold_check()
    assert tracker.state["season"]["season"] == "summer", tracker.state["season"]
    assert tracker.state["held"] == {} and [c.data["value"] for c in calls] == [0.0]
    assert tracker.state["released"][-1]["reason"] == "season"
    assert tracker.blocked() == ["automation.trim"]
    line = next(a for a in tracker.state["advice"] if a["automation"] == "automation.trim")
    assert line["reason_none"] == "paused for the summer: hot water only"
    await _refresh(hass, entry)
    st = hass.states.get(_eid(hass, entry, "control"))
    assert st.attributes["season"]["season"] == "summer"
    assert st.attributes["blueprints"]["automation.trim"]["reason"] == "season"
    assert st.attributes["blueprints"]["automation.dhw"]["verdict"] != "blocked"
    auto = hass.states.get(_eid(hass, entry, "cycle_state")).attributes["automation"]
    assert auto["season"]["season"] == "summer" and auto["blocked"] == ["automation.trim"]
    await tracker._on_hold_check()                     # no change: nothing saved again

    # the unit cools
    hass.states.async_set("climate.hp_room", "cool")
    await tracker._on_hold_check()
    assert tracker.state["season"]["reason"] == "unit_cooling"
    assert tracker._held_back_line({"reason": "season", "by": ["cooling"], "until": None}) \
        == "paused while the heat pump cools"
    assert tracker._held_back_line({"reason": "season", "by": ["x"], "until": None}) == "paused for the season"

    # a cold day: heating again, the trim may write
    coord._degree_day_summary = {"prev_means": {"a": 8.0, "b": 9.0}}
    hass.states.async_set("climate.hp_room", "heat")
    await tracker._on_hold_check()
    assert tracker.state["season"]["season"] == "heating" and tracker.blocked() == []
