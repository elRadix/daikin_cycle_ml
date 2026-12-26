"""Warm water presents confirmed activity separately from schedule and proposal."""
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo

from custom_components.daikin_cycle_ml.engine.dhw_tank import (
    HEATER,
    HEATING,
    OBSERVED,
    observed_reheats,
)
from tests.test_652_planner_card import NOON, _clock, _node, _states


def test_reheat_evidence_requires_observed_samples_and_does_not_bridge_gaps():
    confirmed = HEATING | OBSERVED
    rows = [(0.0, 40.0, confirmed), (100.0, 40.0, HEATING), (160.0, 41.0, confirmed),
            (220.0, 41.0, confirmed), (280.0, 42.0, HEATING), (340.0, 42.0, confirmed),
            (400.0, 43.0, confirmed | HEATER), (580.0, 44.0, confirmed | HEATER),
            (640.0, 44.0, confirmed)]
    assert observed_reheats(rows, 100, 600) == [
        # #1570: one minute (280) without a matching tank report stays in the run
        {"first_ts": 160.0, "last_ts": 340.0, "auxiliary": False},
        {"first_ts": 400.0, "last_ts": 400.0, "auxiliary": True},
        {"first_ts": 580.0, "last_ts": 580.0, "auxiliary": True},
    ]
    many = [(float(n), 40.0, confirmed) for n in range(0, 2100, 200)]
    recent = observed_reheats(many, 0, 2100)
    assert len(recent) == 6 and recent[0]["first_ts"] == 1000.0


async def test_planner_keeps_schedule_proposal_and_activity_visible(hass, monkeypatch):
    base = await _states(hass, monkeypatch)
    eid = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    base["states"][eid].update(state="0")
    attrs = base["states"][eid]["attributes"]
    attrs["comfort_plan"] = {
        "mode": "advice", "estimated": True, "status": "enough", "heating": False,
        "as_of": NOON, "tank_sample_ts": NOON, "tank_c": 48,
        "scheduled_reheat": {"start_ts": NOON + 3600, "target_c": 50, "as_of": NOON},
        "next": {"start_ts": NOON + 1800, "reason": "solar"},
    }
    weekday = datetime.fromtimestamp(NOON, ZoneInfo("Europe/Brussels")).strftime("%A").lower()
    attrs["schedule"] = {"source": "runs", "ts": NOON, "current": {"enabled": True, "days": {
        weekday: [{"time": "06:00", "action": 50.0}, {"time": "09:00", "action": "off"},
                  {"time": "16:30", "action": 48.5}, {"time": "29:00", "action": 90}],
    }}}
    attrs["observed_reheats"] = [
        {"first_ts": NOON - 300, "last_ts": NOON - 240, "auxiliary": True},
        {"first_ts": NOON + 100, "last_ts": NOON + 300, "auxiliary": True},
    ]
    stale = deepcopy(base)
    stale["states"][eid]["attributes"]["schedule"]["ts"] = NOON - 6 * 3600
    cases = _node({name: {**fixture, "lang": "en", "clock": _clock(base)}
                   for name, fixture in (("layout", base), ("stale", stale))})["cases"]
    html = cases["layout"]["html"]["water"]
    schedule = html.index('data-water-lane="schedule"')
    activity = html.index('data-water-lane="observed"')
    proposal = html.index("Suggested, not scheduled")
    controls = html.index('class="tlx hw-details')
    assert schedule < activity < proposal < controls
    assert "Scheduled reheat" in html and "Tank setting: 50.0 °C" in html
    assert "Not heating now" in html and html.count("Heating with electric backup observed") == 1
    visible_schedule = html.split('class="hw-native-schedule"')[1].split("</ul>")[0]
    assert "<b>06:00</b> · 50 °C" in visible_schedule
    assert "<b>09:00</b> · Off" in visible_schedule
    assert "<b>16:30</b> · 48.5 °C" in visible_schedule
    assert "29:00" not in visible_schedule
    assert html[schedule:activity].count('class="hw-schedule-point"') == 3
    assert html[activity:proposal].count('class="hw-observed-bar"') == 1
    stale_html = cases["stale"]["html"]["water"]
    assert "<b>06:00</b>" not in stale_html and "Scheduled reheat" in stale_html
    assert 'class="hw-schedule-point"' not in stale_html

