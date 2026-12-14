"""#651 phase 2: the weekly hot-water pattern (30-min slots per weekday,
weighted weeks, away days, confidence) and its wiring on dhw_usage.

The tank series follows the phase 1 day (180 L, R5T mid-height, 0.5 K
steps, standing loss 0.3 K/h); no real tank series exists in the corpus
yet (blocked-hw in the plan)."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import dhw_profile as dp
from custom_components.daikin_cycle_ml.engine import dhw_tank as dt
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests.test_574_blueprint_support import _setup
from tests.test_651_dhw_tank import _coord, _q

MON = datetime(2026, 11, 2, tzinfo=timezone.utc).timestamp()      # a Monday, UTC midnight


def _day(start: float, showers: list[tuple[float, float]], *, cover: float = 1.0) -> list[tuple[float, float, int]]:
    """A day: reheat 02:00-03:00 to 50 °C, standing loss 0.3 K/h, a draw of
    k kelvin at each (hour, k) over 18 min; ``cover`` cuts the series."""
    out: list[tuple[float, float, int]] = []
    temp = 44.0
    for m in range(int(24 * 60 * cover)):
        h = m / 60
        flags = 0
        if 2.0 <= h < 3.0:
            temp = min(50.0, temp + 0.1)
            flags = dt.HEATING
        elif any(s <= h < s + 0.3 for s, _ in showers):
            temp -= next(k for s, k in showers if s <= h < s + 0.3) / 18
        else:
            temp -= 0.3 / 60
        out.append((start + m * 60, _q(temp), flags))
    return out


def _utc_day(ts: float) -> tuple[str, int]:
    d = datetime.fromtimestamp(ts, timezone.utc)
    return d.date().isoformat(), d.weekday()


def _learn(samples: list[tuple[float, float, int]], today: str) -> dict[str, Any]:
    t = datetime.fromisoformat(today).date()
    return dp.profile(dt.draws(samples, 180), dp.days_of(samples, _utc_day), _utc_day,
                      lambda ts: int(ts % 86400) // dp.SLOT_S, today=today,
                      week_of=lambda d: (t - datetime.fromisoformat(d).date()).days // 7)


def _weeks(n: int, *, away: tuple[int, ...] = (), half: tuple[int, ...] = (), first_k: float = 6.0) -> list[Any]:
    out: list[Any] = []
    for i in range(n * 7):
        start = MON + i * 86400
        weekend = i % 7 >= 5
        k = first_k if i < 7 else 6.0
        showers = [] if i in away else ([(9.0, k)] if weekend else [(7.0, k), (19.0, 2.0)])
        out += _day(start, showers, cover=0.5 if i in half else 1.0)
    return out


def test_profile_per_weekday_and_slot() -> None:
    p = _learn(_weeks(3, away=(16,), half=(17,)), "2026-11-23")
    assert p["ready"] and p["reason"] is None
    assert p["days"] == 3 * 7 - 2 and p["away_days"] == ["2026-11-18"]     # Wed of week 3 away, Thu half covered
    mon = p["weekdays"]["monday"]
    assert mon["days"] == 3 and mon["confidence"] == "medium"
    assert [r["time"] for r in mon["slots"]] == ["07:00", "19:00"]           # the onset, minutes after the tap
    assert mon["slots"][0]["p"] == 1.0 and 1.0 < mon["slots"][0]["kwh_draw"] < 1.5      # 6 K of 180 L
    assert [r["time"] for r in p["weekdays"]["saturday"]["slots"]] == ["09:00"]
    assert p["weekdays"]["wednesday"]["days"] == 2 and p["weekdays"]["thursday"]["days"] == 2


def test_recent_weeks_weigh_more() -> None:
    p = _learn(_weeks(3, first_k=12.0), "2026-11-23")          # the oldest week drew twice as much
    shower = p["weekdays"]["monday"]["slots"][0]["kwh_draw"]
    six = _learn(_weeks(3), "2026-11-23")["weekdays"]["monday"]["slots"][0]["kwh_draw"]
    # Mondays 3, 2 and 1 weeks old weigh 0.8^3, 0.8^2, 0.8: (0.512 x 2 + 0.64 + 0.8) / 1.952 = 1.262 x six;
    # equal weights would give 4/3 x six
    assert abs(shower / six - 1.262) < 0.03 and shower < six * 4 / 3    # 0.5 K steps: 12 K is not exactly 2 x 6 K


def test_today_and_old_weeks_left_out_and_reasons() -> None:
    p = _learn(_weeks(1), "2026-11-05")                       # Mon-Wed learned, Thu = today
    assert p["days"] == 3 and not p["ready"] and p["reason"] == "few_days"
    old = _learn(_weeks(1), "2027-02-01")                     # 13 weeks later
    assert old["days"] == 0 and old["weekdays"] == {}
    cold = _learn(_weeks(2, away=tuple(range(14))), "2026-11-16")   # a cold tank: no draw at all
    assert cold["reason"] == "no_draws" and len(cold["away_days"]) == 14
    assert dp.profile([], {}, _utc_day, lambda ts: 0, today="x", week_of=lambda d: 0)["reason"] == "few_days"


def test_confidence_bands() -> None:
    assert [dp._conf(n) for n in (0, 2, 3, 5, 6, 8)] == ["low", "low", "medium", "medium", "high", "high"]


async def test_learned_on_setup_and_every_six_hours(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass)
    c = _coord(entry)
    usage = c.dhw_tank
    now = MON + 21 * 86400 + 12 * 3600                        # Monday noon of week 4
    await ds.insert(usage._conn(), _weeks(3))
    prof = await usage.async_learn(now)
    assert prof["ready"] and prof["days"] == 21 and usage.profile_ts == now
    usage.cache = await ds.fetch(usage._conn(), now - du.WEEK_S)
    usage.refresh(now)
    st = next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("dhw_usage"))
    await c.async_refresh()
    await hass.async_block_till_done()
    st = hass.states.get(st.entity_id)
    assert st.attributes["profile"]["weekdays"]["monday"]["slots"][0]["time"] == "07:00"
    diag = await du.diagnostics(c)
    assert diag["summary"]["profile"]["ready"] is True and diag["summary"]["profile"]["kwh_day"]["saturday"] > 0
    usage.profile_ts = 0.0
    usage.schedule_ts = time.time()
    await usage._on_interval()
    assert usage.profile_ts > now
    assert du._day_of(MON) == ("2026-11-02", 0)
    assert dt_util.get_default_time_zone() is not None


async def test_profile_attribute_not_recorded() -> None:
    from custom_components.daikin_cycle_ml import sensor
    assert "dhw_usage" in sensor.LARGE_ATTR_SENSORS
    assert "profile" in sensor.DaikinCycleMLLargeSensor._unrecorded_attributes


async def test_v2_documented_volume_trains_comparison_only(hass: HomeAssistant, monkeypatch) -> None:
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass)
    c = _coord(entry)
    usage = c.dhw_tank
    now = MON + 21 * 86400 + 12 * 3600
    samples = _weeks(3)
    await ds.insert(usage._conn(), samples)
    source = "sensor.tank_bridge"
    monkeypatch.setattr(usage, "_tank_observation", lambda: (49.0, now, source))
    assert usage._v2_learning_litres() is None
    hass.states.async_set(source, "online", {"Unit model": "ETVX12S23EJ6V"})
    assert usage._v2_learning_litres() == 230
    active = await usage.async_learn(now)
    paired = usage.volume_training
    assert paired is not None
    assert paired["litres"] == 230 and paired["ready"] and paired["mode"] == "comparison_only"
    assert paired["paired_probe_status"] == "not_validated"
    baseline = active["weekdays"]["monday"]["kwh_day"]
    assert abs(paired["weekday_kwh"]["monday"] - baseline * 230 / 180) <= 0.02
    assert await ds.fetch(usage._conn(), MON) == samples
    usage.cache = await ds.fetch(usage._conn(), now - du.WEEK_S)
    usage.refresh(now)
    assert c.dhw_usage["volume_training"] == paired
    assert c.dhw_usage["profile"] == active
    hass.states.async_set(source, "online", {"Unit model": "ETVX12S18EJ6V"})
    assert usage._v2_learning_litres() == 180
    usage.refresh(now)
    assert "volume_training" not in c.dhw_usage
    for code in ("EPRA12EAV3", "ETSH12P50E", "unknown", "ETVX12S23EJ6V plus something"):
        hass.states.async_set(source, "online", {"Unit model": code})
        assert usage._v2_learning_litres() is None
    hass.states.async_set(source, "online", {"Unit model": "ETVX12S23EJ6V"})
    hass.config_entries.async_update_entry(entry, options={**entry.options, "energy_tank": 200})
    assert usage._v2_learning_litres() is None
    hass.config_entries.async_update_entry(entry, options={"energy_not_used": ["tank"]})
    assert usage._v2_learning_litres() is None
    hass.config_entries.async_update_entry(entry, options={})
    monkeypatch.setattr(c, "dhw_present", False)
    assert usage._v2_learning_litres() is None
    monkeypatch.setattr(c, "dhw_present", True)
    monkeypatch.setattr(usage, "_tank_observation", lambda: (None, None, None))
    assert usage._v2_learning_litres() is None