async def test_timeline_preserves_gaps_and_folds_on_dst_days(hass, monkeypatch):
    base = await _states(hass, monkeypatch)
    eid = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    base["states"][eid].update(state="0")
    zone = ZoneInfo("Europe/Brussels")
    cases = {}
    for name, month, day in (("skipped", 3, 29), ("repeated", 10, 25)):
        dt = datetime(2026, month, day, 12, 0, tzinfo=zone)
        now = dt.timestamp()
        case = deepcopy(base)
        attrs = case["states"][eid]["attributes"]
        attrs["comfort_plan"] = {
            "mode": "advice", "estimated": True, "status": "enough", "heating": False,
            "as_of": now, "tank_sample_ts": now, "tank_c": 48,
        }
        attrs["schedule"] = {"source": "schedule", "ts": now, "current": {"enabled": True, "days": {
            "sunday": [{"time": "02:30", "action": 50.0}, {"time": "06:00", "action": 48.0}],
        }}}
        cases[name] = {**case, "lang": "en", "clock": now}
    results = _node(cases)["cases"]
    for name, expected in (("skipped", 0), ("repeated", 2)):
        html = results[name]["html"]["water"]
        assert html.count('title="02:30 · 50 °C"') == expected
        assert html.count('title="06:00 · 48 °C"') == 1


async def test_last_measured_reheat_prior_day_is_dated_not_promoted(hass, monkeypatch):
    start, end = NOON - 24 * 3600, NOON - 23 * 3600

    async def hook(c):
        c.dhw_present = True
        c.dhw_tank.cache = [(start + i * 60, 40 + i * 8 / 60, HEATING | OBSERVED)
                            for i in range(61)] + [(NOON, 48, OBSERVED)]
        c.dhw_tank.refresh(NOON)

    base = await _states(hass, monkeypatch, hook=hook)
    eid = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    attrs = base["states"][eid]["attributes"]
    assert attrs["reheats_today"] == 0 and attrs["observed_reheats"] == []
    assert attrs["last_observed_reheat"] == {"first_ts": start, "last_ts": end, "auxiliary": False}
    base["states"][pid]["attributes"]["runs"] = []
    today = deepcopy(base)
    today["states"][eid]["attributes"]["observed_reheats"] = [
        {"first_ts": NOON - 300, "last_ts": NOON - 240, "auxiliary": False},
    ]
    bad = deepcopy(base)
    bad["states"][eid]["attributes"]["last_observed_reheat"]["last_ts"] = NOON + 3600
    absent = deepcopy(base)
    absent["states"][eid]["attributes"].pop("last_observed_reheat")
    cases = _node({name: {**fixture, "lang": "en", "clock": _clock(base)}
                   for name, fixture in (("prior", base), ("today", today), ("future", bad), ("absent", absent))})["cases"]
    prior = cases["prior"]["html"]["water"]
    dt = datetime.fromtimestamp(start, ZoneInfo("Europe/Brussels"))
    date = dt.strftime("%Y-%m-%d")
    summary = prior.split('class="hw-activity-summary"')[1].split("</dl>")[0]
    assert date in summary and "12:00" in summary and "13:00" in summary
    assert "Heating observed" in summary
    assert prior.count('class="hw-observed-bar"') == 0
    assert cases["prior"]["model"]["planned"] == cases["absent"]["model"]["planned"]
    assert date not in cases["today"]["html"]["water"].split('class="hw-activity-summary"')[1].split("</dl>")[0]
    assert cases["today"]["html"]["water"].count('class="hw-observed-bar"') == 1
    assert date not in cases["future"]["html"]["water"].split('class="hw-activity-summary"')[1].split("</dl>")[0]
